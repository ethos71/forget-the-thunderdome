#!/usr/bin/env python3
"""session-usage — what the Claude Code SESSIONS cost, not just the delegations.

`dom usage` reads `.dom/usage.jsonl`, which only ever sees calls that go
through `delegate_task`/`ask_local`. On this host that log carries a few
dollars a month while the fleet burns tens of millions of tokens through
interactive Claude Code sessions — so the meter was watching a pipe almost no
traffic takes, and every "we cut spend by X%" claim was unfalsifiable.

This reads the other pipe: the session transcripts Claude Code writes to
~/.claude/projects/<slug>/<session-uuid>.jsonl, and its subagents' under
<session-uuid>/subagents/. Every assistant turn carries a
`message.usage` block with the four token classes, so the transcripts ARE the
bill.

  bin/session-usage.py                  # this repo's own sessions
  bin/session-usage.py --scope all      # every project (boss view — dom only)
  bin/session-usage.py --since 7        # last 7 days
  bin/session-usage.py --by model       # or: project | model | month
  bin/session-usage.py --json           # machine-readable
  bin/session-usage.py --md             # markdown, for docs/usage-reports/
  bin/session-usage.py --fleet-json     # {project: {cost, calls}} for `dom fleet`

SCOPE. Default is `self`: only this repo's own transcript directory is read.
A consumer install must not be able to enumerate its siblings — the same
privacy class as the roster leak fixed in DOM-20260713-4, since the directory
NAMES under ~/.claude/projects are themselves the list of every project on the
host. `--scope all` is the boss view and is what dom passes for itself.

COST PER GROUP. Every row is bucketed into a (project, model, month) cell, so
a project's cost is the sum over the models it actually used. An earlier
version tracked only per-model totals and therefore had to omit cost from the
project and month views entirely.

CACHE. A full scan re-reads every retained transcript (1.1 GB / ~12 s on this
host), which is too slow to sit inside `dom fleet`. Parsed rows are cached in
`.dom/sessions-cache.json` keyed by file, with a byte cursor at the end of the
last COMPLETE line. Transcripts are append-only, so a later run parses only
the appended bytes. A file that shrank, or whose mtime moved backwards, is
re-parsed from zero. `--no-cache` forces a full rescan. The cache stores raw
rows, never aggregates, so `--since` and `--by` stay correct against it.

⚠️ This measures CONSUMPTION AT LIST RATES, not an invoice. On a subscription
you pay a flat fee and this number is what the same work would cost on the API
— i.e. the quota you are actually spending. Transcript retention is limited, so
"all time" means "all retained", and the window is printed with every report.

Operator script (manual/cron), so it lives in bin/ per the script-placement
rule — not .github/commands/ (sourced tools) or .github/scripts/ (CI).
"""

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_ROOT = Path.home() / ".claude" / "projects"
CACHE_VERSION = 3

# USD per 1M tokens (input, output, cache-read multiplier on input), Anthropic
# first-party list rates. Source: platform.claude.com pricing page, checked
# 2026-12-31. Cache writes cost 1.25x input (5-minute) or 2x input (1-hour).
_RATES = {
    "claude-fable-5-2": (8.0, 40.0, 0.025),
    "claude-mythos-5-2": (8.0, 40.0, 0.025),
    "claude-fable-5-1": (10.0, 50.0, 0.025),
    "claude-mythos-5-1": (10.0, 50.0, 0.025),
    "claude-fable-5": (10.0, 50.0, 0.10),
    "claude-mythos-5": (10.0, 50.0, 0.10),
    "claude-opus-5-6": (4.0, 20.0, 0.05),
    "claude-opus-5-5": (4.0, 20.0, 0.05),
    "claude-opus-5": (5.0, 25.0, 0.10),
    "claude-opus-4-8": (5.0, 25.0, 0.10),
    "claude-opus-4-7": (5.0, 25.0, 0.10),
    "claude-opus-4-6": (5.0, 25.0, 0.10),
    "claude-opus-4-5": (5.0, 25.0, 0.10),
    "claude-sonnet-5-6": (2.0, 10.0, 0.05),
    "claude-sonnet-5-5": (2.0, 10.0, 0.05),
    "claude-sonnet-5": (2.0, 10.0, 0.10),
    "claude-sonnet-4-6": (3.0, 15.0, 0.10),
    "claude-sonnet-4-5": (3.0, 15.0, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.10),
    "claude-haiku-5-5 (prompt >100K)": (0.50, 2.50, 0.10),
    "claude-haiku-4-5": (1.0, 5.0, 0.10),
}
_CACHE_WRITE_MULT = 1.25
_CACHE_WRITE_1H_MULT = 2.0
_HAIKU_LONG_PROMPT = 100_000

