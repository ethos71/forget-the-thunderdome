#!/usr/bin/env bash
# dom-tools.sh — dom AI team shell helpers (implementation library)
#
# The public surface is the `dom` umbrella command (`dom task`, `dom status`,
# `dom pull`, `dom ask`, `dom route`) invoked as `@dom --<command>`. This file
# is the implementation the `dom` script sources; you do not call these
# functions directly. (The legacy `sbz*` names live in the deprecated
# sbz-tools.sh shim and forward here for one release.)
#
# Sourced by .github/commands/dom; also safe to source directly for the
# interactive `ask` / `route` helpers.

DOM_TOOLS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# ask — local Ollama Q&A (free, private).  Public: `dom ask 'question'`
ask() {
  "$DOM_TOOLS_DIR/ask" "$@"
}

# route — which AI tier should handle this task?  Public: `dom route`
route() {
  "$DOM_TOOLS_DIR/route-task.sh" "$@"
}

# gemini — ask Gemini about the codebase (API-powered, 1M context).
# OPTIONAL: dom does not ship the gemini wrapper; repos that have one
# (some do) get the real command, everyone else gets a hint.
gemini() {
  if [[ -x "$DOM_TOOLS_DIR/gemini" ]]; then
    poetry --directory /tmp/claude-1000/-home-dominick-workspace-dom/6d808e94-4da8-46a9-95af-99234af62152/scratchpad/wt/forget-the-thunderdome run "$DOM_TOOLS_DIR/gemini" "$@"
  else
    echo "gemini: not installed in this repo (optional — dom doesn't ship it)."
    echo "  Free large-codebase reads: paste files into https://aistudio.google.com"
  fi
}

# _dom_task — delegate an atomic task with auto-routing.  Public: `dom task`
# model="auto" (default): classifies complexity through the four-tier waterfall
#   SIMPLE→ollama, MEDIUM→haiku, COMPLEX→sonnet, ARCHITECTURAL→opus
# Usage: dom task <file> <change_description> [test_command] [model]
# Models: auto (default), ollama (force free), haiku (~$0.01), sonnet (~$0.10), opus (~$2.00)
# Example: dom task src/api/auth.py "Fix error message" "poetry run pytest test/"
_dom_task() {
  local file="${1:-}"
  local change="${2:-}"
  local test="${3:-echo 'no test'}"
  local model="${4:-auto}"
  local task_py

  if [[ -z "$file" || -z "$change" ]]; then
    echo "Usage: dom task <file> <change_description> [test_command] [model=auto]"
    echo "       dom task src/api/auth.py 'Fix error message' 'poetry run pytest'"
    echo ""
    echo "Models: auto (routes by complexity), ollama (free/local), haiku (~\$0.01), sonnet (~\$0.10), opus (~\$2.00)"
    return 1
  fi

  # Local models can run 1-3+ min/call; a short foreground shell timeout will
  # kill the delegation mid-generation (the abort IS logged to .dom/usage.jsonl).
  echo "⏳ dom task: local-model calls can take minutes — avoid short shell timeouts."

  task_py=$(cat <<PYEOF
import sys
sys.path.insert(0, '/tmp/claude-1000/-home-dominick-workspace-dom/6d808e94-4da8-46a9-95af-99234af62152/scratchpad/wt/forget-the-thunderdome/.github/mcp')
sys.path.insert(0, '/tmp/claude-1000/-home-dominick-workspace-dom/6d808e94-4da8-46a9-95af-99234af62152/scratchpad/wt/forget-the-thunderdome')
from tools.agent_tools import delegate_task
result = delegate_task(
    files=["$file"],
    change="""$change""",
    test="""$test""",
    model="$model",
)
import json
print(json.dumps(result, indent=2))
PYEOF
)

  # Use the project's poetry env only when it's actually USABLE — a
  # pyproject.toml of bare tool-configs (no [project]/[tool.poetry] name)
  # makes poetry error out (seen in the wild). Plain python3 otherwise
  # (agent_tools needs only stdlib + openai).
  if command -v poetry &>/dev/null \
     && poetry --directory /tmp/claude-1000/-home-dominick-workspace-dom/6d808e94-4da8-46a9-95af-99234af62152/scratchpad/wt/forget-the-thunderdome env info -p &>/dev/null; then
    poetry --directory /tmp/claude-1000/-home-dominick-workspace-dom/6d808e94-4da8-46a9-95af-99234af62152/scratchpad/wt/forget-the-thunderdome run python -c "$task_py"
  else
    python3 -c "$task_py"
  fi
}

