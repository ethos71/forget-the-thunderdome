"""dom MCP agent delegation tools.

Delegates atomic single-file tasks to local Ollama (free) or OpenRouter (paid).
model="auto" classifies complexity first, then runs an ATTEMPT-LOCAL-FIRST
waterfall — paid tiers are spent on demonstrated need, not on classification:
  SIMPLE        → local qwen              (free)
  MEDIUM        → local FIRST → haiku     (escalate only if the local test fails)
  COMPLEX       → local FIRST → sonnet    (escalate only if the local test fails)
  ARCHITECTURAL → opus                    (paid — rare, skips the local attempt)

Escalations log a paid usage row with `escalated_from`/`reason` so `dom usage`
shows WHY each paid call happened.
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

def _find_project_root() -> Path:
    """Walk up from this file until we find pyproject.toml (or .git as fallback).

    The .git fallback lets non-Python consumers (and dom itself) use
    delegate_task/ask_local + usage logging without a pyproject.toml.
    """
    p = Path(__file__).resolve()
    fallback: Path | None = None
    while p.parent != p:
        p = p.parent
        if (p / "pyproject.toml").exists():
            return p
        if fallback is None and (p / ".git").exists():
            fallback = p
    if fallback is not None:
        return fallback
    raise RuntimeError("Could not find project root (no pyproject.toml or .git found)")

_PROJECT_ROOT = _find_project_root()
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Model routing — Ollama (local/free) vs OpenRouter (paid)
# ---------------------------------------------------------------------------

_OLLAMA_BASE_URL = "http://localhost:11434/v1"
# qwen2.5-coder:7b, not a smaller model. Re-confirmed by the 2026-07-29
# protocol benchmark: 7b scores 6/6 on the edit suite, llama3.2:3b scores 0/6
# because it cannot emit a three-part SEARCH/REPLACE block at all — it returns
# the replacement text with no anchor and no divider. 3b stays the `ask`/adhoc
# tier, where there is no edit protocol to get wrong. Failure is safe (the
# parse is rejected and no partial write happens) but it is a wasted call.
_OLLAMA_DEFAULT = "qwen2.5-coder:7b"
_EDIT_UNSUITABLE_MODELS = ("llama3.2:3b", "llama3.2:1b")

# Aliases that route to local Ollama
_OLLAMA_ALIASES: dict[str, str] = {
    "ollama": _OLLAMA_DEFAULT,
    "qwen": "qwen2.5-coder:7b",
    "qwen-coder": "qwen2.5-coder:7b",
    "codellama": "codellama:7b",
    "deepseek": "deepseek-coder:6.7b",
    "llama-local": "llama3.1:8b",
    "llama3-local": "llama3.1:8b",
}

# Aliases that route to OpenRouter (paid). IDs verified against the live
# OpenRouter catalog 2026-07-10 (dots, not dashes — claude-sonnet-4-6 etc.
# never existed there). Tier aliases point at the cheapest current capable
# model; re-verify with .github/skills/dom-usage/scripts/check-rates.py.
_OPENROUTER_ALIASES: dict[str, str] = {
    "haiku": "anthropic/claude-haiku-4.5",
    "haiku-4": "anthropic/claude-haiku-4.5",
    "sonnet": "anthropic/claude-sonnet-5",      # $2/$10 — cheaper AND newer than 4.6
    "sonnet-4": "anthropic/claude-sonnet-4.6",
    "opus": "anthropic/claude-opus-4.8",
    "opus-4": "anthropic/claude-opus-4.7",
    "llama": "meta-llama/llama-3.3-70b-instruct",
    "llama3": "meta-llama/llama-3.3-70b-instruct",
    "gemini-flash": "google/gemini-2.5-flash-lite",
}


# ---------------------------------------------------------------------------
# Usage accounting — every real model call appends one JSONL record so the
# `/usage` skill can report tokens-per-model and audit Ollama enforcement.
# Ollama (local) is free; OpenRouter rates below are ESTIMATES in USD per 1M
# tokens (input, output) — edit them to match your plan. Keyed by substring
# of the resolved model id.
# ---------------------------------------------------------------------------

# First substring match wins — keep specific keys before generic ones.
# Live-verified 2026-07-10 (opus-4.5+ is $5/$25, NOT the old $15/$75);
# llama-3.3-70b re-verified 2026-08-31 (was $0.10/$0.32, >2x stale vs
# live $0.71/$0.71 per check-rates.py / bin/dom-weekly).
_OPENROUTER_RATES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5": (2.0, 10.0),
    "claude-opus": (5.0, 25.0),
    "claude-sonnet": (3.0, 15.0),
    "claude-haiku": (1.0, 5.0),
    "llama-3.3-70b": (0.71, 0.71),
    "gemini-2.5-flash-lite": (0.10, 0.40),
}


def _usage_log_path() -> Path:
    """Resolve the usage-log path (env override wins, else <root>/.dom/usage.jsonl)."""
    override = os.environ.get("DOM_USAGE_LOG")
    if override:
        return Path(override)
    return _PROJECT_ROOT / ".dom" / "usage.jsonl"


def _estimate_cost(model_id: str, backend: str, prompt_toks: int, completion_toks: int):
    """Estimated USD cost. 0.0 for local Ollama; None when the rate is unknown."""
    if backend == "ollama":
        return 0.0
    for key, (rate_in, rate_out) in _OPENROUTER_RATES.items():
        if key in model_id:
            return round(prompt_toks / 1e6 * rate_in + completion_toks / 1e6 * rate_out, 6)
    return None


def _log_usage(record: dict) -> None:
    """Append one usage record as a JSON line. Best-effort — never raises."""
    try:
        path = _usage_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:
        pass  # silent-ok: best-effort — must not break the caller


def _record_call(
    *,
    requested: str,
    model_id: str,
    backend: str,
    complexity: str | None,
    ollama_up: bool,
    response,
    purpose: str = "delegation",
    latency_s: float | None = None,
    escalated_from: str | None = None,
    reason: str | None = None,
) -> None:
    """Extract token usage from an OpenAI-compatible response and log it.

    purpose: "delegation" (a real code task), "routing" (the local
    classifier call), or "adhoc" (ask_local Q&A). latency_s is wall-clock
    seconds for the API call — the cost-vs-time half of the /usage report.

    escalated_from/reason: set on a PAID row that only happened because the
    attempt-local-first auto-router tried a local model first and it failed —
    `escalated_from` names the local model that was tried, `reason` says WHY
    it escalated (e.g. "local test failed"). This lets `dom usage` show which
    paid calls were forced by demonstrated need vs. classification.
    """
    usage = getattr(response, "usage", None)
    prompt_toks = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_toks = int(getattr(usage, "completion_tokens", 0) or 0)
    total_toks = int(getattr(usage, "total_tokens", prompt_toks + completion_toks) or 0)
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "purpose": purpose,
        "requested": requested,
        "model": model_id,
        "backend": backend,
        "complexity": complexity,
        "ollama_up": ollama_up,
        "prompt_tokens": prompt_toks,
        "completion_tokens": completion_toks,
        "total_tokens": total_toks,
        "latency_s": round(latency_s, 2) if latency_s is not None else None,
        "est_cost_usd": _estimate_cost(model_id, backend, prompt_toks, completion_toks),
    }
    if escalated_from:
        record["escalated_from"] = escalated_from
    if reason:
        record["reason"] = reason
    _log_usage(record)


def _escalation_capture_path() -> Path | None:
    """Where to append escalation training rows, or None when capture is off.

    OFF BY DEFAULT and opt-in via DOM_CAPTURE=1. This writes the task prompt
    and both models' raw output — i.e. slices of the repo's source — to disk.
    That is exactly the class of data DOM-20260713-4 was about: fine on @dom's
    own box, not something to switch on inside every consumer, several of
    which are public. `.dom/*` is gitignored (only BOSS.md + VERSION are
    unignored), so a captured file cannot be committed by accident.
    """
    if os.environ.get("DOM_CAPTURE") != "1":
        return None
    override = os.environ.get("DOM_CAPTURE_LOG")
    if override:
        return Path(override)
    return _PROJECT_ROOT / ".dom" / "escalations.jsonl"


def _record_escalation(
    *,
    change: str,
    files: list,
    test: str,
    local_model: str,
    paid_model: str,
    reason: str,
    local_capture: dict,
    paid_capture: dict,
    paid_result: dict,
) -> None:
    """Append one (task → failed local → accepted paid) row.

    This is the flywheel: every escalation is a labeled example where a local
    model got it wrong and a paid model got it right, in this repo's own
    conventions, already graded by a real test command. It is the training
    data for making the next local attempt succeed.

    Only rows where the paid attempt actually PASSED ITS TEST are written —
    an escalation that also failed teaches nothing except a harder task, and
    training on it would teach the local model to reproduce a wrong answer.
    """
    path = _escalation_capture_path()
    if path is None:
        return
    if paid_result.get("status") != "success" or not paid_result.get("test_passed"):
        return
    row = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "repo": _PROJECT_ROOT.name,
        "task": {"change": change, "files": list(files), "test": test},
        "prompt": local_capture.get("prompt"),
        "local": {
            "model": local_model,
            "raw": local_capture.get("raw"),
            "failure_reason": reason,
        },
        "paid": {
            "model": paid_model,
            "raw": paid_capture.get("raw"),
            "test_passed": True,
        },
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        # Capture is an optional side channel — never fail a real delegation
        # because the training log could not be written.
        pass


@contextmanager
def _abort_logged(
    *,
    requested: str,
    model_id: str,
    backend: str,
    complexity: str | None,
    ollama_up: bool,
    purpose: str,
    t0: float,
):
    """Log an abort row if the process is killed mid-model-call.

    A foreground shell timeout (e.g. a 120s cap) TERMs the process while a
    slow local model is mid-generation; without this the call vanishes from
    the usage log entirely (consumer field report, 2026-07-10). Catches
    SIGTERM/SIGINT/SIGHUP, writes the row with partial latency, then re-raises
    the signal's default behavior. SIGKILL cannot be caught — those still
    vanish. No-ops safely outside the main thread.
    """
    def _handler(signum, frame):
        _log_usage({
            "ts": datetime.now(timezone.utc).isoformat(),
            "purpose": purpose,
            "requested": requested,
            "model": model_id,
            "backend": backend,
            "complexity": complexity,
            "ollama_up": ollama_up,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "latency_s": round(time.monotonic() - t0, 2),
            "est_cost_usd": _estimate_cost(model_id, backend, 0, 0),
            "aborted": True,
            "abort_signal": signal.Signals(signum).name,
        })
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)  # chain to the default (terminate)

    prev: dict = {}
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            prev[sig] = signal.signal(sig, _handler)
        except (ValueError, OSError):  # silent-ok: non-main thread — guard unavailable
            pass
    try:
        yield
    finally:
        for sig, h in prev.items():
            try:
                signal.signal(sig, h)
            except (ValueError, OSError):  # silent-ok: restore is best-effort
                pass


def _ollama_status() -> tuple[bool, list[str]]:
    """Return (is_running, installed_model_names)."""
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as resp:
            data = json.loads(resp.read())
            models = [m["name"] for m in data.get("models", [])]
            return True, models
    except Exception:
        return False, []


# SHAPE RULE (from consumer field data, 2026-07-10): local free-tier models
# reliably land ONE single-line/single-hunk mechanical edit but fail multi-line
# prose/comment restructures even when conceptually trivial — so shape, not
# conceptual difficulty, decides SIMPLE vs MEDIUM.
_ROUTER_SYSTEM = """\
You are a task complexity classifier for a code assistant routing system.
Classify the given coding task as exactly one of: SIMPLE, MEDIUM, COMPLEX, or ARCHITECTURAL.

