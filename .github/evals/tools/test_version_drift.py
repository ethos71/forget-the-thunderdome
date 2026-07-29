#!/usr/bin/env python3
"""Eval — `dom status` reports toolkit drift against @dom correctly.

`.dom/VERSION` records what install.sh last wrote here; `dom status` and
`dom update --check` compare it to @dom's published DOM_VERSION. The whole
point is a bot knowing it is stale, so the comparison has to be right in the
cases that actually bite:

  - Versions are YYYY.MM.DD[.N]. A *string* compare puts 2026.07.28.10 BELOW
    2026.07.28.2 — a bot on the 10th patch of a day would be told it's behind
    forever, or worse, told it's current when it isn't. _dom_vercmp must
    compare field-by-field numerically.
  - Zero-padded months are octal traps in bash arithmetic: a bare $((08))
    is a syntax error. The 10# prefix must survive any refactor.
  - `dom update --check` must EXIT NONZERO when behind (or when .dom/VERSION
    is absent entirely), so cron and CI can gate on staleness instead of
    parsing output.

Runs the real shell functions — no reimplementation of the comparison here,
or the eval would pass while the shipped code is broken.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
TOOLS = PROJECT_ROOT / ".github" / "commands" / "dom-tools.sh"
DOM_CMD = PROJECT_ROOT / ".github" / "commands" / "dom"

# (a, b, expected _dom_vercmp result)
VERCMP_CASES = [
    ("2026.07.14", "2026.07.28", "-1", "older date is behind"),
    ("2026.07.28", "2026.07.28", "0", "same version is current"),
    ("2026.07.28", "2026.07.14", "1", "newer date is ahead"),
    ("2026.07.28", "2026.07.28.1", "-1", "a patch release is newer than its base"),
    ("2026.07.28.2", "2026.07.28.10", "-1", "patch 10 > patch 2 (string compare fails here)"),
    ("2026.07.28.10", "2026.07.28.2", "1", "patch 10 > patch 2, reversed"),
    ("2026.08.08", "2026.09.09", "-1", "08/09 must not be read as octal"),
    ("2026.09.09", "2026.08.08", "1", "08/09 octal trap, reversed"),
]


def _sh(snippet: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-c", f'set +u; source "{TOOLS}"; set -u\n{snippet}'],
        capture_output=True, text=True, timeout=30, cwd=cwd or PROJECT_ROOT,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(Path.home()),
             "DOM_SOURCE": str(PROJECT_ROOT), "DOM_VERSION_CHECK": "0"},
    )


def check_vercmp() -> list[str]:
    issues = []
    for a, b, want, why in VERCMP_CASES:
        got = _sh(f'_dom_vercmp "{a}" "{b}"').stdout.strip()
        if got != want:
            issues.append(f"_dom_vercmp {a} {b} → {got!r}, want {want!r} ({why})")
    return issues


def check_drift_states() -> list[str]:
    """Drive _dom_version_drift through each real state, reading its output."""
    issues = []
    published = ""
    for line in (PROJECT_ROOT / "install.sh").read_text(encoding="utf-8").splitlines():
        if line.startswith("DOM_VERSION="):
            published = line.split('"')[1]
            break
    if not published:
        return ["install.sh has no DOM_VERSION= line — nothing to compare against"]

    with tempfile.TemporaryDirectory() as td:
        fake = Path(td) / "fakebot"
        (fake / ".github" / "commands").mkdir(parents=True)
        for f in ("dom", "dom-tools.sh"):
            shutil.copy(PROJECT_ROOT / ".github" / "commands" / f, fake / ".github" / "commands" / f)
        tools = fake / ".github" / "commands" / "dom-tools.sh"

        def run(snippet: str) -> str:
            return subprocess.run(
                ["bash", "-c", f'set +u; source "{tools}"; set -u\n{snippet}'],
                capture_output=True, text=True, timeout=30,
                env={"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(Path.home()),
                     "DOM_SOURCE": str(PROJECT_ROOT), "DOM_VERSION_CHECK": "0"},
            ).stdout

        # State 1: no .dom/VERSION at all (a pre-2026.07.28 install).
        out = run("_dom_version_drift")
        if "no .dom/VERSION" not in out:
            issues.append(f"missing .dom/VERSION not reported; got: {out.strip()!r}")

        vfile = fake / ".dom" / "VERSION"
        vfile.parent.mkdir(exist_ok=True)

        # State 2: behind — must name both versions and tell the bot what to run.
        vfile.write_text("dom_version=2026.07.14\nbot=fakebot\nbranch=main\n")
        out = run("_dom_version_drift")
        for want in ("2026.07.14", published, "dom update"):
            if want not in out:
                issues.append(f"behind-state output missing {want!r}; got: {out.strip()!r}")

        # State 3: current.
        vfile.write_text(f"dom_version={published}\nbot=fakebot\nbranch=main\n")
        out = run("_dom_version_drift")
        if "current" not in out.lower():
            issues.append(f"current-state not reported as current; got: {out.strip()!r}")

        # State 4: ahead.
        vfile.write_text("dom_version=2099.01.01\nbot=fakebot\nbranch=main\n")
        out = run("_dom_version_drift")
        if "AHEAD" not in out:
            issues.append(f"ahead-state not reported as ahead; got: {out.strip()!r}")

        # `dom update --check` must exit nonzero when behind, zero when current.
        dom = fake / ".github" / "commands" / "dom"
        dom.chmod(0o755)
        env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": str(Path.home()),
               "DOM_SOURCE": str(PROJECT_ROOT), "DOM_VERSION_CHECK": "0"}
        vfile.write_text("dom_version=2026.07.14\nbot=fakebot\nbranch=main\n")
        rc = subprocess.run([str(dom), "update", "--check"], capture_output=True,
                            text=True, timeout=30, env=env).returncode
        if rc == 0:
            issues.append("`dom update --check` exited 0 while behind — cron/CI can't gate on it")
        vfile.write_text(f"dom_version={published}\nbot=fakebot\nbranch=main\n")
        rc = subprocess.run([str(dom), "update", "--check"], capture_output=True,
                            text=True, timeout=30, env=env).returncode
        if rc != 0:
            issues.append(f"`dom update --check` exited {rc} while current — false staleness alarm")

    return issues


def main() -> int:
    print("=" * 64)
    print("version-drift eval — dom status knows when a bot is stale")
    print("=" * 64)

    if not TOOLS.exists() or not DOM_CMD.exists():
        print("  dom-tools.sh / dom command not installed — skipping")
        print("=" * 64)
        return 0
    if not shutil.which("bash"):
        print("  no bash — skipping")
        return 0

    failed = False
    for label, issues in (
        (f"version comparison ({len(VERCMP_CASES)} cases)", check_vercmp()),
        ("drift states + --check exit codes", check_drift_states()),
    ):
        if issues:
            failed = True
            print(f"  ✗ {label}: {len(issues)} issue(s)")
            for i in issues:
                print(f"      → {i}")
        else:
            print(f"  ✓ {label}")

    print("=" * 64)
    if failed:
        print("FAILED: drift reporting is wrong — a stale bot would not be told it is stale.")
        return 1
    print("PASSED: drift reported correctly in every state; --check gates on staleness")
    return 0


if __name__ == "__main__":
    sys.exit(main())
