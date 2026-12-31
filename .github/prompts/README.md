# `.github/prompts/` — the standard prompt library

Shipped vs local, same split as everything else `dom` installs:

| Dir | Owner | Overwritten on `dom update`? |
|---|---|---|
| `.github/prompts/` | dom-authored | **Yes** — always-overwrite, same path fleet-wide |
| `.dom/prompts/` | bot-local | **No** — `[[ ! -f ]]`-guarded, edit freely |

A prompt in either directory is a paste-ready instruction block for a
Claude Code session — not documentation *about* a workflow, the workflow
itself, written so a session can run it end to end with no extra context.
`.dom/prompts/` is where a bot puts ones specific to itself (its own
release checklist, its own onboarding quirks); `.github/prompts/` is the
set every bot in the fleet gets for free.

`dom prompt` lists what's available; `dom prompt <name>` prints one body
to stdout. `.dom/prompts/` is checked first, so a bot-local prompt of the
same name overrides the shipped one.

## Frontmatter contract

Every prompt file (except this README) needs:

```markdown
---
name: end-of-day-cleanup
description: One line — what this prompt does and when to reach for it.
model: sonnet
when: End of a work session, before context is cleared or compacted.
---

The prompt body. Written as an instruction TO the session, second person,
concrete file paths, no placeholders left for the reader to fill in.
```

- `name:` — must equal the filename stem (`test_prompt_shape.py` enforces
  this, same rule as `.github/roles/`).
- `description:` — non-empty, one line.
- `model:` — a tier alias (`ollama` / `haiku` / `sonnet` / `opus`), never a
  dated model id or marketing name. This is the model the prompt is
  *designed* to run under — cheap prompts stay cheap on purpose (see
  `intake-triage.md`), and a prompt that needs real judgment says so.
- `when:` — the trigger. What's happening in the session when this prompt
  is the right thing to run.

## `kind:` — prompts and actions share one discovery contract

Per `TODO.md`'s `ACTIONS-PROMPTS-UNIFY` (2026-08-31, plan + this first
slice only — the rest is still unbuilt): a prompt and an "action" (a
`dom` subcommand or an MCP tool) are both "a named, tiered, triggered
capability a session looks up by name" — they differ in how they run
(read-and-interpret vs. directly-invoked), not in whether they deserve
the same discovery contract. Every capability now carries a `kind:`:

- `kind: prompt` (**default** — existing files need no edit) — natural
  language an LLM session reads and follows. Has a `model:` and a body.
- `kind: action` — typed, directly invoked, no LLM needed to execute.
  Has an `invoke:` instead of a body (the exact `dom <subcommand>` or MCP
  tool name) and no `model:` (nothing to route to a tier — it's already
  deterministic).

**Actions are not (yet) hand-authored `.md` files here** — that would
recreate the exact registry-vs-code drift `gen_manifest.py` exists to
prevent for evals. Today the two action registries are:

- `.github/commands/dom`'s header comment — one line per subcommand,
  machine-parseable as `^#\s+dom\s+(\S.*?)\s+::\s+(.+)$` (verified
  2026-08-31: parses clean, 15/15 entries). `dom help` already derives
  its output from this block, so it's the single source of truth, not a
  second copy to keep in sync.
- `.github/mcp/tools/agent_tools.py`'s 3 tools (`delegate_task`,
  `ask_local`, `get_context`) — each docstring's first line is its
  `kind: action` description; the function signature is its `invoke:`.

`dom prompt` reads both registries through
`.github/commands/dom-actions.py` (stdlib-only, parses, never imports):
no argument lists prompts and actions together; `dom prompt <name>`
prints a prompt's body, or an action's `kind:`/`description:`/`invoke:`.
`.github/evals/tools/test_action_registry.py` fails if the header and
the dispatcher drift apart in either direction.

**Golden sets, by kind.** A prompt's golden set lives in its own
`## Golden scenarios` section, judged by an LLM
(`test_prompt_golden_shape.py` / `test_prompt_golden_run.py`). An
action is deterministic, so its golden set is a behavior test in
`.github/evals/tools/` that runs the real command against fixtures, for
example `test_delegate_model_tag.py` (`dom delegate`),
`test_fleet_report.py` (`dom fleet`), `test_version_drift.py`
(`dom status` / `dom update --check`) and `test_action_registry.py`
(the registry). They share a name, not a mechanism: an LLM judge
adds nothing to a command whose output can be compared exactly.
New actions get a tools/ behavior test, not a golden block.

## Seed prompts

| Prompt | Model | Runs |
|---|---|---|
| [`end-of-day-cleanup.md`](end-of-day-cleanup.md) | sonnet | Tidy skills/scripts/prompts/instructions, roll memory tiers, commit any uncommitted `@dom` TODO delegations, gate, commit. |
| [`memory-consolidate.md`](memory-consolidate.md) | sonnet | Roll `docs/robots/MEMORY.md` 🔴→🟡→🟢 alone, mid-sprint. |
| [`onboard-project.md`](onboard-project.md) | sonnet | Install the toolkit into a fresh project end to end. |
| [`intake-triage.md`](intake-triage.md) | haiku (or ollama) | Read `dom intake`, order the open `DOM-` tasks, propose today's first one. |
| [`pre-clear-checkpoint.md`](pre-clear-checkpoint.md) | haiku | Fast pre-`/clear` checkpoint — commit real work, keep 🔴 memory accurate, confirm the reload hook is armed. |
| [`tackle-todo-item.md`](tackle-todo-item.md) | sonnet | Pick one open `TODO.md` item, verify it's actually unblocked, implement it fully, gate, commit, close the loop. |
| [`dom-update.md`](dom-update.md) | sonnet | Run `dom update` safely — the known failure classes and what to check before calling it done. |
| [`create-local-prompt.md`](create-local-prompt.md) | ollama | Rules for adding your own `.dom/prompts/` entry — shape, tier discipline, override-by-name. |

## Why this exists

Bots run on cheap tiers by design (SIMPLE→Ollama, MEDIUM→Haiku,
COMPLEX→Sonnet — see `docs/routing-guide.md`), and a cheap model does not
reliably reconstruct "what do I do at the end of a session" from a wiki
page. A prompt file is the difference between an instruction a session
*follows* and a convention it has to *remember* — and memory is exactly
what erodes across a `/clear` or a fresh Ollama context. Pair this with
`.github/scripts/dom-session-reload.py` (a `SessionStart` hook — see
`.github/skills/bootstrap/templates/claude-settings.json.template`),
which re-surfaces `.dom/BOSS.md` + the 🔴 memory tier + `onboard-project.md`
automatically on `startup` and `clear`, so a bot doesn't have to remember
to paste anything at all.