# How many of the cache_creation_input_tokens were 1-hour writes. A subset, so
# it is kept out of _TOKEN_FIELDS, whose members add up to the total.
_WRITE_1H = "cache_creation_1h_input_tokens"

_TOKEN_FIELDS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)


def _rate_for(model: str):
    """(input, output, cache-read multiplier) for a model id, or None.

    Returns None rather than guessing. An unpriced model is reported as an
    explicit gap in the report — a cost number that silently treats unknown
    models as free is worse than no number, because it reads as coverage.
    """
    if model in _RATES:
        return _RATES[model]
    # Tolerate a date-suffixed or [1m]-suffixed variant of a known id.
    # Nothing looser: opus-5-5 is not opus-5, and a plain prefix match said it was.
    return _RATES.get(re.sub(r"(-\d{8})?(\[\w+\])?$", "", model))


def _cost_parts(model: str, c) -> dict:
    """USD per token class; empty when the model has no known rate."""
    rate = _rate_for(model)
    if rate is None:
        return {}
    rin, rout, read_mult = rate
    writes, writes_1h = c["cache_creation_input_tokens"], c[_WRITE_1H]
    return {
        "input": c["input_tokens"] * rin / 1e6,
        "output": c["output_tokens"] * rout / 1e6,
        "cache write": rin / 1e6 * (
            (writes - writes_1h) * _CACHE_WRITE_MULT + writes_1h * _CACHE_WRITE_1H_MULT),
        "cache read": c["cache_read_input_tokens"] * rin * read_mult / 1e6,
    }


def _cost(model: str, c) -> float:
    return sum(_cost_parts(model, c).values())


def _new_counter():
    d = {f: 0 for f in (*_TOKEN_FIELDS, _WRITE_1H)}
    d["calls"] = 0
    return d


def _add(dst, src):
    for f in (*_TOKEN_FIELDS, _WRITE_1H):
        dst[f] += src[f]
    dst["calls"] += src["calls"]


# ── scope ────────────────────────────────────────────────────────────────────

def _repo_root() -> Path:
    """The repo this script is installed in (bin/session-usage.py → repo)."""
    return Path(__file__).resolve().parents[1]


def _slug_for(repo: Path) -> str:
    """Claude Code's transcript directory name for a project path: the absolute
    path with every '/' replaced by '-' (so /home/x/dom → -home-x-dom)."""
    return str(repo).replace("/", "-")


def _project_label(dirname: str, workspace_prefix: str) -> str:
    """Shorten a transcript dir name to a bot name when it sits under the
    workspace, else leave it recognisable."""
    if workspace_prefix and dirname.startswith(workspace_prefix):
        return dirname[len(workspace_prefix):] or dirname
    return dirname


# ── cache ────────────────────────────────────────────────────────────────────

def _cache_path(repo: Path) -> Path:
    return repo / ".dom" / "sessions-cache.json"


def _load_cache(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
        return {}
    files = data.get("files")
    return files if isinstance(files, dict) else {}


def _save_cache(path: Path, files: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"version": CACHE_VERSION, "files": files}),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError:
        pass  # a cache we cannot write is a speed loss, never a correctness one


