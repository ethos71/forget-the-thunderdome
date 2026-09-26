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

import os
import re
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
    """Drive _dom_version_drift through each real state, reading its output.

    install.sh only exists in the dom SOURCE repo — every consumer installs
    it, but does not ship it (it's the installer, not an installed file).
    Found live 2026-08-31 via a consumer's install report: this crashed the
    whole check-policy section in every consumer with an unhandled
    FileNotFoundError. Skip this leg gracefully there; _dom_vercmp itself
    (check_vercmp, below) needs no install.sh and still runs everywhere.
    """
    issues = []
    install_sh = PROJECT_ROOT / "install.sh"
    if not install_sh.exists():
        print("  ⚠️  drift-states: install.sh not present (consumer repo) — skipping this leg")
        return []
    published = ""
    for line in install_sh.read_text(encoding="utf-8").splitlines():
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


def check_no_install_sh_present() -> list[str]:
    """Regression: install.sh only ever exists in the dom SOURCE repo. Every
    consumer runs this eval without one — found live 2026-08-31 via
    a consumer's install report, which crashed with FileNotFoundError."""
    if os.environ.get("DOM_SKIP_RECURSIVE_CHECK"):
        return []  # this IS the copy spawned below — don't copy-and-spawn again
    issues = []
    with tempfile.TemporaryDirectory() as td:
        fake = Path(td) / "consumerbot"
        (fake / ".github" / "evals" / "tools").mkdir(parents=True)
        (fake / ".github" / "commands").mkdir(parents=True)
        shutil.copy(__file__, fake / ".github" / "evals" / "tools" / "test_version_drift.py")
        for f in ("dom", "dom-tools.sh"):
            shutil.copy(PROJECT_ROOT / ".github" / "commands" / f, fake / ".github" / "commands" / f)
        # deliberately no install.sh at fake/ — that's the consumer shape
        result = subprocess.run(
            [sys.executable, str(fake / ".github" / "evals" / "tools" / "test_version_drift.py")],
            capture_output=True, text=True, timeout=30,
            env={**os.environ, "DOM_SKIP_RECURSIVE_CHECK": "1"},
        )
        if result.returncode != 0:
            issues.append(f"eval exited {result.returncode} with no install.sh present: {result.stderr}")
        if "skipping this leg" not in result.stdout:
            issues.append(f"missing-install.sh case did not print the skip line: {result.stdout!r}")
    return issues


def check_self_install() -> list[str]:
    """Regression: dom must not drift against ITSELF, and a self-install must
    not bake a local path into the template every consumer downloads.

    Both broke on 2026-09-02. `install.sh` aborted under `set -e` on its first
    self-copy (`cp x x`), so dom's own `.dom/VERSION` — the file `dom fleet`
    reads — sat 22 days behind dom's own DOM_VERSION constant, reporting dom as
    the stalest bot in its own fleet. Fixing that exposed the second one: an
    unguarded self-install rewrites `DOM_PROJECT_DIR` in dom-tools.sh with an
    absolute local path, and that file is the source every consumer installs.

    Skip-safe: only the dom source repo has install.sh, exactly like
    check_no_install_sh_present above.
    """
    install_sh = PROJECT_ROOT / "install.sh"
    version_file = PROJECT_ROOT / ".dom" / "VERSION"
    if not install_sh.exists():
        return []  # a consumer — nothing to self-install from

    issues = []
    m = re.search(r'^DOM_VERSION="([^"]+)"', install_sh.read_text(), re.MULTILINE)
    if not m:
        return ['install.sh has no DOM_VERSION="…" constant']
    constant = m.group(1)

    if version_file.exists():
        got = ""
        for line in version_file.read_text().splitlines():
            if line.startswith("dom_version="):
                got = line.split("=", 1)[1].strip()
        if got != constant:
            issues.append(
                f".dom/VERSION says {got or '(none)'} but install.sh ships {constant} — "
                "dom is stale against itself; re-run ./install.sh here"
            )
    else:
        issues.append(".dom/VERSION missing in the dom source repo — run ./install.sh here")

    tools = PROJECT_ROOT / ".github" / "commands" / "dom-tools.sh"
    if tools.exists():
        text = tools.read_text()
        if "DOM_PROJECT_DIR" not in text:
            issues.append(
                "dom-tools.sh has no DOM_PROJECT_DIR placeholder left — a self-install "
                "substituted it, and this file is what every consumer downloads"
            )
        baked = [ln.strip() for ln in text.splitlines() if str(PROJECT_ROOT) in ln]
        if baked:
            issues.append(f"dom-tools.sh has an absolute local path baked in: {baked[0][:70]}")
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
        ("no install.sh present (consumer shape)", check_no_install_sh_present()),
        ("self-install hygiene (dom vs itself)", check_self_install()),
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
