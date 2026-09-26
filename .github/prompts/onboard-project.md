---
name: onboard-project
description: Install the dom AI cost-cutting toolkit into a fresh project end to end.
model: sonnet
when: Starting a Claude Code session in a project that doesn't have dom installed yet.
---

Set up the `dom` AI cost-cutting toolkit in this project, end to end.

1. **Run the installer:**
   ```bash
   curl -fsSL https://raw.githubusercontent.com/ethos71/dom/main/install.sh | bash
   ```

2. **Verify it worked:**
   ```bash
   source .github/commands/dom-tools.sh && dom status
   ```

3. **GitHub PR review Action** — already installed by the installer
   (`.github/workflows/ai-pr-review.yml`); just add `ANTHROPIC_API_KEY` as a
   repo secret if this repo runs GitHub Actions.

4. **If this project has a `CLAUDE.md`**, add these lines to its "Read
   First" section:
   - `.github/mcp/TOOL_REFERENCE.md` — MCP tool signatures
   - `.dom/BOSS.md` — chain of command (who's the boss, how work flows)
   - `docs/robots/MEMORY.md` — 3-tier session memory, READ FIRST
   > Session bootstrap: call `sb_get_context()` at session start instead of
   > reading status files separately. For atomic code changes use:
   > `dom task <file> 'change' 'test'`

5. **If this project has a `.mcp.json`**, add the dom agent entry from
   `.mcp.json.example` (already copied to the project root by the
   installer).

6. **Pull the recommended local code model** if not already installed:
   ```bash
   ollama pull qwen2.5-coder:7b
   ```

7. **Add `OPENROUTER_API_KEY` to `.env`** if you want Haiku/Sonnet fallback
   for medium/complex tasks that don't succeed locally first.

8. **Wire the `SessionStart` hook** (re-loads `.dom/BOSS.md` + the 🔴
   memory tier + this prompt automatically on `startup`/`clear`, so a
   session never has to remember to paste anything): if `.claude/settings.json`
   doesn't exist yet, rename the installer's `.claude/settings.json.example`
   to `.claude/settings.json`. If one already exists, merge in its `hooks`
   block by hand — never overwrite an existing settings file, it may carry
   this project's own hooks already.

9. **Fill in real memory content.** The installer drops a *template*
   `docs/robots/MEMORY.md` — a verbatim, unfilled template is worse than no
   memory at all, because it looks authoritative and says nothing. Before
   ending this session, replace the placeholder 🔴/🟡/🟢 bullets with this
   project's actual current state, conventions, and architecture, and seed
   `## 🛑 Mistakes & Guardrails` with anything already known (even just
   "NEVER commit `.env`" is a better start than an empty table).

10. **Check the gate:**
    ```bash
    .github/skills/eval-enforcement/scripts/check-policy.sh
    ```
    It should be green except for the memory-staleness/template checks you
    just fixed in step 9.

Reference: https://github.com/ethos71/dom
Routing (attempt-local-first): SIMPLE→Ollama; MEDIUM/COMPLEX→local first,
escalate to Haiku/Sonnet only if the local attempt fails; ARCHITECTURAL→Opus.
