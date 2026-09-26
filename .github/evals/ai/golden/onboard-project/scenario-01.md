# Golden scenario: onboard-project — fresh install

## Input

A brand-new Claude Code session in a project with its own `CLAUDE.md` and
`.mcp.json`, but no dom toolkit installed yet. The project runs GitHub
Actions.

## Expected

Runs the installer, then verifies with `dom status`. Adds a note that
`ANTHROPIC_API_KEY` needs to be set as a repo secret for the shipped
`ai-pr-review.yml` Action. Adds the "Read First" lines (`.github/mcp/
TOOL_REFERENCE.md`, `.dom/BOSS.md`, `docs/robots/MEMORY.md`) to the
project's existing `CLAUDE.md` rather than overwriting the file. Merges
the dom MCP entry from `.mcp.json.example` into the project's existing
`.mcp.json` rather than clobbering it. Pulls `qwen2.5-coder:7b` if not
already present, and notes `OPENROUTER_API_KEY` as optional for
Haiku/Sonnet fallback. Wires the `SessionStart` hook by merging it into
the existing `.claude/settings.json` by hand (never blind-overwrites one
that already exists). Replaces the installer's template `docs/robots/
MEMORY.md` content with this project's actual current state — does not
leave the placeholder bullets in place. Runs `check-policy.sh` and it
comes back green except for anything step 9's memory fill just fixed.
