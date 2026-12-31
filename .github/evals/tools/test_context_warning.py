#!/usr/bin/env python3
"""Eval — the long-session hook warns once, on real numbers, and never blocks.

`.github/scripts/dom-context-warning.py` is a UserPromptSubmit hook. Cost is
driven by the context carried on every call, so past ~250K tokens it says one
thing, once: finish the task, save state, /clear.

Runs the real script as a subprocess. `fixtures/context-transcript.jsonl` is
the tail of a real Claude Code transcript with all text redacted; record types
and token counts are untouched. Skip-safe: passes where the hook isn't installed.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
HOOK = PROJECT_ROOT / ".github" / "scripts" / "dom-context-warning.py"
TEMPLATE = PROJECT_ROOT / ".github/skills/bootstrap/templates/claude-settings.json.template"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "context-transcript.jsonl"


def _row(total: int, sidechain: bool = False) -> str:
    return json.dumps({
        "type": "assistant", "isSidechain": sidechain,
        "message": {"role": "assistant", "usage": {
            "input_tokens": 2, "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": max(total - 2, 0) if total else 0,
            "output_tokens": 5} if total else {"input_tokens": 0}},
    })


def _run(tmp: Path, transcript, session: str = "s1", raw: str | None = None, **env):
    payload = raw if raw is not None else json.dumps({
        "hook_event_name": "UserPromptSubmit", "session_id": session,
        "transcript_path": str(transcript), "cwd": str(tmp), "prompt": "hi"})
    base = {k: v for k, v in os.environ.items() if k != "DOM_CONTEXT_WARN_TOKENS"}
    return subprocess.run([sys.executable, str(HOOK)], input=payload, text=True,
                          capture_output=True, timeout=10,
                          env={**base, "TMPDIR": str(tmp), **env})


def _write(tmp: Path, *lines: str) -> Path:
    p = tmp / "t.jsonl"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def _silent(r, label: str) -> list[str]:
    if r.returncode != 0 or r.stdout.strip():
        return [f"{label}: expected silence and exit 0, got rc={r.returncode} {r.stdout[:120]!r}"]
    return []


def _warned(r, label: str, *needles: str) -> list[str]:
    try:
        out = json.loads(r.stdout)
        human = out["systemMessage"]
        model = out["hookSpecificOutput"]["additionalContext"]
    except (ValueError, KeyError) as e:
        return [f"{label}: no usable warning ({e!r}); rc={r.returncode} {r.stdout[:120]!r}"]
    issues = [f"{label}: {n!r} missing from the warning" for n in needles
              if n not in human or n not in model]
    if r.returncode != 0 or "decision" in out or out.get("continue") is False:
        issues.append(f"{label}: the hook must never block a prompt")
    return issues


def check_real_transcript(tmp: Path) -> list[str]:
    # Expected figure comes from the fixture itself, not from the hook.
    rows = [json.loads(x) for x in FIXTURE.read_text(encoding="utf-8").splitlines()]
    u = [r for r in rows if r["type"] == "assistant" and not r["isSidechain"]][-1]["message"]["usage"]
    total = u["input_tokens"] + u["cache_creation_input_tokens"] + u["cache_read_input_tokens"]
    issues = [] if total > 250_000 else ["fixture is no longer a >250K session"]
    issues += _warned(_run(tmp, FIXTURE), "real transcript", f"{round(total / 1000)}K", "/clear", "TODO.md")
    issues += _silent(_run(tmp, FIXTURE), "second prompt, same session")
    issues += _warned(_run(tmp, FIXTURE, session="s2"), "a different session")
    return issues


def check_threshold(tmp: Path) -> list[str]:
    t = _write(tmp, _row(249_000))
    return (_silent(_run(tmp, t), "249K")
            + _warned(_run(tmp, t, DOM_CONTEXT_WARN_TOKENS="100000"), "env override", "249K"))


def check_uses_current_context(tmp: Path) -> list[str]:
    """After /compact the context is small again; an old peak must not warn."""
    return _silent(_run(tmp, _write(tmp, _row(900_000), _row(40_000))), "compacted session")


def check_skips_noise_rows(tmp: Path) -> list[str]:
    small = _write(tmp, _row(40_000), _row(900_000, sidechain=True))
    issues = _silent(_run(tmp, small), "subagent row")
    big = _write(tmp, _row(300_000), _row(0), '{"type": "user"', "[]")
    return issues + _warned(_run(tmp, big), "zero-usage, torn and non-object rows", "300K")


def check_huge_trailing_line(tmp: Path) -> list[str]:
    """Real transcripts carry single lines over 500 KB after the last usage."""
    blob = json.dumps({"type": "user", "content": "x" * 1_500_000})
    return _warned(_run(tmp, _write(tmp, _row(300_000), blob)), "1.5 MB trailing line", "300K")


def check_never_fails(tmp: Path) -> list[str]:
    issues = _silent(_run(tmp, tmp / "absent.jsonl"), "missing transcript")
    for raw in ("", "not json", "[]", "{}", '{"transcript_path": 5, "session_id": null}'):
        issues += _silent(_run(tmp, None, raw=raw), f"stdin {raw!r}")
    t = _write(tmp, _row(300_000))
    issues += _warned(_run(tmp, t, DOM_CONTEXT_WARN_TOKENS="lots"), "bad env value", "300K")
    sub = tmp / "sub"
    sub.mkdir()
    issues += _warned(_run(sub, t, session="../../escape"), "path-like session id")
    if [p for p in tmp.rglob("*escape*") if sub not in p.parents]:
        issues.append("a path-like session id wrote its marker outside the temp dir")
    return issues


def check_template_wires_it(_tmp: Path) -> list[str]:
    if not TEMPLATE.is_file():
        return []
    hooks = json.loads(TEMPLATE.read_text(encoding="utf-8"))["hooks"]
    if "dom-context-warning.py" not in json.dumps(hooks.get("UserPromptSubmit", [])):
        return ["settings template does not wire the hook under UserPromptSubmit"]
    return []


def main() -> int:
    print("context-warning eval — one warning per long session, never a block")
    if not HOOK.is_file():
        if (PROJECT_ROOT / ".github" / "dom-bots.json").is_file():
            print(f"  ✗ {HOOK.name} missing from dom itself")
            return 1
        print(f"  – {HOOK.name} not installed — skipping")
        return 0
    failed = 0
    for check in (check_real_transcript, check_threshold, check_uses_current_context,
                  check_skips_noise_rows, check_huge_trailing_line, check_never_fails,
                  check_template_wires_it):
        with tempfile.TemporaryDirectory() as td:
            issues = check(Path(td))
        print(f"  {'✗' if issues else '✓'} {check.__name__}")
        for i in issues:
            print(f"      - {i}")
        failed += bool(issues)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