def _parse_chunk(raw: bytes, meta: dict) -> tuple[list, int]:
    """Parse complete lines out of `raw`. Returns (rows, bytes_consumed).

    Only whole lines are consumed: a transcript being appended to right now can
    end mid-line, and the leftover bytes stay for the next run's cursor.
    """
    rows = []
    consumed = 0
    for chunk in raw.split(b"\n"):
        if consumed + len(chunk) == len(raw):
            break  # trailing fragment with no newline — not complete, leave it
        consumed += len(chunk) + 1
        if b'"usage"' not in chunk:
            continue
        try:
            rec = json.loads(chunk.decode("utf-8", errors="ignore"))
        except (json.JSONDecodeError, ValueError):
            meta["unparseable_lines"] += 1
            continue
        if not isinstance(rec, dict):
            continue
        msg = rec.get("message") or {}
        if not isinstance(msg, dict):
            continue
        usage = msg.get("usage") or {}
        if not isinstance(usage, dict) or not usage:
            continue
        rows.append([
            msg.get("id") or "",
            msg.get("model") or "<unknown>",
            rec.get("timestamp") or "",
            int(usage.get("input_tokens") or 0),
            int(usage.get("output_tokens") or 0),
            int(usage.get("cache_creation_input_tokens") or 0),
            int(usage.get("cache_read_input_tokens") or 0),
            int((usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0),
        ])
    return rows, consumed


def _rows_for_file(path: Path, cached: dict | None, meta: dict):
    """Rows for one transcript, reusing `cached` when the file only grew.

    Returns (rows, cache_entry). cache_entry is None when the file can't be
    read at all.
    """
    try:
        st = path.stat()
    except OSError:
        return [], None

    prior_rows = []
    cursor = 0
    if cached and isinstance(cached.get("rows"), list):
        prior_cursor = int(cached.get("cursor") or 0)
        # Append-only is the assumption; anything else is re-read from zero.
        if 0 < prior_cursor <= st.st_size and cached.get("mtime") is not None:
            prior_rows = cached["rows"]
            cursor = prior_cursor
            meta["cached_files"] += 1
            if prior_cursor == st.st_size:
                return prior_rows, {"cursor": cursor, "mtime": st.st_mtime,
                                    "rows": prior_rows}

    try:
        with path.open("rb") as fh:
            fh.seek(cursor)
            raw = fh.read()
    except OSError:
        return prior_rows, None

    new_rows, consumed = _parse_chunk(raw, meta)
    rows = prior_rows + new_rows
    return rows, {"cursor": cursor + consumed, "mtime": st.st_mtime, "rows": rows}


# ── scan ─────────────────────────────────────────────────────────────────────

def scan(root: Path, since_days: int | None, scope: str = "self",
         repo: Path | None = None, use_cache: bool = True):
    """Walk the transcripts and bucket every billed call into a
    (project, model, month) cell. Returns (cells, meta)."""
    cutoff = None
    if since_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=since_days)

    repo = repo or _repo_root()
    workspace_prefix = _slug_for(repo.parent) + "-"

    if scope == "self":
        dirs = [root / _slug_for(repo)]
    else:
        try:
            dirs = sorted(d for d in root.iterdir() if d.is_dir())
        except OSError:
            dirs = []

    cache = _load_cache(_cache_path(repo)) if use_cache else {}
    new_cache: dict = {}

    cells: dict = defaultdict(_new_counter)
    billed: dict = {}  # message id -> [its cell, output tokens counted so far]
    meta = {
        "scope": scope,
        "files": 0,
        "rows": 0,
        "cached_files": 0,
        "duplicates_skipped": 0,
        "unparseable_lines": 0,
        "unpriced_models": set(),
        "first_ts": None,
        "last_ts": None,
    }

    for d in dirs:
        if not d.is_dir():
            continue
        project = _project_label(d.name, workspace_prefix)
        for path in sorted(d.rglob("*.jsonl")):
            # rglob: subagents write to <session>/subagents/, and on a busy bot
            # they are most of the bill.
            meta["files"] += 1
            key = str(path)
            rows, entry = _rows_for_file(path, cache.get(key), meta)
            if entry is not None:
                new_cache[key] = entry

            for mid, model, ts, tin, tout, cwr, crd, cwr_1h in rows:
                if cutoff is not None:
                    if not ts:
                        continue
                    try:
                        when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if when < cutoff:
                        continue

                # A resumed or forked session replays earlier assistant turns
                # into a new transcript file. Those are the SAME billed call —
                # counting both inflates the report. Dedupe on the API message
                # id, and report how many rows that dropped so the number is
                # auditable rather than quietly "cleaned".
                if mid:
                    if mid in billed:
                        # Early rows of a reply can carry a partial output
                        # count, so top the call up to the highest one seen.
                        prior = billed[mid]
                        if tout > prior[1]:
                            prior[0]["output_tokens"] += tout - prior[1]
                            prior[1] = tout
                        meta["duplicates_skipped"] += 1
                        continue

                if (model.startswith("claude-haiku-5-5")
                        and tin + cwr + crd > _HAIKU_LONG_PROMPT):
                    model = "claude-haiku-5-5 (prompt >100K)"

                if model != "<synthetic>" and _rate_for(model) is None:
                    meta["unpriced_models"].add(model)

                cell = cells[(project, model, ts[:7] if ts else "")]
                if mid:
                    billed[mid] = [cell, tout]
                cell["input_tokens"] += tin
                cell["output_tokens"] += tout
                cell["cache_creation_input_tokens"] += cwr
                cell["cache_read_input_tokens"] += crd
                cell[_WRITE_1H] += cwr_1h
                cell["calls"] += 1

                if ts:
                    if meta["first_ts"] is None or ts < meta["first_ts"]:
                        meta["first_ts"] = ts
                    if meta["last_ts"] is None or ts > meta["last_ts"]:
                        meta["last_ts"] = ts
                meta["rows"] += 1

    if use_cache and new_cache:
        # Only rewrite entries we actually visited, so a `--scope self` run
        # never evicts another project's cached rows.
        merged = dict(cache)
        merged.update(new_cache)
        _save_cache(_cache_path(repo), merged)

    meta["unpriced_models"] = sorted(meta["unpriced_models"])
    return cells, meta


