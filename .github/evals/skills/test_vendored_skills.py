#!/usr/bin/env python3
"""Universal eval — vendored Claude Code skills (superpowers + AI-DLC v1).

dom ships third-party skills into `.claude/skills/` (see VENDORED.md there):
superpowers v7.0.2 and AI-DLC v1.0.1 as a single `aidlc` skill. This eval
reads the real files, not exit codes, and fails when:

  - a file listed in `.claude/skills/FILES` is missing, or has lost its
    executable bit;
  - a vendored skill's SKILL.md has no frontmatter, a `name:` that differs
    from its folder, or an empty `description:` (Claude Code will not load it);
  - a `superpowers:<skill>` plugin-namespaced reference survived vendoring
    (project skills are invoked by bare name, so it points nowhere);
  - `aidlc/SKILL.md` names a rule-detail file its `references/` lacks;
  - an excluded skill (`diagnosing-superpowers`) is present;
  - the AI-DLC v2 ENGINE is wired in: Bedrock env or `aidlc` hooks in
    `.claude/settings*.json`. That is exactly what took a bot down on
    2026-09-20. Only the v1 rules are allowed.
"""

# fmt: off
# ^ Vendored into consumers and hash-pinned in MANIFEST.sha256; a consumer's
#   formatter rewriting it would break test_toolkit_smoke's freshness check.


import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILLS = PROJECT_ROOT / ".claude" / "skills"
LISTING = SKILLS / "FILES"

EXCLUDED = {"diagnosing-superpowers"}
REQUIRED = {
    "aidlc", "brainstorming", "test-driven-development", "systematic-debugging",
    "writing-plans", "executing-plans", "verification-before-completion",
    "using-superpowers",
}
ENGINE_MARKERS = ("CLAUDE_CODE_USE_BEDROCK", "aidlc engine", "ANTHROPIC_BEDROCK")


def _listed() -> list[tuple[str, str]]:
    rows = []
    for raw in LISTING.read_text(encoding="utf-8").splitlines():
        parts = raw.split(" ", 1)
        if len(parts) == 2 and parts[1].strip():
            rows.append((parts[0], parts[1].strip()))
    return rows


def _frontmatter(text: str) -> dict[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def check() -> list[str]:
    if not LISTING.is_file():
        return [".claude/skills/FILES missing — rerun install.sh (vendored skills not installed)"]
    issues = []
    rows = _listed()
    skill_dirs = sorted({p.split("/", 1)[0] for _, p in rows if "/" in p and not p.startswith(".")})

    for mode, rel in rows:
        f = SKILLS / rel
        if not f.is_file():
            issues.append(f"listed but missing: .claude/skills/{rel}")
        elif mode == "x" and not (f.stat().st_mode & 0o111):
            issues.append(f"lost executable bit: .claude/skills/{rel}")

    for d in sorted(REQUIRED - set(skill_dirs)):
        issues.append(f"required vendored skill not in FILES: {d}")

    for d in skill_dirs:
        sk = SKILLS / d / "SKILL.md"
        if not sk.is_file():
            issues.append(f"{d}/: no SKILL.md")
            continue
        fm = _frontmatter(sk.read_text(encoding="utf-8"))
        if fm.get("name") != d:
            issues.append(f"{d}/SKILL.md: frontmatter name {fm.get('name')!r} != folder {d!r}")
        if not fm.get("description"):
            issues.append(f"{d}/SKILL.md: empty description")

    for d in skill_dirs:
        for f in (SKILLS / d).rglob("*"):
            if f.is_file() and f.suffix in {".md", ""}:
                hits = re.findall(r"superpowers:[a-z][a-z-]+", f.read_text(encoding="utf-8", errors="ignore"))
                if hits:
                    issues.append(f"{f.relative_to(SKILLS)}: plugin-namespaced ref(s) {sorted(set(hits))} — use bare skill names")

    aidlc = SKILLS / "aidlc" / "SKILL.md"
    if aidlc.is_file():
        for ref in sorted(set(re.findall(r"`((?:common|inception|construction|operations|extensions)/[\w./-]+\.md)`", aidlc.read_text(encoding="utf-8")))):
            if not (SKILLS / "aidlc" / "references" / ref).is_file():
                issues.append(f"aidlc/SKILL.md names references/{ref}, which is missing")

    for d in sorted(EXCLUDED):
        if (SKILLS / d).exists():
            issues.append(f"excluded skill present: .claude/skills/{d} (see VENDORED.md for why)")

    for s in sorted((PROJECT_ROOT / ".claude").glob("settings*.json")):
        text = s.read_text(encoding="utf-8", errors="ignore")
        for marker in ENGINE_MARKERS:
            if marker in text:
                issues.append(f"{s.relative_to(PROJECT_ROOT)} contains {marker!r} — the AI-DLC v2 engine is banned; v1 rules only")

    return issues


def main() -> int:
    print("=" * 60)
    print("vendored-skills eval — superpowers + AI-DLC v1 in .claude/skills/")
    print("=" * 60)
    issues = check()
    if issues:
        print(f"  ✗ {len(issues)} issue(s):")
        for i in issues:
            print(f"    - {i}")
        return 1
    rows = _listed() if LISTING.is_file() else []
    n = len({p.split('/', 1)[0] for _, p in rows if '/' in p and not p.startswith('.')})
    print(f"  ✓ {n} vendored skills, {len(rows)} files present, frontmatter valid, no engine wiring")
    return 0


if __name__ == "__main__":
    sys.exit(main())
