#!/usr/bin/env python3
# fmt: off
# (bare marker, alone on its line — ruff and black match the comment exactly, so
# a trailing explanation here silently does nothing. This file is vendored into
# consumer repos, so a consumer's own formatter rewriting it would break the
# freshness contract on the very commit that installs it.)
"""Eval — the session ledger's dollar figure is arithmetic, not a vibe.

`bin/session-usage.py` reads the Claude Code transcripts and reports what the
sessions cost. That number is the one dom is judged on: the delegation log it
used to report on carries a few dollars a month, while this pipe carries
thousands. A silently wrong figure here is worse than no figure, because it
reads as coverage — so every claim the tool makes is checked against a fixture
whose right answer was computed by hand.

The five failure modes this locks down, all of which produce a plausible
number rather than a crash:

  1. CACHE MULTIPLIERS DROPPED. Cache reads are ~75% of real spend and are
     billed at 0.025-0.1x input; cache writes at 1.25x or 2x. Treating either as plain
     input (or as free) moves the total by multiples.
  2. REPLAYED ROWS DOUBLE-COUNTED. A resumed session rewrites earlier
     assistant turns into a new transcript. On this host that is more replayed
     rows than real ones, so no dedupe means a bill roughly 2x too big.
  3. AN UNKNOWN MODEL PRICED AS FREE. A new model id must be REPORTED as
     unpriced, not silently counted at $0, or the total quietly becomes a
     floor that nobody knows is a floor.
  4. THE CACHE DISAGREEING WITH A FULL RESCAN. The byte-cursor fast path
     exists so `dom fleet` can afford this; if it drifts from the truth it is
     worse than the 12 seconds it saved.
  5. SCOPE LEAKING. `--scope self` must read only its own repo's transcripts.
     The directory NAMES under ~/.claude/projects are a list of every project
     on the host, so a consumer that can enumerate them has the same leak
     DOM-20260713-4 closed for the roster.

Fixtures are real .jsonl transcripts in a temp dir and the tool runs as a real
subprocess. Nothing here re-implements the pricing.
"""

import json
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
LEDGER = PROJECT_ROOT / "bin" / "session-usage.py"

# ── the fixture, and its hand-computed answer ────────────────────────────────
#
# One opus-5 call. Rates: $5/MTok in, $25/MTok out; cache write 1.25x input,
# cache read 0.1x input.
#
#     1,000,000 in          × $5.00            = $5.00
#       100,000 out         × $25.00 /1M       = $2.50
#     2,000,000 cache write × $5.00 × 1.25 /1M = $12.50
#    10,000,000 cache read  × $5.00 × 0.10 /1M = $5.00
#                                        total = $25.00
OPUS_CALL = {
    "input_tokens": 1_000_000,
    "output_tokens": 100_000,
    "cache_creation_input_tokens": 2_000_000,
    "cache_read_input_tokens": 10_000_000,
}
OPUS_CALL_COST = 25.00

# One haiku-4-5 call. Rates: $1/MTok in, $5/MTok out.
#     1,000,000 in          × $1.00            = $1.00
#       200,000 out         × $5.00 /1M        = $1.00
#             0 cache                          = $0.00
#                                        total = $2.00
HAIKU_CALL = {
    "input_tokens": 1_000_000,
    "output_tokens": 200_000,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
}
HAIKU_CALL_COST = 2.00


def _line(msg_id: str, model: str, usage: dict, ts: str) -> str:
    return json.dumps({
        "type": "assistant",
        "timestamp": ts,
        "message": {"id": msg_id, "model": model, "usage": usage},
    })