def aggregate(cells):
    """Roll cells up into the three views, each with its own cost.

    Cost is summed per (group, model) cell, so a project's or a month's dollar
    figure uses the model mix that group actually had.
    """
    agg = {k: defaultdict(_new_counter) for k in ("project", "model", "month")}
    costs = {k: defaultdict(float) for k in ("project", "model", "month")}
    for (project, model, month), c in cells.items():
        cost = _cost(model, c)
        for key, name in (("project", project), ("model", model), ("month", month)):
            if not name:
                continue
            _add(agg[key][name], c)
            costs[key][name] += cost
    return agg, costs


def _totals(agg, costs):
    tot = _new_counter()
    for c in agg["model"].values():
        _add(tot, c)
    return tot, sum(costs["model"].values())


def _rows(agg, costs, key):
    """Rows sorted by cost desc, then by output tokens."""
    out = []
    for name, c in agg[key].items():
        out.append((name, c, costs[key].get(name, 0.0)))
    out.sort(key=lambda r: (-(r[2] or 0), -r[1]["output_tokens"]))
    return out


def _fmt_tokens(n):
    if n >= 1_000_000_000:
        return f"{n / 1e9:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1e6:.2f}M"
    if n >= 1_000:
        return f"{n / 1e3:.1f}K"
    return str(n)


def render_text(agg, costs, meta, key):
    lines = []
    tot, cost = _totals(agg, costs)
    window = ""
    if meta["first_ts"] and meta["last_ts"]:
        window = f"  {meta['first_ts'][:10]} → {meta['last_ts'][:10]}"
    scope_note = "" if meta.get("scope") == "all" else "  [this repo only]"
    lines.append("")
    lines.append(f"  dom session usage — Claude Code transcripts{window}{scope_note}")
    lines.append("  " + "─" * 74)
    if not meta["rows"]:
        lines.append("  No session usage found. Is ~/.claude/projects populated?")
        return "\n".join(lines) + "\n"

    lines.append(
        f"  {key:<26}{'calls':>8}{'in':>10}{'out':>10}"
        f"{'cache wr':>11}{'cache rd':>11}{'$ list':>11}"
    )
    for name, c, ccost in _rows(agg, costs, key):
        lines.append(
            f"  {name[:26]:<26}{c['calls']:>8,}"
            f"{_fmt_tokens(c['input_tokens']):>10}"
            f"{_fmt_tokens(c['output_tokens']):>10}"
            f"{_fmt_tokens(c['cache_creation_input_tokens']):>11}"
            f"{_fmt_tokens(c['cache_read_input_tokens']):>11}"
            f"{'$' + format(ccost, ',.0f'):>11}"
        )

    lines.append("  " + "─" * 74)
    lines.append(
        f"  {'TOTAL':<26}{tot['calls']:>8,}"
        f"{_fmt_tokens(tot['input_tokens']):>10}"
        f"{_fmt_tokens(tot['output_tokens']):>10}"
        f"{_fmt_tokens(tot['cache_creation_input_tokens']):>11}"
        f"{_fmt_tokens(tot['cache_read_input_tokens']):>11}"
        f"{'$' + format(cost, ',.0f'):>11}"
    )

    # The load-bearing number: which token class the money is actually in.
    # Cache reads dominating means the spend is context RE-READING, so a local
    # model only helps by removing whole sessions, not by making them cheaper.
    if cost > 0:
        share = {}
        for model, c in agg["model"].items():
            for label, usd in _cost_parts(model, c).items():
                share[label] = share.get(label, 0) + usd
        lines.append("")
        lines.append("  where the money is:")
        for label, v in sorted(share.items(), key=lambda kv: -kv[1]):
            lines.append(
                f"    {label:<14}${v:>9,.0f}   {v / cost * 100:>5.1f}%"
            )

    lines.append("")
    cached = f", {meta['cached_files']} from cache" if meta.get("cached_files") else ""
    lines.append(
        f"  {meta['files']} transcripts{cached} · {meta['rows']:,} billed calls · "
        f"{meta['duplicates_skipped']:,} replayed rows skipped"
    )
    if meta["unpriced_models"]:
        lines.append(
            f"  ⚠️ NOT PRICED (counted as $0, so the total is a FLOOR): "
            f"{', '.join(meta['unpriced_models'])}"
        )
    lines.append(
        "  List rates, not an invoice — on a subscription this is the quota spent."
    )
    lines.append("")
    return "\n".join(lines)