# _dom_pull — pull the recommended code model for Ollama.  Public: `dom pull`
_dom_pull() {
  echo "Pulling qwen2.5-coder:7b (recommended for code tasks)..."
  ollama pull qwen2.5-coder:7b
  echo ""
  echo "Also useful:"
  echo "  ollama pull llama3.1:8b     (general Q&A, already used by 'dom ask')"
  echo "  ollama pull codellama:7b    (alternative code model)"
  echo "  ollama pull deepseek-coder:6.7b  (strong on Python/SQL)"
}

# ── Toolkit version drift (@dom vs what's installed here) ────────────────────
# `.dom/VERSION` records the toolkit version install.sh last wrote into this
# repo. Comparing it against @dom's published DOM_VERSION is the only way a
# bot can tell "I'm current" from "I've been stale for three weeks" — before
# this, drift was invisible until something broke.

# Repo root from the tools dir (.github/commands/ → repo root).
_dom_repo_root() { (cd "$DOM_TOOLS_DIR/../.." && pwd); }

# Version installed HERE. Empty = pre-2026.07.28 toolkit (no .dom/VERSION).
_dom_installed_version() {
  local f; f="$(_dom_repo_root)/.dom/VERSION"
  [[ -f "$f" ]] || return 1
  local v; v="$(grep -m1 '^dom_version=' "$f" 2>/dev/null | cut -d= -f2-)"
  [[ -n "$v" ]] && printf '%s' "$v"
}

# Version @dom publishes. Prefers a local clone (fast, offline); falls back to
# the raw install.sh on a short timeout so `dom status` never hangs on a plane.
_dom_published_version() {
  local src="${DOM_SOURCE:-$HOME/workspace/dom}" v=""
  if [[ -f "$src/install.sh" ]]; then
    v="$(grep -m1 '^DOM_VERSION=' "$src/install.sh" 2>/dev/null | cut -d'"' -f2)"
  fi
  if [[ -z "$v" && "${DOM_VERSION_CHECK:-1}" != "0" ]] && command -v curl &>/dev/null; then
    v="$(curl -fsS --max-time 3 \
           https://raw.githubusercontent.com/ethos71/dom/main/install.sh 2>/dev/null \
         | grep -m1 '^DOM_VERSION=' | cut -d'"' -f2)"
  fi
  [[ -n "$v" ]] && printf '%s' "$v"
}

# Compare two YYYY.MM.DD[.N] versions field-by-field, NUMERICALLY. A string
# compare gets 2026.07.28.10 vs 2026.07.28.2 backwards. Echoes -1 / 0 / 1.
_dom_vercmp() {
  local a="$1" b="$2" i ai bi
  local -a A B
  IFS='.' read -r -a A <<< "$a"
  IFS='.' read -r -a B <<< "$b"
  for i in 0 1 2 3; do
    ai=$(( 10#${A[i]:-0} )); bi=$(( 10#${B[i]:-0} ))
    (( ai < bi )) && { echo -1; return; }
    (( ai > bi )) && { echo 1; return; }
  done
  echo 0
}

# Whole days between two YYYY.MM.DD versions ("" if either won't parse).
_dom_verdays() {
  local d1 d2
  d1="$(date -d "$(echo "$1" | cut -d. -f1-3 | tr '.' '-')" +%s 2>/dev/null)" || return
  d2="$(date -d "$(echo "$2" | cut -d. -f1-3 | tr '.' '-')" +%s 2>/dev/null)" || return
  [[ -n "$d1" && -n "$d2" ]] || return
  echo $(( (d2 - d1) / 86400 ))
}

# _dom_version_drift — one status line. Public via `dom status` / `dom update --check`.
_dom_version_drift() {
  local here published cmp days
  here="$(_dom_installed_version || true)"
  published="$(_dom_published_version || true)"

  if [[ -z "$here" ]]; then
    echo "  ⚠️  toolkit      → no .dom/VERSION (pre-2026.07.28 install)"
    echo "     Fix: dom update            (writes .dom/BOSS.md + .dom/VERSION)"
    return 0
  fi
  if [[ -z "$published" ]]; then
    echo "  💡 toolkit      → v$here installed; @dom unreachable (offline / no local clone)"
    return 0
  fi

  cmp="$(_dom_vercmp "$here" "$published")"
  case "$cmp" in
    0)  echo "  ✅ toolkit      → v$here (current with @dom)" ;;
    -1) days="$(_dom_verdays "$here" "$published")"
        echo "  ⚠️  toolkit      → v$here, @dom is at v$published${days:+ ($days days behind)}"
        echo "     Fix: dom update            (then commit the refreshed files)" ;;
    1)  echo "  💡 toolkit      → v$here is AHEAD of @dom's v$published"
        echo "     (you're in the dom repo mid-release, or DOM_SOURCE points at a stale clone)" ;;
  esac
}