def _ts(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat().replace(
        "+00:00", "Z"
    )


def _mkhost(td: Path, repo_name: str = "dom"):
    """Build a fake host: a workspace with a repo, and a transcript root whose
    directory names use Claude Code's path-slug convention."""
    workspace = td / "workspace"
    repo = workspace / repo_name
    (repo / "bin").mkdir(parents=True)
    root = td / "projects"
    root.mkdir()
    slug = str(repo).replace("/", "-")
    proj = root / slug
    proj.mkdir()
    return workspace, repo, root, proj


def _run(root: Path, repo: Path, *extra: str):
    """Run the real ledger as a subprocess. Returns parsed --json output."""
    proc = subprocess.run(
        [sys.executable, str(LEDGER), "--root", str(root), "--repo", str(repo),
         "--json", *extra],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        raise AssertionError(f"ledger exited {proc.returncode}: {proc.stderr[:400]}")
    return json.loads(proc.stdout)


def _approx(a: float, b: float, tol: float = 0.01) -> bool:
    return abs(a - b) <= tol


def check_cost_arithmetic() -> list[str]:
    """One known call in, one known dollar figure out."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        (proj / "s1.jsonl").write_text(
            _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n", encoding="utf-8"
        )
        out = _run(root, repo, "--no-cache")
        got = out["est_cost_usd_list"]
        if not _approx(got, OPUS_CALL_COST):
            issues.append(
                f"one opus call priced at ${got} — hand-computed answer is "
                f"${OPUS_CALL_COST:.2f} (in ${5.00:.2f} + out ${2.50:.2f} + "
                f"cache-write ${12.50:.2f} + cache-read ${5.00:.2f})"
            )
        if out["totals"]["calls"] != 1:
            issues.append(f"expected 1 billed call, got {out['totals']['calls']}")
        for field, want in OPUS_CALL.items():
            if out["totals"][field] != want:
                issues.append(f"{field}: got {out['totals'][field]}, want {want}")
    return issues


def check_cache_multipliers_are_applied() -> list[str]:
    """Cache tokens must NOT be priced as plain input, and must not be free.

    Built as a differential: the same call with and without its cache tokens.
    A guard against the two ways this silently breaks — dropping the
    multiplier, and dropping the class entirely.
    """
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        bare = dict(OPUS_CALL, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        (proj / "s1.jsonl").write_text(
            _line("m1", "claude-opus-5", bare, _ts(1)) + "\n", encoding="utf-8"
        )
        without = _run(root, repo, "--no-cache")["est_cost_usd_list"]
        (proj / "s1.jsonl").write_text(
            _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n", encoding="utf-8"
        )
        with_cache = _run(root, repo, "--no-cache")["est_cost_usd_list"]

        # in+out only = $7.50; cache adds exactly $17.50.
        if not _approx(without, 7.50):
            issues.append(f"non-cache portion priced at ${without}, want $7.50")
        delta = with_cache - without
        if not _approx(delta, 17.50):
            issues.append(
                f"cache tokens added ${delta:.2f}; want $17.50 "
                f"(2M write × 1.25 × $5/M = $12.50, 10M read × 0.10 × $5/M = $5.00)"
            )
        if _approx(delta, 0.0):
            issues.append("cache tokens are being counted as FREE")
        if _approx(delta, 60.00):
            issues.append("cache tokens are being priced as plain input (multipliers dropped)")
    return issues


def check_replayed_rows_are_deduped() -> list[str]:
    """The same message id in two transcripts is one billed call, not two."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        row = _line("shared-id", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n"
        (proj / "original.jsonl").write_text(row, encoding="utf-8")
        (proj / "resumed.jsonl").write_text(row, encoding="utf-8")
        out = _run(root, repo, "--no-cache")
        if out["totals"]["calls"] != 1:
            issues.append(
                f"a replayed row was counted again: {out['totals']['calls']} calls "
                f"from 2 transcripts carrying the same message id"
            )
        if not _approx(out["est_cost_usd_list"], OPUS_CALL_COST):
            issues.append(
                f"replay inflated the bill to ${out['est_cost_usd_list']} "
                f"(want ${OPUS_CALL_COST:.2f})"
            )
        if out["meta"]["duplicates_skipped"] != 1:
            issues.append(
                f"dedupe is not reported: duplicates_skipped="
                f"{out['meta']['duplicates_skipped']}, want 1 — a silently "
                f"cleaned number is not auditable"
            )
    return issues


def check_unknown_model_is_reported_not_hidden() -> list[str]:
    """An unpriced model must show up as a named gap, not vanish into $0."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        (proj / "s1.jsonl").write_text(
            _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n"
            + _line("m2", "some-future-model-9", OPUS_CALL, _ts(1)) + "\n",
            encoding="utf-8",
        )
        out = _run(root, repo, "--no-cache")
        if "some-future-model-9" not in out["unpriced_models"]:
            issues.append(
                "an unknown model was priced at $0 without being listed in "
                "unpriced_models — the total is a floor and nothing says so"
            )
        if out["totals"]["calls"] != 2:
            issues.append(f"unknown-model call was dropped entirely: {out['totals']['calls']} calls")
        if not _approx(out["est_cost_usd_list"], OPUS_CALL_COST):
            issues.append(
                f"known-model cost changed when an unknown model was present: "
                f"${out['est_cost_usd_list']} vs ${OPUS_CALL_COST:.2f}"
            )
    return issues


def check_per_project_cost() -> list[str]:
    """Each project is priced with the model mix it actually used.

    This is what `dom fleet`'s spend column reads. Pricing a project from a
    fleet-wide average would make the cheap bots look expensive and hide the
    expensive one, which is the entire question the column exists to answer.
    """
    issues = []
    with tempfile.TemporaryDirectory() as td:
        ws, repo, root, proj = _mkhost(Path(td))
        # A sibling project that used only the cheap model.
        sib = root / str(ws / "cheapbot").replace("/", "-")
        sib.mkdir()
        (proj / "s1.jsonl").write_text(
            _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n", encoding="utf-8"
        )
        (sib / "s1.jsonl").write_text(
            _line("m2", "claude-haiku-4-5", HAIKU_CALL, _ts(1)) + "\n", encoding="utf-8"
        )
        out = _run(root, repo, "--scope", "all", "--no-cache")
        costs = out["cost_by_project"]
        if not _approx(costs.get("dom", -1), OPUS_CALL_COST):
            issues.append(f"dom priced at ${costs.get('dom')}, want ${OPUS_CALL_COST:.2f}")
        if not _approx(costs.get("cheapbot", -1), HAIKU_CALL_COST):
            issues.append(
                f"cheapbot priced at ${costs.get('cheapbot')}, want "
                f"${HAIKU_CALL_COST:.2f} — a haiku-only project must not inherit "
                f"opus pricing"
            )
        total = out["est_cost_usd_list"]
        if not _approx(total, OPUS_CALL_COST + HAIKU_CALL_COST):
            issues.append(f"total ${total}, want ${OPUS_CALL_COST + HAIKU_CALL_COST:.2f}")

        fleet = subprocess.run(
            [sys.executable, str(LEDGER), "--root", str(root), "--repo", str(repo),
             "--scope", "all", "--no-cache", "--fleet-json"],
            capture_output=True, text=True, timeout=60,
        )
        try:
            fj = json.loads(fleet.stdout)
        except (json.JSONDecodeError, ValueError):
            return issues + [f"--fleet-json is not valid JSON: {fleet.stdout[:200]!r}"]
        if not _approx(fj.get("cheapbot", {}).get("cost_usd", -1), HAIKU_CALL_COST):
            issues.append(f"--fleet-json disagrees with --json for cheapbot: {fj.get('cheapbot')}")
    return issues


def check_scope_self_cannot_see_siblings() -> list[str]:
    """`--scope self` reads one directory. Not a filter applied after reading
    everything — it must never touch a sibling's transcripts at all."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        ws, repo, root, proj = _mkhost(Path(td))
        sib = root / str(ws / "secretbot").replace("/", "-")
        sib.mkdir()
        (proj / "s1.jsonl").write_text(
            _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n", encoding="utf-8"
        )
        (sib / "s1.jsonl").write_text(
            _line("m2", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n", encoding="utf-8"
        )
        out = _run(root, repo, "--no-cache")  # default scope is self
        if out["scope"] != "self":
            issues.append(f"default scope is {out['scope']!r}, want 'self'")
        projects = list(out["by_project"])
        if "secretbot" in projects:
            issues.append(
                "SCOPE LEAK: --scope self listed a sibling project "
                f"({projects}) — a consumer could enumerate every project on the host"
            )
        if projects != ["dom"]:
            issues.append(f"--scope self saw projects {projects}, want ['dom']")
        if not _approx(out["est_cost_usd_list"], OPUS_CALL_COST):
            issues.append(
                f"--scope self total ${out['est_cost_usd_list']} — a sibling's "
                f"spend leaked into it"
            )
    return issues


def check_cache_agrees_with_full_rescan() -> list[str]:
    """The byte-cursor fast path must produce the same answer as reading it all,
    including after the transcript is appended to."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        f = proj / "s1.jsonl"
        f.write_text(_line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n", encoding="utf-8")

        first = _run(root, repo)["est_cost_usd_list"]          # populates the cache
        if not _approx(first, OPUS_CALL_COST):
            issues.append(f"first cached run ${first}, want ${OPUS_CALL_COST:.2f}")

        # Append a second call, as a live session does.
        with f.open("a", encoding="utf-8") as fh:
            fh.write(_line("m2", "claude-haiku-4-5", HAIKU_CALL, _ts(1)) + "\n")

        cached = _run(root, repo)["est_cost_usd_list"]
        fresh = _run(root, repo, "--no-cache")["est_cost_usd_list"]
        want = OPUS_CALL_COST + HAIKU_CALL_COST
        if not _approx(cached, want):
            issues.append(f"after append, cached run ${cached}, want ${want:.2f}")
        if not _approx(cached, fresh):
            issues.append(f"cache (${cached}) disagrees with full rescan (${fresh})")

        # A truncated/rewritten file must be re-read from zero, not trusted.
        f.write_text(_line("m9", "claude-haiku-4-5", HAIKU_CALL, _ts(1)) + "\n",
                     encoding="utf-8")
        after = _run(root, repo)["est_cost_usd_list"]
        if not _approx(after, HAIKU_CALL_COST):
            issues.append(
                f"a rewritten (shorter) transcript was not re-read: ${after}, "
                f"want ${HAIKU_CALL_COST:.2f}"
            )
    return issues


def check_partial_line_is_not_counted_twice() -> list[str]:
    """A transcript being written to right now ends mid-line. That fragment
    must be ignored until it is complete, and then counted exactly once."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        f = proj / "s1.jsonl"
        complete = _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n"
        partial = _line("m2", "claude-haiku-4-5", HAIKU_CALL, _ts(1))[:40]  # truncated
        f.write_text(complete + partial, encoding="utf-8")

        mid = _run(root, repo)["est_cost_usd_list"]
        if not _approx(mid, OPUS_CALL_COST):
            issues.append(f"a half-written line was counted: ${mid}, want ${OPUS_CALL_COST:.2f}")

        # Now the session finishes the line.
        f.write_text(complete + _line("m2", "claude-haiku-4-5", HAIKU_CALL, _ts(1)) + "\n",
                     encoding="utf-8")
        done = _run(root, repo)["est_cost_usd_list"]
        want = OPUS_CALL_COST + HAIKU_CALL_COST
        if not _approx(done, want):
            issues.append(f"completed line not picked up: ${done}, want ${want:.2f}")
    return issues


def check_since_window() -> list[str]:
    """--since must filter by the row timestamp, not by file mtime."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        (proj / "s1.jsonl").write_text(
            _line("old", "claude-opus-5", OPUS_CALL, _ts(90)) + "\n"
            + _line("new", "claude-haiku-4-5", HAIKU_CALL, _ts(1)) + "\n",
            encoding="utf-8",
        )
        out = _run(root, repo, "--since", "7", "--no-cache")
        if out["totals"]["calls"] != 1:
            issues.append(f"--since 7 kept {out['totals']['calls']} calls, want 1")
        if not _approx(out["est_cost_usd_list"], HAIKU_CALL_COST):
            issues.append(
                f"--since 7 total ${out['est_cost_usd_list']}, want "
                f"${HAIKU_CALL_COST:.2f} (the 90-day-old opus call must be excluded)"
            )
        allout = _run(root, repo, "--no-cache")
        if allout["totals"]["calls"] != 2:
            issues.append("the windowed run appears to have mutated the unwindowed result")
    return issues


def check_missing_root_is_skip_safe() -> list[str]:
    """No transcripts on this host is not a failure — CI has none."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, _, _ = _mkhost(Path(td))
        proc = subprocess.run(
            [sys.executable, str(LEDGER), "--root", str(Path(td) / "nope"),
             "--repo", str(repo)],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0:
            issues.append(f"a missing transcript root exited {proc.returncode}, want 0")
    return issues


def _price_one(model: str, usage: dict) -> dict:
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        (proj / "s1.jsonl").write_text(_line("m1", model, usage, _ts(1)) + "\n", encoding="utf-8")
        return _run(root, repo, "--no-cache")


def check_current_model_rates() -> list[str]:
    """Hand-computed from the published price page, 2026-12-31. A newer model
    must not inherit an older one's rate because its id starts the same way:
    opus-5-5 was priced as opus-5, 2.5x too high on cache reads."""
    issues = []
    for model, want in (
        # 1M in + 100K out + 2M 5m-writes + 10M reads
        ("claude-opus-5-5", 4.00 + 2.00 + 10.00 + 2.00),
        ("claude-opus-5-6[1m]", 4.00 + 2.00 + 10.00 + 2.00),
        ("claude-sonnet-5-6-20261101", 2.00 + 1.00 + 5.00 + 1.00),
        ("claude-sonnet-5", 2.00 + 1.00 + 5.00 + 2.00),
        ("claude-fable-5-2", 8.00 + 4.00 + 20.00 + 2.00),
    ):
        got = _price_one(model, OPUS_CALL)["est_cost_usd_list"]
        if not _approx(got, want):
            issues.append(f"{model} priced at ${got}, want ${want:.2f}")
    out = _price_one("claude-opus-5-9", OPUS_CALL)
    if out["est_cost_usd_list"] or "claude-opus-5-9" not in json.dumps(out):
        issues.append("a future opus-5-9 was given opus-5's rate instead of being reported unpriced")
    return issues


def check_haiku_long_prompt_tier() -> list[str]:
    """Haiku 5.5 costs 5x more on a call whose prompt is over 100K tokens."""
    issues = []
    for reads, want in ((90_000, 0.0509), (1_000_000, 0.30)):  # + 100K output
        usage = {"input_tokens": 0, "output_tokens": 100_000,
                 "cache_creation_input_tokens": 0, "cache_read_input_tokens": reads}
        got = _price_one("claude-haiku-5-5", usage)["est_cost_usd_list"]
        if not _approx(got, want, 0.006):
            issues.append(f"haiku-5-5 with a {reads:,}-token prompt: ${got}, want ${want}")
    return issues


def check_one_hour_cache_writes() -> list[str]:
    """1-hour writes cost 2x input; only the 5-minute ones cost 1.25x."""
    usage = dict(OPUS_CALL, cache_creation={
        "ephemeral_1h_input_tokens": 1_500_000, "ephemeral_5m_input_tokens": 500_000})
    want = 5.00 + 2.50 + (1.5 * 10.00 + 0.5 * 6.25) + 5.00
    got = _price_one("claude-opus-5", usage)["est_cost_usd_list"]
    return [] if _approx(got, want) else [f"1h cache writes: ${got}, want ${want:.2f}"]


def check_subagent_transcripts_are_counted() -> list[str]:
    """Subagents write to <session>/subagents/*.jsonl, not the top level."""
    issues = []
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        (proj / "s1.jsonl").write_text(
            _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n", encoding="utf-8")
        sub = proj / "s1" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-a.jsonl").write_text(
            _line("m1", "claude-opus-5", OPUS_CALL, _ts(1)) + "\n"
            + _line("m2", "claude-haiku-4-5", HAIKU_CALL, _ts(1)) + "\n", encoding="utf-8")
        for args in (("--no-cache",), (), ()):  # full, fills cache, reads cache
            out = _run(root, repo, *args)
            if out["totals"]["calls"] != 2 or not _approx(
                    out["est_cost_usd_list"], OPUS_CALL_COST + HAIKU_CALL_COST):
                issues.append(f"{args or 'cached'}: {out['totals']['calls']} calls, "
                              f"${out['est_cost_usd_list']}; want 2 calls, $27.00")
    return issues


def check_partial_output_rows_use_the_final_count() -> list[str]:
    """One reply is logged over several rows and the early ones can carry a
    partial output count. Bill the final one, once."""
    with tempfile.TemporaryDirectory() as td:
        _, repo, root, proj = _mkhost(Path(td))
        rows = [_line("m1", "claude-opus-5", dict(OPUS_CALL, output_tokens=n), _ts(1))
                for n in (7, 100_000, 7)]
        (proj / "s1.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
        out = _run(root, repo, "--no-cache")
        if out["totals"]["calls"] != 1 or not _approx(out["est_cost_usd_list"], OPUS_CALL_COST):
            return [f"{out['totals']['calls']} calls, ${out['est_cost_usd_list']}; "
                    f"want 1 call, ${OPUS_CALL_COST:.2f}"]
    return []


CHECKS = [
    check_partial_output_rows_use_the_final_count,
    check_current_model_rates,
    check_haiku_long_prompt_tier,
    check_one_hour_cache_writes,
    check_subagent_transcripts_are_counted,
    check_cost_arithmetic,
    check_cache_multipliers_are_applied,
    check_replayed_rows_are_deduped,
    check_unknown_model_is_reported_not_hidden,
    check_per_project_cost,
    check_scope_self_cannot_see_siblings,
    check_cache_agrees_with_full_rescan,
    check_partial_line_is_not_counted_twice,
    check_since_window,
    check_missing_root_is_skip_safe,
]


def main() -> int:
    print("=" * 64)
    print("EVAL: session ledger — the dollar figure is checked arithmetic")
    print("=" * 64)
    if not LEDGER.exists():
        print(f"  – bin/session-usage.py not installed at {LEDGER} — skipping")
        print("=" * 64)
        print("SKIPPED: session ledger not installed")
        return 0

    failed = False
    for check in CHECKS:
        try:
            issues = check()
        except Exception as exc:  # noqa: BLE001 — a crash is a failure, not a skip
            failed = True
            print(f"  ✗ {check.__name__}: raised {type(exc).__name__}: {exc}")
            continue
        if issues:
            failed = True
            print(f"  ✗ {check.__name__}: {len(issues)} issue(s)")
            for i in issues:
                print(f"      → {i}")
        else:
            print(f"  ✓ {check.__name__}")

    print("=" * 64)
    if failed:
        print("FAILED: the session cost report is wrong — the number dom is "
              "judged on cannot be trusted.")
        return 1
    print(f"PASSED: all {len(CHECKS)} checks against hand-computed fixtures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