SIMPLE:        ONE single-line (or single small hunk) mechanical change in one file — rename a symbol, fix a typo, update one constant/string, toggle a flag. If the edit touches multiple lines, multiple regions, or rewrites prose/comments/headers, it is NOT SIMPLE.
MEDIUM:        Still ONE file: add a function, write a test, small feature, refactor one function, fix a logic bug — or ANY multi-line rewrite/restructure of comments/headers/docstrings/prose in that file, even when conceptually trivial.
COMPLEX:       MULTIPLE files, or debugging a subtle multi-step issue, or changing behavior across a single subsystem. A single-file edit is never COMPLEX.
ARCHITECTURAL: Cross-system design, deep planning, migration that spans subsystems, hard debug requiring whole-codebase reasoning.

Examples:
- "Rename port to server_port in auth.py" -> SIMPLE
- "Rewrite the 12-line header comment in deploy.sh" -> MEDIUM
- "Add a retry helper function to client.py" -> MEDIUM
- "Refactor JWT handling across the auth module's 4 files" -> COMPLEX

Respond with ONLY the single word: SIMPLE, MEDIUM, COMPLEX, or ARCHITECTURAL.
"""


def _classify_task(
    change: str, files: list[str], status: tuple[bool, list[str]] | None = None
) -> tuple[str, str]:
    """Classify task complexity using local Ollama. Returns (complexity, model_to_use).

    Falls back to MEDIUM/haiku if Ollama is not running. Pass `status` (a
    prefetched `_ollama_status()` result) to avoid a redundant probe.
    """
    running, installed = status if status is not None else _ollama_status()
    if not running:
        return "MEDIUM", "haiku"

    # Pick fastest available local model for routing (smallest wins)
    router_model = next(
        (m for m in ["llama3.2:3b", "llama3.1:8b", "qwen2.5-coder:7b"] if any(m.split(":")[0] in i for i in installed)),
        None,
    )
    if not router_model:
        return "MEDIUM", "haiku"

    prompt = f"Task: {change}\nFiles: {', '.join(files)}"
    try:
        from openai import OpenAI  # noqa: PLC0415
        client = OpenAI(base_url=_OLLAMA_BASE_URL, api_key="ollama")
        t0 = time.monotonic()
        resp = client.chat.completions.create(
            model=router_model,
            messages=[
                {"role": "system", "content": _ROUTER_SYSTEM},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=5,
        )
        # The classifier is itself free local work — log it so /usage shows
        # the true routing overhead (tokens + seconds).
        _record_call(
            requested="auto", model_id=router_model, backend="ollama",
            complexity=None, ollama_up=True, response=resp,
            purpose="routing", latency_s=time.monotonic() - t0,
        )
        verdict = (resp.choices[0].message.content or "").strip().upper()
        # Order matters: ARCHITECTURAL contains COMPLEX-like patterns, check it first.
        for word in ("ARCHITECTURAL", "COMPLEX", "MEDIUM", "SIMPLE"):
            if word in verdict:
                verdict = word
                break
        else:
            verdict = "MEDIUM"
    except Exception:
        verdict = "MEDIUM"

    model_map = {
        "SIMPLE": "ollama",
        "MEDIUM": "haiku",
        "COMPLEX": "sonnet",
        "ARCHITECTURAL": "opus",
    }
    return verdict, model_map.get(verdict, "haiku")


# File suffixes that mean "code" — routes the local-first attempt to the
# code-tuned model. Everything else (prose/docs/config-as-text) routes to the
# larger general model, which handles natural language more reliably.
_CODE_EXTS: frozenset[str] = frozenset({
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".rb",
    ".c", ".h", ".cpp", ".hpp", ".cc", ".cs", ".php", ".swift", ".kt",
    ".scala", ".sh", ".bash", ".zsh", ".sql", ".pl", ".lua", ".r",
})


def _best_local_model(files: list[str], installed: list[str]) -> str:
    """Pick the best INSTALLED local model for an attempt-local-first run.

    Code files → `qwen2.5-coder:7b`; non-code (docs/prose) → `qwen2.5:14b`.
    Falls back through the other local models, then the generic `ollama`
    alias, so a missing pull never blocks the attempt. Returns an
    `ollama/<name>` id (or the bare `ollama` alias) for delegate_task.
    """
    is_code = any(Path(f).suffix.lower() in _CODE_EXTS for f in files)
    preferred = (
        ["qwen2.5-coder:7b", "qwen2.5:14b"] if is_code
        else ["qwen2.5:14b", "qwen2.5-coder:7b"]
    )
    for name in [*preferred, _OLLAMA_DEFAULT, "llama3.1:8b"]:
        match = next((m for m in installed if m == name or m.startswith(name)), None)
        if match:
            return "ollama/" + match
    return "ollama"


def _escalation_reason(local_result: dict) -> str:
    """Human-readable WHY a local attempt is being escalated to a paid tier."""
    status = local_result.get("status")
    if status == "test_failed":
        return "local test failed"
    if status == "partial_failure":
        return "local edits partially failed to apply"
    if status == "no_changes":
        return "local produced no valid edits (empty)"
    if status == "error":
        return f"local produced no valid edits ({local_result.get('error', 'error')[:80]})"
    return f"local attempt did not succeed ({status})"

# ---------------------------------------------------------------------------
# Local edit protocol — SEARCH/REPLACE fences, not JSON (DOM-20260711-5)
#
# The 2026-07-11 shape benchmark found that 100% of local-model edit failures
# were PROTOCOL breaks, not comprehension failures: models emitted non-JSON
# when the edit content contained quotes or docstrings (one tried to build a
# string by `+`-concatenating triple-quote fragments), or anchored on a
# rewritten whole-file blob. Both are artifacts of asking a small model to
# escape code inside a JSON string.
#
# Fences remove escaping from the problem entirely — content is copied
# verbatim between markers, so quote-heavy edits carry no extra risk. This is
# the same shape editors like Aider settled on for small models.
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are a surgical code editor. You reply ONLY with SEARCH/REPLACE blocks.

EXAMPLE — task: "rename the variable `n` to `count` everywhere"

Given counter.py:
    def tally(items):
        n = 0
        for i in items:
            n += 1
        return n

All three occurrences are close together, so ONE block covers the whole
region — every occurrence changed, none missed:

counter.py
<<<<<<< SEARCH
    n = 0
    for i in items:
        n += 1
    return n
=======
    count = 0
    for i in items:
        count += 1
    return count
>>>>>>> REPLACE

RULES:
1. Copy SEARCH character-for-character from the file, INCLUDING indentation.
2. A block replaces only its FIRST match. When the changes sit within a few
   lines of each other, cover them ALL in ONE block spanning that whole
   region — that is more reliable than several small blocks. Use separate
   blocks only for changes far apart in the file.
3. Write code plainly: no JSON, no escaping, no \\n. Quotes and triple-quotes
   are copied as-is.
4. Change only what the task asks. Output nothing but blocks.
5. Rewriting a comment or docstring IS a change — emit a block for it.
6. "NO CHANGES NEEDED" only if the file already satisfies the task.
"""

