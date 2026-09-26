#!/usr/bin/env python3
"""Prompt-shape eval — every `.github/prompts/<name>.md` must hold a
consistent shape: frontmatter with `name:` == filename, non-empty
`description:`, and (when present) a `model:` that is a tier alias.

Modeled directly on `test_role_shape.py`. Prompts are paste-ready
instruction blocks a session runs end to end (see
`.github/prompts/README.md`) — without this rule the library rots into
untitled scratch notes nobody can find by name, and a `model:` pin drifts
into a dated id that bypasses the cheapest-capable-wins router.

`README.md` inside `prompts/` is exempt — it's the index, not a prompt.

Skips cleanly if `.github/prompts/` doesn't exist yet (greenfield/fresh
project, same posture as `test_role_shape.py` and
`test_memory_architecture.py`).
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

EXEMPT_FILES = {"README.md"}
REQUIRED_FRONTMATTER = ("name", "description")
ALLOWED_MODEL_PINS = {"ollama", "haiku", "sonnet", "opus", "auto"}


def _parse_frontmatter(text: str) -> dict[str, str]:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end < 0:
        return {}
    body = text[3:end].strip()
    out: dict[str, str] = {}
    key: str | None = None
    buf: list[str] = []
    for raw in body.splitlines():
        m = re.match(r"^([a-zA-Z_][a-zA-Z0-9_-]*)\s*:\s*(.*)$", raw)
        if m:
            if key is not None:
                out[key] = " ".join(buf).strip()
            key = m.group(1)
            val = m.group(2).strip()
            buf = [val] if val and val not in (">-", ">") else []
        else:
            if key:
                buf.append(raw.strip())
    if key is not None:
        out[key] = " ".join(buf).strip()
    return out


def _score_prompt(prompt_md: Path) -> list[str]:
    issues: list[str] = []
    expected_name = prompt_md.stem
    text = prompt_md.read_text()

    fm = _parse_frontmatter(text)
    if not fm:
        issues.append("missing frontmatter (--- ... ---)")
        return issues

    if fm.get("name") != expected_name:
        issues.append(f"frontmatter name={fm.get('name')!r} ≠ filename {expected_name!r}")

    for field in REQUIRED_FRONTMATTER:
        if field == "name":
            continue
        if not fm.get(field):
            issues.append(f"frontmatter {field}: empty")

    pin = fm.get("model", "").strip().strip("'\"")
    if pin and pin.lower() not in ALLOWED_MODEL_PINS:
        issues.append(
            f"model: {pin!r} is not a tier alias — use one of {sorted(ALLOWED_MODEL_PINS)}"
        )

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
    print(f"prompt-shape eval — {len(prompts)} prompts")
    print("=" * 60)

    failed = 0
    for prompt in prompts:
        issues = _score_prompt(prompt)
        if issues:
            failed += 1
            print(f"  ✗ {prompt.stem}")
            for i in issues:
                print(f"      → {i}")
        else:
            print(f"  ✓ {prompt.stem}")

    print("=" * 60)
    if failed:
        print(f"FAILED: {failed} prompt shape issue(s)")
        print("Reference: .github/prompts/README.md → 'Frontmatter contract'.")
        return 1
    print(f"PASSED: all {len(prompts)} prompts hold the required shape")
    return 0


if __name__ == "__main__":
    sys.exit(main())
