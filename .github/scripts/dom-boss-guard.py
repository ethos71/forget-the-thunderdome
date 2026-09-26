#!/usr/bin/env python3
"""dom PreToolUse hook — mechanically enforce "@dom never implements in a bot".

Wired via `.claude/settings.json`'s `hooks.PreToolUse` (dom's own live file;
consumers get `.claude/settings.json.example` and adopt it themselves —
install.sh never overwrites a live settings.json, so landing this file in a
bot CANNOT change that bot's behaviour until the bot opts in).

Why this exists. `.dom/BOSS.md` and `TODO.md`'s operating model both say the
same thing in prose: @dom writes a bot's `TODO.md` and memory, and nothing
else; the owning bot implements. On 2026-07-12 a session read that prose and
did it anyway — dumped the whole toolkit uncommitted into a bot's
working tree and created branches and worktrees there. The bot spent a day
reverting it and cleaning 31 stale worktrees. The rule was already written
down. Prose does not stop a tool call; a hook does.

The rule, generalised so it is worth shipping fleet-wide. Not "@dom may not
write into a bot" (that needs the private roster, which must never land in a
consumer — DOM-20260713-4) but the roster-free superset:

    No repo may write into a SIBLING repo's tree,
    except that sibling's TODO.md or docs/robots/MEMORY.md.

In dom that is exactly the boss rule. In any bot it is the same protection
pointing the other way — a session in one bot cannot quietly edit
another. Siblings are discovered structurally (git repos beside this one under
the workspace root), so no roster is read and none is needed.

What is denied:

  Edit / Write / MultiEdit / NotebookEdit   a resolved path inside a sibling
                                            repo that is not its TODO.md or
                                            docs/robots/MEMORY.md
  Bash                                      a command naming a sibling repo
                                            together with a mutating verb
                                            (git commit/push/add, checkout -b,
                                            worktree add, install.sh, rm -rf)

Reading a sibling is always allowed — reading a bot's code and logs is how
@dom writes an accurate task. Only mutation is the violation.

FAILS OPEN, always. Any unexpected input, any exception, any ambiguity: exit
0 and allow. A guard that wrongly blocks a bot mid-task is a worse outcome
than the violation it prevents, and this runs in front of EVERY Edit, Write
and Bash call in the session. Correctness here means "never a false deny",
not "never a missed violation" — the prose rule and the eval gate still
stand behind it.

Hook contract: exit 0 allows (silently), exit 2 denies and shows stderr to
the model. Anything else is treated as a non-blocking error by Claude Code.
"""

import json
import os
import re
import sys
from pathlib import Path

# Paths @dom is explicitly allowed to write inside another repo. These are the
# delegation surface named in BOSS.md — the task board and the memory file —
# and they are the ONLY two. Kept as repo-root-relative posix strings.
ALLOWED_IN_SIBLING = ("TODO.md", "docs/robots/MEMORY.md")

# Tools whose input names a file this hook can resolve.
_PATH_KEYS = ("file_path", "notebook_path", "path")

# Shell verbs that change a directory rather than read it.
#
# These are only ever consulted once the command has been shown to TARGET a
# sibling — never on the mere presence of a sibling's name. An earlier version
# paired "a mutating verb anywhere" with "a sibling path anywhere", and denied
# `grep -n X ../job/TODO.md | head` because the pipeline contained `2>/dev/null`
# and the word `job`. Reading a bot is how @dom writes an accurate task, so a
# guard that blocks reads is a guard that gets switched off.
_MUTATING_VERB = re.compile(
    r"""(
        \bgit\s+(-C\s+\S+\s+)?(commit|push|merge|rebase|reset|clean|stash|add)\b
      | \bgit\s+(-C\s+\S+\s+)?checkout\s+-b\b
      | \bgit\s+(-C\s+\S+\s+)?(branch|worktree)\b
      | \binstall\.sh\b
      | \brm\s+-
      | \b(mv|tee|truncate|mkdir|touch|chmod|chown)\b
      | \bsed\s+-i\b
      | \bcp\b
    )""",
    re.VERBOSE,
)

# git subcommands that write. `status`, `log`, `diff`, `show` are reads and
# must stay allowed against any repo.
_GIT_WRITE_SUB = re.compile(
    r"^(commit|push|add|merge|rebase|reset|clean|stash|branch|worktree|tag|"
    r"checkout|switch|restore|am|apply|cherry-pick|revert|gc|prune|fetch|pull)$"
)

# A redirection target: `> f`, `>> f`, `2> f`. /dev/null is not a write to
# anything that matters and is extremely common in read-only pipelines.
_REDIRECT = re.compile(r"(?:^|\s)\d?>>?\s*([^\s;|&()<>]+)")

# `cd <path>` — after this, a bare relative write lands inside that path.
_CD = re.compile(r"(?:^|[;&|]\s*)\s*cd\s+([^\s;|&]+)")

# `git -C <path> <subcommand>`
_GIT_C = re.compile(r"\bgit\s+-C\s+([^\s;|&]+)\s+(?:-\S+\s+)*(\S+)")