def render_md(agg, costs, meta, key):
    tot, cost = _totals(agg, costs)
    out = [f"### Session usage ({key})", ""]
    if meta["first_ts"]:
        out.append(f"Window: `{meta['first_ts'][:10]}` → `{meta['last_ts'][:10]}`")
        out.append("")
    if meta.get("scope") != "all":
        out.append("_Scope: this repo's own sessions only._")
        out.append("")
    out += [
        f"| {key} | calls | in | out | cache wr | cache rd | $ list |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, c, ccost in _rows(agg, costs, key):
        out.append(
            f"| {name} | {c['calls']:,} | {_fmt_tokens(c['input_tokens'])} | "
            f"{_fmt_tokens(c['output_tokens'])} | "
            f"{_fmt_tokens(c['cache_creation_input_tokens'])} | "
            f"{_fmt_tokens(c['cache_read_input_tokens'])} | ${ccost:,.0f} |"
        )
    out.append(
        f"| **TOTAL** | **{tot['calls']:,}** | {_fmt_tokens(tot['input_tokens'])} | "
        f"{_fmt_tokens(tot['output_tokens'])} | "
        f"{_fmt_tokens(tot['cache_creation_input_tokens'])} | "
        f"{_fmt_tokens(tot['cache_read_input_tokens'])} | **${cost:,.0f}** |"
    )
    out.append("")
    if meta["unpriced_models"]:
        out.append(
            f"> ⚠️ Not priced (counted as $0 — total is a floor): "
            f"`{'`, `'.join(meta['unpriced_models'])}`"
        )
        out.append("")
    out.append(
        "> List rates, not an invoice. On a subscription this is the quota spent, "
        f"and it covers retained transcripts only ({meta['files']} files, "
        f"{meta['duplicates_skipped']:,} replayed rows skipped)."
    )
    out.append("")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT,
                    help=f"transcript root (default {DEFAULT_ROOT})")
    ap.add_argument("--since", type=int, metavar="DAYS", default=None)
    ap.add_argument("--by", choices=("project", "model", "month"),
                    default="project")
    ap.add_argument("--scope", choices=("self", "all"), default="self",
                    help="self = this repo's transcripts only (default); "
                         "all = every project on the host (boss view)")
    ap.add_argument("--repo", type=Path, default=None,
                    help="repo whose transcripts to read in --scope self "
                         "(default: this script's repo)")
    ap.add_argument("--no-cache", action="store_true",
                    help="ignore .dom/sessions-cache.json and re-read everything")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--md", action="store_true")
    ap.add_argument("--fleet-json", action="store_true",
                    help="{project: {cost_usd, calls}} — what `dom fleet` reads")
    args = ap.parse_args(argv)

    root = args.root
    if not root.is_dir():
        print(f"session-usage: no transcript root at {root}", file=sys.stderr)
        return 0  # skip-safe: absence of transcripts is not a failure

    repo = (args.repo or _repo_root()).resolve()
    cells, meta = scan(root, args.since, scope=args.scope, repo=repo,
                       use_cache=not args.no_cache)
    agg, costs = aggregate(cells)

    if args.fleet_json:
        print(json.dumps({
            name: {"cost_usd": round(costs["project"].get(name, 0.0), 2),
                   "calls": c["calls"]}
            for name, c in agg["project"].items()
        }))
    elif args.json:
        tot, cost = _totals(agg, costs)
        print(json.dumps({
            "window": {"first": meta["first_ts"], "last": meta["last_ts"]},
            "scope": meta["scope"],
            "totals": tot,
            "est_cost_usd_list": round(cost, 2),
            "by_project": dict(agg["project"]),
            "by_model": dict(agg["model"]),
            "by_month": dict(agg["month"]),
            "cost_by_project": {k: round(v, 2) for k, v in costs["project"].items()},
            "cost_by_model": {k: round(v, 2) for k, v in costs["model"].items()},
            "cost_by_month": {k: round(v, 2) for k, v in costs["month"].items()},
            "meta": {k: v for k, v in meta.items() if k != "unpriced_models"},
            "unpriced_models": meta["unpriced_models"],
        }, indent=2))
    elif args.md:
        print(render_md(agg, costs, meta, args.by))
    else:
        print(render_text(agg, costs, meta, args.by))
    return 0


if __name__ == "__main__":
    sys.exit(main())
