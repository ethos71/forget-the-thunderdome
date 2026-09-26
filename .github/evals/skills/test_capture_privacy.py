#!/usr/bin/env python3
"""Escalation-capture eval — off by default, and correct when on.

`_record_escalation` in agent_tools.py appends (task → failed local attempt →
accepted paid attempt) rows to `.dom/escalations.jsonl`. Those rows contain the
task prompt and both models' raw output, i.e. slices of the repo's source.

Two failures matter, and they pull in opposite directions:

  1. It writes when it should not. DOM_CAPTURE unset must mean NO file, in
     every consumer — several are public, and this is the same data class as
     the roster leak in DOM-20260713-4. A capture that quietly defaults on is
     a source-code leak with a training-data justification.
  2. It writes garbage when it should. A row missing the local raw output, or
     one recording a paid attempt that ALSO failed its test, poisons the
     dataset it exists to build — and does it silently, because an empty-ish
     JSONL still parses and still has a line count.

Oracle: real content written to a real temp file, then read back and compared
field by field. Per eval-policy, exit-code-only evidence is not accepted —
"the function returned" proves nothing about what landed on disk.

Fix site on failure: `_record_escalation` / `_escalation_capture_path` in
`.github/mcp/tools/agent_tools.py`.
"""

# fmt: off
# ^ Deliberate, and load-bearing. This file is vendored into consumer repos and
#   hash-pinned in MANIFEST.sha256, so a consumer's own formatter rewriting it
#   breaks test_toolkit_smoke's freshness check on the very commit that installs
#   it (a consumer, 2026-08-31). No single formatting is stable across configs —
#   verified 2026-09-02, an 88-formatted file is not clean at 100 or 120 — so the
#   file opts out of formatting entirely rather than chasing one line length.


import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _load_agent_tools():
    for cand in PROJECT_ROOT.rglob("agent_tools.py"):
        rel_parts = set(cand.relative_to(PROJECT_ROOT).parts)
        if not rel_parts & {".git", ".venv", "venv", "node_modules", ".claude"}:
            spec = importlib.util.spec_from_file_location("agent_tools_capture_eval", cand)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    return None


# Realistic fixture: a local model that emitted prose instead of edit fences
# (the documented llama3.2 failure mode) and a paid model that got it right.
_LOCAL_RAW = "Sure! I would change the timeout constant to 60 for you."
_PAID_RAW = (
    "src/config.py\n<<<<<<< SEARCH\nDEFAULT_TIMEOUT = 30\n=======\n"
    "DEFAULT_TIMEOUT = 60\n>>>>>>> REPLACE\n"
)
_PROMPT = "Update the DEFAULT_TIMEOUT constant from 30 to 60\n\nsrc/config.py:\n..."

_KWARGS = dict(
    change="Update the DEFAULT_TIMEOUT constant from 30 to 60",
    files=["src/config.py"],
    test="pytest test/test_config.py",
    local_model="qwen2.5-coder:7b",
    paid_model="anthropic/claude-haiku-4.5",
    reason="local test failed",
    local_capture={"prompt": _PROMPT, "raw": _LOCAL_RAW},
    paid_capture={"raw": _PAID_RAW},
)

_PASSING_PAID = {"status": "success", "test_passed": True}
_FAILING_PAID = {"status": "success", "test_passed": False}


def _run_case(mod, log_path: Path, env: dict, paid_result: dict) -> list[dict]:
    """Invoke _record_escalation under `env`; return the rows on disk."""
    saved = {k: os.environ.get(k) for k in ("DOM_CAPTURE", "DOM_CAPTURE_LOG")}
    try:
        for k in ("DOM_CAPTURE", "DOM_CAPTURE_LOG"):
            os.environ.pop(k, None)
        os.environ.update(env)
        mod._record_escalation(paid_result=paid_result, **_KWARGS)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]


def main() -> int:
    mod = _load_agent_tools()
    if mod is None:
        print("⚠️  agent_tools.py not found — skipping")
        return 0
    if not hasattr(mod, "_record_escalation"):
        print("❌ agent_tools.py has no _record_escalation — capture hook missing")
        return 1

    failures: list[str] = []

    with tempfile.TemporaryDirectory() as td:
        log = Path(td) / "escalations.jsonl"

        # 1. Off by default — the privacy case.
        rows = _run_case(mod, log, {"DOM_CAPTURE_LOG": str(log)}, _PASSING_PAID)
        if rows or log.exists():
            failures.append(
                "DOM_CAPTURE unset still wrote a capture file — this leaks repo "
                "source into every consumer, including the public ones"
            )

        # 2. Explicitly disabled is also off (not just "unset").
        rows = _run_case(
            mod, log, {"DOM_CAPTURE": "0", "DOM_CAPTURE_LOG": str(log)}, _PASSING_PAID
        )
        if rows or log.exists():
            failures.append("DOM_CAPTURE=0 still wrote a capture file")

        # 3. A paid attempt that ALSO failed teaches the wrong answer.
        rows = _run_case(
            mod, log, {"DOM_CAPTURE": "1", "DOM_CAPTURE_LOG": str(log)}, _FAILING_PAID
        )
        if rows:
            failures.append(
                f"wrote {len(rows)} row(s) for an escalation whose paid attempt "
                "failed its test — that trains the local model on a wrong answer"
            )

        # 4. Enabled + paid passed → exactly one row, with the REAL content.
        rows = _run_case(
            mod, log, {"DOM_CAPTURE": "1", "DOM_CAPTURE_LOG": str(log)}, _PASSING_PAID
        )
        if len(rows) != 1:
            failures.append(f"DOM_CAPTURE=1 wrote {len(rows)} rows, expected exactly 1")
        else:
            row = rows[0]
            checks = {
                "prompt": (row.get("prompt"), _PROMPT),
                "local.raw": (row.get("local", {}).get("raw"), _LOCAL_RAW),
                "paid.raw": (row.get("paid", {}).get("raw"), _PAID_RAW),
                "local.failure_reason": (
                    row.get("local", {}).get("failure_reason"), "local test failed",
                ),
                "task.change": (
                    row.get("task", {}).get("change"), _KWARGS["change"],
                ),
                "task.test": (row.get("task", {}).get("test"), _KWARGS["test"]),
            }
            for field, (got, want) in checks.items():
                if got != want:
                    failures.append(
                        f"row field {field!r} = {str(got)[:60]!r}, expected "
                        f"{str(want)[:60]!r} — a row missing this is not trainable"
                    )
            if not row.get("ts"):
                failures.append("row has no timestamp — rows can't be ordered or aged")

        # 5. Appends rather than truncates: a second escalation must not eat
        #    the first. (Same file, capture still on.)
        rows = _run_case(
            mod, log, {"DOM_CAPTURE": "1", "DOM_CAPTURE_LOG": str(log)}, _PASSING_PAID
        )
        if len(rows) != 2:
            failures.append(
                f"second escalation left {len(rows)} rows, expected 2 — capture "
                "is truncating, so every run loses the prior dataset"
            )

    if failures:
        print("❌ escalation-capture eval FAILED")
        for f in failures:
            print(f"   • {f}")
        return 1

    print("✅ escalation capture: off by default, appends real content when on")
    return 0


if __name__ == "__main__":
    sys.exit(main())