# Marker counts vary between models (>>>> vs >>>>>>>), so match 3+ and accept
# an optional ```fence the model wrapped things in despite being told not to.
_SR_BLOCK_RE = re.compile(
    # Filename line. Permissive (models label it "File: x.py", bullet it, or
    # backtick it) — safe because it must be immediately followed by a SEARCH
    # marker, which prose never is.
    r"^[ \t]*(?P<file>[^\n<>|?*]+?)[ \t]*\n"
    r"[ \t]*<{3,}[ \t]*SEARCH[ \t]*\n"
    r"(?P<search>.*?)"
    r"^[ \t]*={3,}[ \t]*\n"
    r"(?P<replace>.*?)"
    r"^[ \t]*>{3,}[ \t]*REPLACE[ \t]*$",
    re.DOTALL | re.MULTILINE,
)


def _apply_edit(content: str, old: str, new: str) -> str | None:
    """Replace the first occurrence of `old` with `new`. None if not found.

    Falls back to an indent-tolerant match, because the other half of the
    benchmark's protocol failures were bad anchors: a small model copies the
    right lines but drops or normalizes the leading whitespace, and an exact
    match then rejects a perfectly good edit. When the anchor matches ignoring
    indentation, the file's own indentation wins and the replacement is
    re-indented by the same delta so the result stays syntactically valid.
    """
    if old in content:
        return content.replace(old, new, 1)

    old_lines = old.split("\n")
    while old_lines and not old_lines[0].strip():
        old_lines.pop(0)
    while old_lines and not old_lines[-1].strip():
        old_lines.pop()
    if not old_lines:
        return None

    lines = content.split("\n")
    stripped_old = [ln.strip() for ln in old_lines]
    for i in range(len(lines) - len(old_lines) + 1):
        window = lines[i:i + len(old_lines)]
        if [ln.strip() for ln in window] != stripped_old:
            continue
        # Indent delta between the file and what the model produced.
        def _indent(s: str) -> str:
            return s[: len(s) - len(s.lstrip())]
        file_indent = _indent(window[0])
        model_indent = _indent(old_lines[0])
        new_lines = new.split("\n")
        if model_indent and all(
            ln.startswith(model_indent) or not ln.strip() for ln in new_lines
        ):
            new_lines = [ln[len(model_indent):] if ln.strip() else ln for ln in new_lines]
        shifted = [(file_indent + ln) if ln.strip() else ln for ln in new_lines]
        return "\n".join(lines[:i] + shifted + lines[i + len(old_lines):])
    return None


