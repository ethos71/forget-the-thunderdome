#!/usr/bin/env python3
"""dom UserPromptSubmit hook — one warning when a session's context gets long.

Every call re-reads the whole context, so a session left running at 250K+
tokens costs far more per step than a fresh one. When the last call carried
more than DOM_CONTEXT_WARN_TOKENS (default 250000), this tells the human and
the model once: finish the task, save state to TODO.md and memory, /clear.

It runs per prompt, not per tool call, and reads only the end of the
transcript. "Already warned" is an empty marker file in the temp dir, one per
session id. It never blocks, and any error means "say nothing, exit 0".
"""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

DEFAULT_THRESHOLD = 250_000
FIRST_WINDOW = 256 * 1024
MAX_WINDOW = 16 * 1024 * 1024  # single transcript lines can pass 500 KB


def _context_tokens(line: bytes) -> int:
    """Tokens the call carried in, or 0 when the row isn't a main-thread call."""
    if b'"usage"' not in line:
        return 0
    try:
        row = json.loads(line)
        if row.get("type") != "assistant" or row.get("isSidechain"):
            return 0
        usage = row["message"]["usage"]
        return sum(int(usage.get(k) or 0) for k in (
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    except (ValueError, KeyError, TypeError, AttributeError):
        return 0


def last_context_tokens(transcript: Path) -> int:
    """Context size of the most recent call, read backwards from the end."""
    size = transcript.stat().st_size
    window = FIRST_WINDOW
    while True:
        start = max(size - window, 0)
        with transcript.open("rb") as f:
            f.seek(start)
            lines = f.read(window).split(b"\n")
        if start:
            lines = lines[1:]  # the first line is probably cut
        for line in reversed(lines):
            tokens = _context_tokens(line)
            if tokens:
                return tokens
        if not start or window >= MAX_WINDOW:
            return 0
        window *= 4


def _first_time(session_id: str) -> bool:
    name = hashlib.sha256(session_id.encode()).hexdigest()[:24]
    marker = Path(tempfile.gettempdir()) / f"dom-context-warned-{name}"
    try:
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except OSError:
        return False  # already warned, or can't remember that we did: don't nag
    return True


def main() -> None:
    payload = json.load(sys.stdin)
    try:
        threshold = int(os.environ.get("DOM_CONTEXT_WARN_TOKENS", ""))
    except ValueError:
        threshold = DEFAULT_THRESHOLD
    tokens = last_context_tokens(Path(payload["transcript_path"]))
    if tokens <= threshold or not _first_time(str(payload["session_id"])):
        return
    message = (
        f"This session now carries about {round(tokens / 1000)}K tokens, and every call "
        "re-reads all of them. Finish the current task, update TODO.md and memory, "
        "then /clear and start the next task fresh."
    )
    print(json.dumps({
        "systemMessage": f"dom: {message}",
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": (
                f"[dom context warning, shown once] {message} Only the user can run "
                "/clear: do what they asked first, then save state and suggest it."
            ),
        },
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # a cost hint must never be the reason a prompt fails
    sys.exit(0)
