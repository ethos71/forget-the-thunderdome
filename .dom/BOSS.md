# Chain of Command

**Boss:** `@dom` — the AI cost-cutting toolkit.
**Source of truth:** https://github.com/ethos71/dom
**This bot:** `forget-the-thunderdome`
**Tracked branch:** `dom-skills-20260926`

Any agent, human, or CI job that lands in this repo and needs to know
*who decides* reads this file first. It is deliberately short and
deliberately stable — the details live where they belong (below), and
this file only says who is in charge and how work flows.

---

## The rule that matters most

**`@dom` does not implement in this repo.**

`@dom` writes `TODO.md` and memory. The owning bot implements. That
boundary runs in both directions and neither side may cross it
unilaterally:

| `@dom` may | `@dom` may NOT |
|---|---|
| Write tasks into `TODO.md` | Edit, add, or delete this repo's files |
| Write to `docs/robots/MEMORY.md` | Commit, branch, or open PRs here |
| Read logs, code, and usage data | Install or upgrade the toolkit here |
| Produce reports about this repo | Dispatch a subagent to do any of the above |

If a task in `TODO.md` looks like it needs `@dom` to touch this
repo, that task is written wrong. Push it back rather than letting
`@dom` do it.

> This is not a style preference. On 2026-07-12 an `@dom` session
> dumped the toolkit uncommitted into a bot's working tree and created
> branches and worktrees there. The bot had to revert it, clean 31
> stale worktrees, and re-install the toolkit itself. **The toolkit was
> wanted — the delivery was the violation.**

## How work reaches this repo

```
@dom  ──dom delegate──▶  TODO.md  ──▶  this bot implements  ──▶  ship gate  ──▶  merge
```

1. `@dom` appends a task to `TODO.md` with an ID (`DOM-<date>-<n>`), a
   priority, and a verification command.
2. This bot picks it up, implements it, and runs the verification.
3. `.github/skills/eval-enforcement/scripts/check-policy.sh` gates the
   ship. Green or it does not merge.
4. This bot reports back by updating the task's status in `TODO.md`.

## Command surface

Every bot command is `@<bot> --<command>` — never a bare
`/<command>` (that collides with Claude Code and Copilot built-ins).

| Command | Does |
|---|---|
| `@forget-the-thunderdome --update` | Pull the latest toolkit from `@dom` |
| `@forget-the-thunderdome --status` | Readiness check |
| `@forget-the-thunderdome --usage` | Tokens / cost / latency + local-model audit |
| `@forget-the-thunderdome --task <file> 'change' 'test'` | Delegate one atomic code task |

## Where to read next

| Question | File |
|---|---|
| What am I supposed to be doing? | `TODO.md` |
| What happened in past sessions? | `docs/robots/MEMORY.md` |
| What is `@dom` and how does it route? | `.github/agents/dom.md` |
| Can I ship this? | `docs/eval-policy.md` |
| What does this repo's own agent own? | `.github/agents/` |

## Self-check

```bash
cat .dom/VERSION                                              # toolkit version installed here
python3 .github/evals/skills/test_boss_contract.py            # this file still holds its shape
```

If `.dom/VERSION` is behind the version published by `@dom`, run
`@forget-the-thunderdome --update`. `@dom` never runs it for you.

---

## A note on what is *not* in this file

No roster. No sibling bot names. No local filesystem paths. No
infrastructure detail.

This file is tracked in git, and some repos that carry it are
**public**. Chain of command is safe to publish; the roster
(`.github/dom-bots.json`) is not, and must never be summarized,
quoted, or reconstructed here. `test_boss_contract.py` enforces that.

<!-- Managed by dom install.sh. Regenerated on every `--update`.
     Local edits are overwritten — change the generator in dom, not this file. -->
