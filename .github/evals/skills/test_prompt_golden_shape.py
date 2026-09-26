#!/usr/bin/env python3
"""Prompt golden-shape eval — every `.github/prompts/<name>.md` must have
at least one golden scenario under `.github/evals/ai/golden/<name>/`.

Modeled directly on `test_prompt_shape.py`, but for behavior instead of
frontmatter: `test_prompt_shape.py` catches a malformed prompt file, this
one catches a prompt nobody has ever pinned down "correct" for — a prompt
can hold perfect shape and still be wrong (stale file paths, a `model:`
tier too cheap for what it actually does) with nothing today to notice
when its wording drifts.

Zero LLM calls, zero network — this is the cheap, always-run half of the
PROMPT-GOLDEN-SETS design (see `TODO.md`). The other half — an opt-in
runner that actually executes a prompt against its golden scenarios and
judges the output — is deliberately NOT this eval; that needs a real model
call and stays skip-safe in the `ai/` bucket like
`test_classifier_calibration.py`, not in the unconditional gate.

A golden scenario file only needs a non-empty `## Input` and a non-empty
`## Expected` section — no frontmatter, no fixed filename beyond being a
`.md` file under the prompt's own golden directory.

`.dom/prompts/` (bot-local prompts) are exempt — they're each bot's own
retrofit burden, never dom-authored, never hash-pinned; this eval only
walks the shipped `.github/prompts/` library.

Skips cleanly if `.github/prompts/` doesn't exist yet, same posture as
`test_prompt_shape.py`.
"""

# fmt: off
# ^ Deliberate, and load-bearing. This file is vendored into consumer repos and
#   hash-pinned in MANIFEST.sha256, so a consumer's own formatter rewriting it
#   breaks test_toolkit_smoke's freshness check on the very commit that installs
#   it (a consumer, 2026-08-31). No single formatting is stable across configs —
#   verified 2026-09-02, an 88-formatted file is not clean at 100 or 120 — so the
#   file opts out of formatting entirely rather than chasing one line length.


import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROMPTS_DIR = PROJECT_ROOT / ".github" / "prompts"
GOLDEN_DIR = PROJECT_ROOT / ".github" / "evals" / "ai" / "golden"

EXEMPT_FILES = {"README.md"}
REQUIRED_SECTIONS = ("## Input", "## Expected")


def _section_body(text: str, heading: str) -> str:
    m = re.search(rf"^{re.escape(heading)}\s*$", text, flags=re.MULTILINE)
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, flags=re.MULTILINE)
    body = rest[: nxt.start()] if nxt else rest
    return body.strip()


def _score_scenario(scenario_md: Path) -> list[str]:
    issues: list[str] = []
    text = scenario_md.read_text()
    for heading in REQUIRED_SECTIONS:
        if not _section_body(text, heading):
            issues.append(f"missing or empty {heading!r} section")
    return issues


def _score_prompt(prompt_stem: str) -> list[str]:
    golden_dir = GOLDEN_DIR / prompt_stem
    if not golden_dir.is_dir():
        return [f"no golden dir — expected {golden_dir.relative_to(PROJECT_ROOT)}/"]

    scenarios = sorted(golden_dir.glob("*.md"))
    if not scenarios:
        return [f"golden dir exists but holds no *.md scenario files: {golden_dir.relative_to(PROJECT_ROOT)}/"]

    issues: list[str] = []
    for scenario in scenarios:
        for issue in _score_scenario(scenario):
            issues.append(f"{scenario.name}: {issue}")
    return issues


def main() -> int:
    if not PROMPTS_DIR.is_dir():
        print(f"⚠️  Skipping — {PROMPTS_DIR} not found")
        return 0

    prompts = sorted(p for p in PROMPTS_DIR.glob("*.md") if p.name not in EXEMPT_FILES)
    if not prompts:
        print(f"⚠️  Skipping — no prompt files under {PROMPTS_DIR}")
        return 0

    print("=" * 60)
    print(f"prompt-golden-shape eval — {len(prompts)} prompts")
    print("=" * 60)

    failed = 0
    for prompt in prompts:
        issues = _score_prompt(prompt.stem)
        if issues:
            failed += 1
            print(f"  ✗ {prompt.stem}")
            for i in issues:
                print(f"      → {i}")
        else:
            print(f"  ✓ {prompt.stem}")

    print("=" * 60)
    if failed:
        print(f"FAILED: {failed} prompt(s) missing a golden scenario")
        print("Reference: .github/evals/ai/golden/<name>/*.md — needs '## Input' + '## Expected'.")
        return 1
    print(f"PASSED: all {len(prompts)} prompts hold >=1 golden scenario")
    return 0


if __name__ == "__main__":
    sys.exit(main())