def _parse_edits(raw: str) -> tuple[list[dict] | None, str | None]:
    """Parse a model reply into [{file, old, new}, ...].

    Returns (edits, None) on success or (None, error) on failure. An empty
    list means the model explicitly reported nothing to do.

    Tries SEARCH/REPLACE fences first, then falls back to the legacy JSON
    array so a model that still answers in JSON — or a consumer pinning an
    older prompt — keeps working.
    """
    text = (raw or "").strip()
    if not text:
        return None, "Model returned an empty response"

    # Drop markdown fences the model may have wrapped the whole reply in.
    if text.startswith("```"):
        lines = text.split("\n")[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    edits: list[dict] = []
    for m in _SR_BLOCK_RE.finditer(text):
        fname = m.group("file").strip().strip("`'\"")
        # Models sometimes label the line "File: x.py" or bullet it.
        for prefix in ("file:", "File:", "FILE:", "- ", "* "):
            if fname.startswith(prefix):
                fname = fname[len(prefix):].strip()
        if not fname:
            continue
        # Strip the trailing newline the closing marker line contributes.
        old = m.group("search")
        new = m.group("replace")
        if old.endswith("\n"):
            old = old[:-1]
        if new.endswith("\n"):
            new = new[:-1]
        edits.append({"file": fname, "old": old, "new": new})

    if edits:
        return edits, None

    # Checked AFTER block parsing, not before: models often restate the rule
    # text alongside a real edit, and an early check would throw the edit away.
    if "NO CHANGES NEEDED" in text.upper():
        return [], None

    # ── Legacy JSON fallback ────────────────────────────────────────────────
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None, "Model reply contained no SEARCH/REPLACE block and was not JSON"
    if not isinstance(data, list):
        return None, "Model returned non-list JSON"
    out: list[dict] = []
    for e in data:
        if isinstance(e, dict):
            out.append({"file": e.get("file", ""), "old": e.get("old", ""), "new": e.get("new", "")})
    return out, None

_TASK_TEMPLATE = """\
TASK:
{change}

FILES:
{file_contents}

TEST COMMAND (for reference only — do not include in output):
{test}
"""


def _load_env() -> dict[str, str]:
    """Load .env from project root if available."""
    env_path = _PROJECT_ROOT / ".env"
    env: dict[str, str] = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip()
    return env


def delegate_task(
    files: list[str],
    change: str,
    test: str,
    model: str = "auto",
    dry_run: bool = False,
) -> dict:
    """Delegate an atomic code change to a local or remote model.

    model="auto" (default) classifies complexity first, then runs an
    ATTEMPT-LOCAL-FIRST waterfall (the account is being downgraded — local
    must carry everything it can):
      SIMPLE        → local qwen (free)
      MEDIUM        → local FIRST; escalate to haiku only if the local
                      attempt fails its test / yields no valid edits
      COMPLEX       → local FIRST; escalate to sonnet on local failure
      ARCHITECTURAL → opus (paid — rare, skips the local attempt)

    Every escalation logs a paid usage row carrying `escalated_from` (the
    local model tried) and `reason` (why it escalated), so `dom usage` shows
    WHY each paid call happened rather than assuming classification == spend.

    Args:
        files: Relative paths to file(s) to read and potentially modify.
        change: Plain-English description of what to change.
        test: Shell command to run after applying edits to verify success.
        model: 'auto' (default), 'ollama' (force free), 'haiku', 'sonnet',
               'opus', or full ID.
        dry_run: If True, return the plan without applying edits or running tests.

    Returns dict with keys: status, model, backend, complexity, edits_applied, test_output, error.
    """
    try:
        from openai import OpenAI  # noqa: PLC0415
    except ImportError:
        return {"status": "error", "error": "openai package not installed — run: poetry add openai"}

    # ── Auto-routing ─────────────────────────────────────────────────────────
    requested_model = model  # what the caller asked for, before resolution
    ollama_up, ollama_models = _ollama_status()  # probe once, reuse below
    complexity: str | None = None
    if model == "auto":
        complexity, model = _classify_task(change, files, status=(ollama_up, ollama_models))

    # ── Attempt-local-first plan (auto path only) ────────────────────────────
    # MEDIUM and the FIRST COMPLEX attempt run on the best local model and
    # escalate to the classified paid tier ONLY on demonstrated failure.
    # SIMPLE is already local; ARCHITECTURAL (opus) stays paid — it's rare.
    local_first = False
    escalation_model: str | None = None
    if requested_model == "auto" and ollama_up and complexity in ("MEDIUM", "COMPLEX"):
        local_first = True
        escalation_model = model  # haiku (MEDIUM) / sonnet (COMPLEX) as classified
        model = _best_local_model(files, ollama_models)

    # Loud fallback — silent paid routing was enforcement gap #2. The log
    # already records ollama_up:false; surface it to the CALLER too. (When
    # Ollama is up, local_first handles MEDIUM/COMPLEX and this stays quiet.)
    fallback_warning: str | None = None
    if requested_model == "auto" and not ollama_up:
        fallback_warning = (
            "Ollama is DOWN — auto-router fell back to PAID "
            f"'{model}'. Start `ollama serve` to keep the free tier available."
        )

    def _run_attempt(
        attempt_model: str,
        *,
        want_dry_run: bool = False,
        escalated_from: str | None = None,
        reason: str | None = None,
        capture: dict | None = None,
    ) -> dict:
        """Resolve one model, (optionally) call it, apply edits, run the test.

        Returns the same result dict the function has always returned. When
        `escalated_from`/`reason` are set the paid usage row is tagged so
        `dom usage` can attribute the spend to a failed local attempt.
        """
        # ── Determine backend and model ID ──────────────────────────────────
        use_ollama = (
            attempt_model in _OLLAMA_ALIASES
            or attempt_model.startswith("ollama/")
            or attempt_model == "ollama"
        )

        if use_ollama:
            if attempt_model.startswith("ollama/"):
                model_id = attempt_model[len("ollama/"):]
            else:
                model_id = _OLLAMA_ALIASES.get(attempt_model, _OLLAMA_DEFAULT)

            running, installed = ollama_up, ollama_models
            if not running:
                return {
                    "status": "error",
                    "error": "Ollama not running. Start it with: ollama serve",
                    "hint": f"Then pull the model: ollama pull {model_id}",
                }
            # Allow partial match (e.g. "qwen2.5-coder:7b" matches "qwen2.5-coder:7b-q4_K_M")
            if not any(model_id.split(":")[0] in m for m in installed):
                # Auto-fallback to llama3.1:8b (general LLM — works for simple edits,
            # unreliable on Python syntax like triple-quotes). Run `dom pull` for best results.
                if any("llama3.1" in m for m in installed):
                    model_id = "llama3.1:8b"
                    # caller will see model_id changed — warn via dry_run or result
                else:
                    return {
                        "status": "error",
                        "error": f"Model '{model_id}' not installed locally.",
                        "hint": "Run: dom pull  (installs qwen2.5-coder:7b, recommended for code)",
                        "installed": installed,
                    }
            backend = "ollama"
            client = OpenAI(base_url=_OLLAMA_BASE_URL, api_key="ollama")
        else:
            model_id = _OPENROUTER_ALIASES.get(attempt_model, attempt_model)
            env = _load_env()
            api_key = env.get("OPENROUTER_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
            if not api_key:
                return {"status": "error", "error": "OPENROUTER_API_KEY not found in .env"}
            backend = "openrouter"
            client = OpenAI(
                base_url="https://openrouter.ai/api/v1",
                api_key=api_key,
                # Derived from the repo — a hardcoded title reports every
                # consumer's OpenRouter spend under one other project's name.
                default_headers={"X-Title": f"{_PROJECT_ROOT.name} MCP (dom)"},
            )

        # ── Read file contents ──────────────────────────────────────────────
        file_contents_parts: list[str] = []
        for rel_path in files:
            path = _PROJECT_ROOT / rel_path
            if not path.exists():
                return {"status": "error", "error": f"File not found: {rel_path}"}
            content = path.read_text(encoding="utf-8")
            # "FILE: x", not "--- x ---". The dashed form reads as a unified-diff
            # header, and qwen2.5-coder:7b responds to it by declaring the change
            # already applied ("NO CHANGES NEEDED") — reproduced 2026-07-29:
            # identical task, identical prompt, only the header differing, gave
            # 0 edits with dashes and a correct edit with FILE:.
            file_contents_parts.append(f"FILE: {rel_path}\n{content}")

        file_contents = "\n\n".join(file_contents_parts)
        user_message = _TASK_TEMPLATE.format(
            change=change,
            file_contents=file_contents,
            test=test,
        )
        if capture is not None:
            capture["prompt"] = user_message

        if want_dry_run:
            return {
                "status": "dry_run",
                **({"warning": fallback_warning} if fallback_warning else {}),
                **({"local_first": True, "escalation_model": _OPENROUTER_ALIASES.get(escalation_model, escalation_model)} if local_first else {}),
                "complexity": complexity,
                "model": model_id,
                "backend": backend,
                "files": files,
                "change": change,
                "test": test,
                "prompt_chars": len(user_message),
                "cost": (
                    "FREE" if backend == "ollama"
                    else "~$0.01" if "haiku" in model_id
                    else "~$2.00" if "opus" in model_id
                    else "~$0.10"  # sonnet / default OpenRouter paid
                ),
            }

        # ── Call model ──────────────────────────────────────────────────────
        t0 = time.monotonic()
        try:
            with _abort_logged(
                requested=requested_model, model_id=model_id, backend=backend,
                complexity=complexity, ollama_up=ollama_up, purpose="delegation", t0=t0,
            ):
                response = client.chat.completions.create(
                    model=model_id,
                    messages=[
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0,
                    max_tokens=4096,
                )
        except Exception as e:
            return {"status": "error", "error": f"{backend} API error: {e}"}

        # Record token usage the moment the call succeeds — before any edit-parsing
        # can bail out — so `/usage` sees every real token that hit a model.
        _record_call(
            requested=requested_model,
            model_id=model_id,
            backend=backend,
            complexity=complexity,
            ollama_up=ollama_up,
            response=response,
            purpose="delegation",
            latency_s=time.monotonic() - t0,
            escalated_from=escalated_from,
            reason=reason,
        )

        raw = response.choices[0].message.content or ""
        if capture is not None:
            # Stash before parsing: the most valuable training rows are the
            # ones where parsing FAILED, and those return early below.
            capture["raw"] = raw

        # Parse SEARCH/REPLACE fences (JSON accepted as a fallback).
        edits, parse_error = _parse_edits(raw)
        if parse_error is not None:
            # Name the likely cause rather than leaving the caller to guess at
            # a raw dump: the small llama3.2 models fail this way every time.
            if any(m in model_id for m in _EDIT_UNSUITABLE_MODELS):
                parse_error += (
                    f" — {model_id} cannot reliably emit SEARCH/REPLACE blocks"
                    f" (0/6 on the 2026-07-29 edit benchmark); use"
                    f" {_OLLAMA_DEFAULT} for edits and keep this model for `ask`"
                )
            return {
                "status": "error",
                "error": parse_error,
                "raw_response": raw[:500],
            }

        if len(edits) == 0:
            return {
                "status": "no_changes",
                "model": model_id,
                "message": "Model determined no changes were needed.",
            }

        # Apply edits
        applied: list[dict] = []
        errors: list[str] = []

        for edit in edits:
            rel_path = edit.get("file", "")
            old_str = edit.get("old", "")
            new_str = edit.get("new", "")

            if not rel_path or not old_str:
                errors.append(f"Malformed edit (empty 'old'): {json.dumps(edit)[:120]}")
                continue

            path = _PROJECT_ROOT / rel_path
            if not path.exists():
                # Small models routinely answer with the bare basename
                # ("retry.py") for a file sent as "bench/retry.py", which used
                # to fail the whole edit as "File not found". We know exactly
                # which files were sent, so resolve against those — unambiguous
                # basenames only, never a guess.
                cands = [f for f in files if Path(f).name == Path(rel_path).name]
                if len(cands) == 1:
                    rel_path = cands[0]
                    path = _PROJECT_ROOT / rel_path
                else:
                    errors.append(
                        f"File not found for edit: {rel_path}"
                        + (f" (ambiguous basename across {cands})" if cands else "")
                    )
                    continue

            content = path.read_text(encoding="utf-8")
            updated = _apply_edit(content, old_str, new_str)
            if updated is None:
                errors.append(f"old string not found in {rel_path}: {old_str[:80]!r}...")
                continue

            path.write_text(updated, encoding="utf-8")
            applied.append({"file": rel_path, "chars_changed": len(new_str) - len(old_str)})

        if errors:
            return {
                "status": "partial_failure",
                **({"warning": fallback_warning} if fallback_warning else {}),
                "complexity": complexity,
                "model": model_id,
                "backend": backend,
                "edits_applied": applied,
                "errors": errors,
            }

        # ── Run test ────────────────────────────────────────────────────────
        test_result = subprocess.run(
            test,
            shell=True,  # nosec B602 — test cmd is operator/agent-provided by design
            cwd=str(_PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        test_passed = test_result.returncode == 0
        test_output = (test_result.stdout + test_result.stderr).strip()

        return {
            "status": "success" if test_passed else "test_failed",
            **({"warning": fallback_warning} if fallback_warning else {}),
            "complexity": complexity,
            "model": model_id,
            "backend": backend,
            "edits_applied": applied,
            "test_passed": test_passed,
            "test_returncode": test_result.returncode,
            "test_output": test_output[:1000],
        }

    # ── dry_run: report the FIRST attempt's plan (local, when local-first) ────
    if dry_run:
        return _run_attempt(model, want_dry_run=True)

    # ── Single-attempt paths: SIMPLE, ARCHITECTURAL, explicit model ──────────
    if not local_first:
        return _run_attempt(model)

    # ── Attempt-local-first: try local, escalate to paid only on failure ─────
    # Snapshot the files so a failed (or partial) local edit is rolled back
    # before the paid model sees the tree — it must edit the ORIGINAL content.
    snapshot: dict[str, str] = {}
    for rel_path in files:
        p = _PROJECT_ROOT / rel_path
        if p.exists():
            snapshot[rel_path] = p.read_text(encoding="utf-8")

    local_capture: dict = {}
    local_result = _run_attempt(model, capture=local_capture)
    if local_result.get("status") == "success":
        return local_result

    # Local attempt failed — roll back any partial edits, then escalate.
    for rel_path, original in snapshot.items():
        (_PROJECT_ROOT / rel_path).write_text(original, encoding="utf-8")

    reason = _escalation_reason(local_result)
    local_model_id = model[len("ollama/"):] if model.startswith("ollama/") else model
    paid_capture: dict = {}
    escalated = _run_attempt(
        escalation_model, escalated_from=local_model_id, reason=reason,
        capture=paid_capture,
    )
    _record_escalation(
        change=change,
        files=files,
        test=test,
        local_model=local_model_id,
        paid_model=escalated.get("model", escalation_model),
        reason=reason,
        local_capture=local_capture,
        paid_capture=paid_capture,
        paid_result=escalated,
    )
    # Surface the local-first story to the caller alongside the paid result.
    escalated["escalated_from"] = local_model_id
    escalation_note = f"local '{local_model_id}' failed ({reason}) — escalated to paid"
    escalated["escalation_reason"] = reason
    escalated["local_attempt"] = {
        "model": local_model_id,
        "status": local_result.get("status"),
    }
    existing_warning = escalated.get("warning")
    escalated["warning"] = (
        f"{existing_warning} {escalation_note}" if existing_warning else escalation_note
    )
    return escalated


def ask_local(
    question: str,
    model: str = "llama3.2:3b",
    system: str | None = None,
    max_tokens: int = 1024,
) -> dict:
    """Free local Q&A via Ollama, logged to the usage log (purpose='adhoc').

    Use this instead of a paid model for anything a small local model can
    answer: summaries, classifications, drafts, quick reviews. Unlike the
    shell `ask` helper, calls made here show up in the /usage report with
    tokens + latency, so the savings are measurable.
    """
    try:
        from openai import OpenAI  # noqa: PLC0415
    except ImportError:
        return {"status": "error", "error": "openai package not installed — run: pip install openai"}

    running, installed = _ollama_status()
    if not running:
        return {"status": "error", "error": "Ollama not running. Start it with: ollama serve"}

    model_id = _OLLAMA_ALIASES.get(model, model)
    if not any(model_id.split(":")[0] in m for m in installed):
        return {
            "status": "error",
            "error": f"Model '{model_id}' not installed locally.",
            "installed": installed,
        }

    client = OpenAI(base_url=_OLLAMA_BASE_URL, api_key="ollama")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": question})

    t0 = time.monotonic()
    try:
        with _abort_logged(
            requested=model, model_id=model_id, backend="ollama",
            complexity=None, ollama_up=True, purpose="adhoc", t0=t0,
        ):
            response = client.chat.completions.create(
                model=model_id, messages=messages, temperature=0.2, max_tokens=max_tokens,
            )
    except Exception as e:
        return {"status": "error", "error": f"ollama API error: {e}"}
    latency = time.monotonic() - t0

    _record_call(
        requested=model, model_id=model_id, backend="ollama",
        complexity=None, ollama_up=True, response=response,
        purpose="adhoc", latency_s=latency,
    )
    return {
        "status": "success",
        "model": model_id,
        "latency_s": round(latency, 2),
        "answer": response.choices[0].message.content or "",
    }


def get_context() -> dict:
    """Return a compact project context snapshot for session bootstrap.

    Replaces reading MEMORY.md + CLAUDE.md + git status separately.
    Returns git state, active plan summary, leagues, key paths, and memory index.
    """
    result: dict = {}

    # Git state
    try:
        log = subprocess.run(
            ["git", "log", "--oneline", "-5"],
            cwd=str(_PROJECT_ROOT), capture_output=True, text=True, timeout=10,
        )
        status = subprocess.run(
            ["git", "status", "--short"],
            cwd=str(_PROJECT_ROOT), capture_output=True, text=True, timeout=10,
        )
        result["git_log"] = log.stdout.strip()
        result["git_status"] = status.stdout.strip()
        result["git_branch"] = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(_PROJECT_ROOT), capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except Exception as e:
        result["git_error"] = str(e)

    # Active plan (most recent .md in .claude/plans/)
    try:
        plans_dir = Path.home() / ".claude" / "plans"
        if plans_dir.exists():
            plans = sorted(plans_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
            if plans:
                plan_text = plans[0].read_text(encoding="utf-8")
                # First 40 lines capture title + context + phase overview
                result["active_plan"] = "\n".join(plan_text.splitlines()[:40])
                result["active_plan_file"] = plans[0].name
    except Exception:
        pass  # silent-ok: best-effort — must not break the caller

    # Memory index. The per-project agent-memory path is DERIVED from this
    # repo's own location, never hardcoded — a hardcoded one sends every
    # consumer to some other project's memory (and names it in the process).
    try:
        memory_index = _PROJECT_ROOT / "docs" / "robots" / "MEMORY.md"
        if not memory_index.exists():
            slug = str(_PROJECT_ROOT).replace("/", "-")
            memory_index = Path.home() / ".claude" / "projects" / slug / "memory" / "MEMORY.md"
        if memory_index.exists():
            result["memory_index"] = memory_index.read_text(encoding="utf-8")[:1500]
    except Exception:
        pass  # silent-ok: best-effort — must not break the caller

    # Static constants (avoids reading CLAUDE.md every session).
    #
    # dom ships NOTHING project-specific here. A project that wants its own
    # constants in the snapshot drops a .dom/context.json — which is gitignored
    # runtime data, so a project's ports, db paths, and domain objects never
    # travel to another consumer through the toolkit.
    constants: dict = {"repo": _PROJECT_ROOT.name}
    try:
        ctx = _PROJECT_ROOT / ".dom" / "context.json"
        if ctx.exists():
            extra = json.loads(ctx.read_text(encoding="utf-8"))
            if isinstance(extra, dict):
                constants.update(extra)
    except Exception:
        pass  # silent-ok: a malformed override must not break session bootstrap
    result["constants"] = constants

    # Tool reference location
    result["tool_reference"] = ".github/mcp/TOOL_REFERENCE.md"

    return result