# _dom_status — show AI team readiness.  Public: `dom status`
_dom_status() {
  echo ""
  echo "dom AI team Status"
  echo "─────────────────────────"

  # Toolkit drift first — a stale toolkit explains a lot of the rest.
  _dom_version_drift

  # Ollama
  if command -v ollama &>/dev/null; then
    local model
    model=$(ollama list 2>/dev/null | grep -v "^NAME" | awk '{print $1}' | head -1)
    echo "  ✅ Ollama       → llama3.1:8b ready  (dom ask 'question')"
  else
    echo "  ❌ Ollama       → not installed"
    echo "     Fix: curl -fsSL https://ollama.com/install.sh | sh && ollama pull llama3.1:8b"
  fi

  # route-task.sh
  if [[ -x "$DOM_TOOLS_DIR/route-task.sh" ]]; then
    echo "  ✅ route-task   → ready              (dom route [task-type])"
  else
    echo "  ❌ route-task   → missing"
  fi

  # gemini-bundle — optional, not shipped by dom; only flag repos that have it
  if [[ -x "$DOM_TOOLS_DIR/gemini-bundle" ]]; then
    echo "  ✅ gemini       → ready              (gemini --db | --auth | --api | --react)"
  else
    echo "  💡 gemini       → optional, not installed (large reads: aistudio.google.com)"
  fi

  # Perplexity (can only check if it's bookmarked / accessible)
  echo "  🌐 Perplexity   → perplexity.ai       (free web search, no tokens)"

  # local delegate tier — Ollama (free) or OpenRouter fallback
  if curl -sf http://localhost:11434/api/tags >/dev/null 2>&1; then
    local models
    models=$(ollama list 2>/dev/null | grep -c "qwen2.5-coder" || true)
    if [[ "$models" -gt 0 ]]; then
      echo "  ✅ dom task     → qwen2.5-coder (Ollama, FREE)  (dom task <file> <change>)"
    else
      echo "  ⚠️  dom task     → Ollama running but qwen2.5-coder not installed"
      echo "     Fix: dom pull"
    fi
  else
    local api_key
    api_key=$(grep OPENROUTER_API_KEY /tmp/claude-1000/-home-dominick-workspace-dom/6d808e94-4da8-46a9-95af-99234af62152/scratchpad/wt/forget-the-thunderdome/.env 2>/dev/null | cut -d= -f2-)
    if [[ -n "$api_key" ]]; then
      echo "  ⚠️  dom task     → Ollama offline, fallback: Haiku via OpenRouter"
      echo "     Tip: ollama serve  (to enable free local)"
    else
      echo "  ❌ dom task     → Ollama offline + no OPENROUTER_API_KEY"
    fi
  fi

  # Copilot
  if command -v gh &>/dev/null; then
    echo "  ✅ GitHub CLI   → ready              (Copilot: gh copilot suggest)"
  fi
  echo "  💡 Copilot Chat → VS Code sidebar    (Ctrl+Shift+I)"
  echo "  💡 Claude.ai    → claude.ai/projects  (design mockups, separate quota)"
  echo ""
  echo "  Quick routing:  dom route          (interactive)"
  echo "  Quick Q&A:      dom ask 'question' (Ollama, free)"
  echo "  Atomic task:    dom task <file> 'change' (Haiku, cheap)"
  echo "  Codebase read:  gemini > /tmp/bundle.txt  (paste into aistudio.google.com)"
  echo ""
}

export -f ask route gemini _dom_task _dom_pull _dom_status 2>/dev/null || true
export -f _dom_repo_root _dom_installed_version _dom_published_version \
          _dom_vercmp _dom_verdays _dom_version_drift 2>/dev/null || true