def _repo_root() -> Path | None:
    """This repo's root. CLAUDE_PROJECT_DIR is set by Claude Code; fall back to
    walking up from cwd for a `.git` dir so the hook is testable standalone."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        p = Path(env)
        if p.is_dir():
            return p.resolve()
    here = Path.cwd().resolve()
    for cand in (here, *here.parents):
        if (cand / ".git").exists():
            return cand
    return None


def _siblings(repo: Path) -> list[Path]:
    """Git repos beside this one, under the shared workspace root.

    Structural, not roster-driven: a consumer install carries no roster and
    must still get the protection. A directory counts as a sibling repo when
    it holds a `.git` entry (dir or worktree file) and is not this repo.
    """
    workspace = repo.parent
    out = []
    try:
        entries = sorted(workspace.iterdir())
    except OSError:
        return out
    for child in entries:
        try:
            if not child.is_dir() or child.resolve() == repo:
                continue
            if (child / ".git").exists():
                out.append(child.resolve())
        except OSError:
            continue
    return out


def _violation_for_path(raw: str, repo: Path, siblings: list[Path]) -> str | None:
    """Reason string when writing `raw` lands in a sibling repo illegally."""
    if not raw:
        return None
    try:
        # Do NOT resolve() — a symlink-following resolve can be slow and can
        # rewrite a path the user meant literally. Normalise lexically, and
        # anchor a relative path at the repo we are running in.
        p = Path(os.path.normpath(os.path.join(str(repo), raw) if not os.path.isabs(raw) else raw))
    except (OSError, ValueError):
        return None
    for sib in siblings:
        try:
            rel = p.relative_to(sib)
        except ValueError:
            continue
        if rel.as_posix() in ALLOWED_IN_SIBLING:
            return None
        return (
            f"BLOCKED by dom-boss-guard: this session is running in {repo.name}, "
            f"and {p} is inside the sibling repo {sib.name}.\n\n"
            f"A repo does not write into another repo's tree. The only paths "
            f"allowed there are {' and '.join(ALLOWED_IN_SIBLING)}.\n\n"
            f"If {sib.name} needs this change, delegate it — the owning bot "
            f"implements:\n"
            f"    dom delegate {sib.name} \"<task>\" --priority P2 --verify \"<cmd>\"\n\n"
            f"See .dom/BOSS.md. On 2026-07-12 ignoring this rule cost a bot "
            f"a day of cleanup (31 stale worktrees)."
        )
    return None


def _token_in_sibling(token: str, repo: Path, siblings: list[Path]) -> Path | None:
    """The sibling a path token points into, if any.

    Returns None for the two paths @dom is allowed to write in a bot — the
    delegation surface from BOSS.md — so the shell rule and the file rule
    agree. `dom delegate` writes a sibling's TODO.md by design.
    """
    token = token.strip().strip("\"'`,")
    if not token or token in ("/dev/null", "/dev/stdout", "/dev/stderr"):
        return None
    try:
        p = Path(os.path.normpath(
            token if os.path.isabs(token) else os.path.join(str(repo), token)
        ))
    except (OSError, ValueError):
        return None
    for sib in siblings:
        if p == sib or sib in p.parents:
            try:
                if p.relative_to(sib).as_posix() in ALLOWED_IN_SIBLING:
                    return None
            except ValueError:
                pass
            return sib
    return None


def _strip_heredoc_body(cmd: str) -> str:
    """Analyse only the command line, never a heredoc's body.

    `python3 - <<'PY' … PY` carries a program, and prose inside it is data,
    not shell. Scanning it produced a denial the first time @dom wrote a TODO
    entry that merely QUOTED a blocked command. Any redirect or verb that
    actually targets something appears on the line bearing the `<<` marker,
    before the body starts, so truncating at that line's end keeps every real
    detection.
    """
    m = re.search(r"<<-?\s*['\"]?[A-Za-z_][A-Za-z0-9_]*['\"]?", cmd)
    if not m:
        return cmd
    nl = cmd.find("\n", m.end())
    return cmd if nl == -1 else cmd[:nl]


def _segments(cmd: str) -> list[str]:
    """Split on shell separators so a verb in one command cannot be paired
    with a path argument belonging to a different one."""
    return [s for s in re.split(r"[;|&]+|\n", cmd) if s.strip()]


def _violation_for_bash(cmd: str, repo: Path, siblings: list[Path]) -> str | None:
    """Reason string when a shell command mutates a sibling repo.

    The command must TARGET the sibling, not merely mention it. Four ways a
    shell command reaches into another directory, checked individually:

      1. `git -C <sibling> <write-subcommand>`
      2. `cd <sibling>` followed by any mutating verb or any redirect
      3. a redirect (`>`, `>>`) whose target resolves inside a sibling
      4. a mutating command (rm/mv/cp/tee/install.sh/…) with an argument
         inside a sibling

    Everything else — reads, greps, `git status`, pipelines that happen to
    contain `2>/dev/null` — is allowed.
    """
    if not cmd:
        return None
    cmd = _strip_heredoc_body(cmd)

    hit: Path | None = None

    # 1. git -C <path> <write-sub>
    for path_tok, sub in _GIT_C.findall(cmd):
        sib = _token_in_sibling(path_tok, repo, siblings)
        if sib and _GIT_WRITE_SUB.match(sub.strip()):
            hit = sib
            break

    # 2. cd <sibling> … then anything that writes
    if hit is None:
        for path_tok in _CD.findall(cmd):
            sib = _token_in_sibling(path_tok, repo, siblings)
            if not sib:
                continue
            tail = cmd.split(path_tok, 1)[-1]
            if _MUTATING_VERB.search(tail) or [
                t for t in _REDIRECT.findall(tail) if t not in ("/dev/null",)
            ]:
                hit = sib
                break

    # 3. a redirect whose target lands in a sibling
    if hit is None:
        for target in _REDIRECT.findall(cmd):
            sib = _token_in_sibling(target, repo, siblings)
            if sib:
                hit = sib
                break

    # 4. a mutating command carrying a sibling path as an argument.
    #    Scoped to the SEGMENT the verb is in, so `rm -rf ./build && cat
    #    ../job/src/x.py` is not read as `rm ../job/...`. Within the segment
    #    every token is considered, because the path can precede the verb's
    #    own name inside one token (`bash ../job/install.sh`).
    if hit is None:
        for segment in _segments(cmd):
            if not _MUTATING_VERB.search(segment):
                continue
            for token in re.split(r"[\s()]+", segment):
                if not token or token.startswith("-"):
                    continue
                sib = _token_in_sibling(token, repo, siblings)
                if sib:
                    hit = sib
                    break
            if hit:
                break

    if hit is None:
        return None

    return (
        f"BLOCKED by dom-boss-guard: this command mutates the sibling repo "
        f"{hit.name} from a session running in {repo.name}.\n\n"
        f"    {cmd.strip()[:300]}\n\n"
        f"A repo does not commit, branch, install into, or delete files in "
        f"another repo. Reading it is fine; changing it is the violation. The "
        f"only paths writable there are {' and '.join(ALLOWED_IN_SIBLING)}.\n\n"
        f"Delegate instead — the owning bot implements:\n"
        f"    dom delegate {hit.name} \"<task>\" --priority P2 --verify \"<cmd>\"\n\n"
        f"See .dom/BOSS.md."
    )


def evaluate(payload: dict, repo: Path, siblings: list[Path]) -> str | None:
    """The whole decision, split out so the eval can call it directly."""
    tool = payload.get("tool_name") or ""
    tin = payload.get("tool_input")
    if not isinstance(tin, dict):
        return None

    if tool == "Bash":
        return _violation_for_bash(str(tin.get("command") or ""), repo, siblings)

    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        for key in _PATH_KEYS:
            raw = tin.get(key)
            if isinstance(raw, str) and raw:
                reason = _violation_for_path(raw, repo, siblings)
                if reason:
                    return reason
        # MultiEdit-style payloads can carry a list of per-file edits.
        edits = tin.get("edits")
        if isinstance(edits, list):
            for e in edits:
                if isinstance(e, dict):
                    for key in _PATH_KEYS:
                        raw = e.get(key)
                        if isinstance(raw, str) and raw:
                            reason = _violation_for_path(raw, repo, siblings)
                            if reason:
                                return reason
    return None


# Time-boxed operator waiver (added 2026-09-26). Dominick can waive the
# boss rule for a specific rollout; before this the hook had no way to honour
# that short of being unwired. The waiver is a FILE, `.dom/guard-waiver`
# (gitignored via .dom/*), so it takes effect mid-session and never ships:
#     until=2026-09-26T23:59
#     reason=superpowers + aidlc v1 rollout, waived by Dominick
# It is ignored (guard enforces) if `until` is missing, unparseable, already
# past, or more than WAIVER_MAX_HOURS out — a forgotten waiver expires rather
# than silently becoming the new normal. Delete the file when done.
WAIVER_MAX_HOURS = 24


def _waiver_active(repo: Path) -> bool:
    from datetime import datetime, timedelta
    f = repo / ".dom" / "guard-waiver"
    if not f.is_file():
        return False
    fields = {}
    for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            fields[k.strip()] = v.strip()
    try:
        until = datetime.fromisoformat(fields.get("until", ""))
    except ValueError:
        return False
    now = datetime.now()
    return now < until <= now + timedelta(hours=WAIVER_MAX_HOURS) and bool(fields.get("reason"))


def main() -> int:
    try:
        raw = sys.stdin.read()
    except OSError:
        return 0
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return 0
    if not isinstance(payload, dict):
        return 0

    repo = _repo_root()
    if repo is None:
        return 0
    if _waiver_active(repo):
        return 0
    siblings = _siblings(repo)
    if not siblings:
        return 0

    reason = evaluate(payload, repo, siblings)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 — fail open, never break a session
        sys.exit(0)
