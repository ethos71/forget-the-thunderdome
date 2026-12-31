#!/usr/bin/env python3
"""check-rates — verify dom's OpenRouter aliases + rate table against the live catalog.

Two checks (found necessary 2026-07-10, when 4 of 5 paid alias targets turned
out not to exist — dots-vs-dashes — and the opus rate was 3x stale):

  1. Every _OPENROUTER_ALIASES target in agent_tools.py EXISTS on OpenRouter.
  2. Every _OPENROUTER_RATES entry is within 2x of the live price BAND.

The band (LLAMA-RATE-FLAP, 2026-09-28): dom does not pin an OpenRouter
provider (no `provider` field in agent_tools.py request bodies), so a call is
billed by whichever endpoint OpenRouter routes it to. The catalog's headline
price for llama-3.3-70b flipped between $0.10/$0.32 and $0.71/$0.71 run to
run, and every edit of the table constant just moved the failure to the next
weekly run. So a rate is "current" when it sits within 2x of the [min, max]
price band across the model's live endpoints
(GET {base}/models/{author}/{slug}/endpoints), headline price included —
stale only if below min/2 or above max*2. If the endpoints call fails, the
band collapses to the headline price (the old behaviour).

Run it ad hoc or from the weekly report cron (Phase 4). Requires network;
exits 2 (not 1) when the catalog is unreachable so cron can tell "stale
config" from "no internet".

Usage: check-rates.py [--agent-tools PATH] [--base-url URL]
"""

import argparse
import ast
import json
import re
import sys
import urllib.request
from pathlib import Path

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=20) as resp:
        return json.loads(resp.read())


def _per_mtok(pricing: dict, field: str) -> float:
    try:
        return float(pricing.get(field, 0) or 0) * 1e6
    except (TypeError, ValueError):
        return 0.0


def _price_band(base_url: str, model: dict) -> tuple[tuple[float, float], tuple[float, float], str]:
    """Return ((in_lo, in_hi), (out_lo, out_hi), source) in $/Mtok for a catalog model.

    Band = every positive endpoint price plus the headline price. A $0 price is
    dropped — it would make the lower edge meaningless. Endpoint fetch failure
    degrades to the headline price alone.
    """
    head = model.get("pricing", {})
    ins = [_per_mtok(head, "prompt")]
    outs = [_per_mtok(head, "completion")]
    source = "headline only"
    try:
        eps = _get_json(f"{base_url}/models/{model['id']}/endpoints")["data"]["endpoints"]
        for ep in eps:
            ins.append(_per_mtok(ep.get("pricing", {}), "prompt"))
            outs.append(_per_mtok(ep.get("pricing", {}), "completion"))
        source = f"{len(eps)} endpoints"
    except Exception:
        pass  # silent-ok: fall back to the headline price (reported via `source`)
    ins = [x for x in ins if x > 0] or [0.0]
    outs = [x for x in outs if x > 0] or [0.0]
    return (min(ins), max(ins)), (min(outs), max(outs)), source


def _within_2x(rate: float, band: tuple[float, float]) -> bool:
    lo, hi = band
    if hi <= 0:
        return True  # no live price to compare against
    return rate * 2 >= lo and rate <= hi * 2


def _fmt_band(band: tuple[float, float]) -> str:
    lo, hi = band
    return f"{lo:g}" if lo == hi else f"{lo:g}-{hi:g}"


def _find_agent_tools(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    # repo root = 4 levels up from this script (.github/skills/dom-usage/scripts/)
    root = Path(__file__).resolve().parents[4]
    for cand in root.rglob("agent_tools.py"):
        # Relative to root — the root itself may live under a filtered dir
        # name (e.g. .claude/worktrees/<agent>/); only prune descent dirs.
        parts = set(cand.relative_to(root).parts)
        if not parts & {".git", ".venv", "venv", "node_modules", ".claude"}:
            return cand
    raise SystemExit(f"agent_tools.py not found under {root} (use --agent-tools)")


def _extract_dict(source: str, name: str) -> dict:
    """Pull a top-level dict literal (values may be strings or tuples) out of the module source."""
    m = re.search(rf"^{name}[^=]*=\s*{{", source, re.MULTILINE)
    if not m:
        raise SystemExit(f"{name} not found in agent_tools.py")
    start = source.index("{", m.start())
    depth, i = 0, start
    while i < len(source):
        depth += {"{": 1, "}": -1}.get(source[i], 0)
        if depth == 0:
            break
        i += 1
    return ast.literal_eval(source[start : i + 1])


def main() -> int:
    ap = argparse.ArgumentParser(description="verify OpenRouter aliases + rates against live catalog")
    ap.add_argument("--agent-tools", help="path to agent_tools.py (default: autodetect)")
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL,
                    help=f"OpenRouter API base (default: {DEFAULT_BASE_URL}; tests point it at a fixture server)")
    args = ap.parse_args()
    base_url = args.base_url.rstrip("/")

    at_path = _find_agent_tools(args.agent_tools)
    src = at_path.read_text(encoding="utf-8")
    aliases = _extract_dict(src, "_OPENROUTER_ALIASES")
    rates = _extract_dict(src, "_OPENROUTER_RATES")

    try:
        catalog = {m["id"]: m for m in _get_json(f"{base_url}/models")["data"]}
    except Exception as e:
        print(f"⚠ cannot reach OpenRouter catalog ({e}) — currency unknown, not failing")
        return 2

    print("=" * 64)
    print(f"check-rates — {at_path}")
    print("=" * 64)
    issues = 0

    # 1) every alias target exists
    for alias, target in sorted(aliases.items()):
        if target in catalog:
            print(f"  ✓ alias {alias:<14} → {target}")
        else:
            issues += 1
            print(f"  ✗ alias {alias:<14} → {target}  DOES NOT EXIST on OpenRouter")

    # 2) every rate within 2x of live price for the models we actually route to
    print("-" * 64)
    for key, (r_in, r_out) in rates.items():
        live = next((catalog[t] for t in aliases.values() if key in t and t in catalog), None)
        if live is None:
            print(f"  · rate '{key}' — no routed model matches; skipped")
            continue
        b_in, b_out, source = _price_band(base_url, live)
        live_s = f"live ${_fmt_band(b_in)}/{_fmt_band(b_out)} ({source})"
        if _within_2x(r_in, b_in) and _within_2x(r_out, b_out):
            print(f"  ✓ rate  {key:<22} table ${r_in}/{r_out}  {live_s}")
        else:
            issues += 1
            print(f"  ✗ rate  {key:<22} table ${r_in}/{r_out}  {live_s}  (>2x outside band)")

    print("=" * 64)
    if issues:
        print(f"FAILED: {issues} stale alias/rate entr(y/ies) — update agent_tools.py + usage.py mirror")
        return 1
    print("PASSED: all alias targets exist; rates within 2x of the live price band")
    return 0


if __name__ == "__main__":
    sys.exit(main())
