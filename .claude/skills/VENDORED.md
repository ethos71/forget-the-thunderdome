# Vendored Claude Code skills

Everything under `.claude/skills/` is third-party. dom pins it, ships it to
every bot through `install.sh`, and treats it the same way as its other
installed files: it is **always overwritten on update**, so never edit it in
a bot. Change it here, in dom, and bump `DOM_VERSION`.

Claude Code discovers project skills in `.claude/skills/<name>/SKILL.md`
automatically. They are **not** under `.github/skills/`, so dom's
skill-shape rule (README + references/ + scripts/) does not apply. That rule
governs dom's own skills. These keep their upstream shape.
`test_vendored_skills.py` guards the set.

| Source | Pinned | License | What we took |
|---|---|---|---|
| [obra/superpowers](https://github.com/obra/superpowers) | v7.0.2 (main @ 2026-11-03) | MIT | `skills/` — 14 of 15 skills |
| [awslabs/aidlc-workflows](https://github.com/awslabs/aidlc-workflows) | **v1.0.1** | MIT-0 | `aidlc-rules/` → the `aidlc` skill |

License texts: `.licenses/`.

## What was deliberately left out

- **The AI-DLC v2 engine**: the `aidlc` binary, Bun hooks, and Bedrock
  environment. It took a bot down on 2026-09-20. v1 is the rules alone,
  as markdown, and that is the only part we ship. v1's `scripts/`
  (evaluator, code-review, and traceability tooling) was not taken either.
- **`diagnosing-superpowers`**: it reads session transcripts under
  `~/.claude/projects/` and packages them as bug reports for the upstream
  repo. That directory holds every project on the host, including
  confidential ones. We don't ship a skill whose job is carrying those
  transcripts out.
- **The superpowers plugin SessionStart hook**: it is replaced by
  `.github/scripts/dom-session-reload.py`, which injects
  `using-superpowers/SKILL.md` itself. dom keeps one SessionStart hook,
  not two.

## Local patches

1. **superpowers**: `superpowers:<skill>` → `<skill>` everywhere. Project
   skills are invoked by bare name, and the plugin namespace does not exist
   here. In `writing-skills/references/discovery.md` the "Good:" naming
   examples also lose the `superpowers:` prefix, so those examples now show
   bare names (accepted; the prefix does not exist here).
2. **aidlc**: upstream `core-workflow.md` becomes `aidlc/SKILL.md`. The
   changes are: frontmatter added, a dom header added (lifecycle vs
   technique vs ship gate), the first two lines ("OVERRIDES all other
   built-in workflows") dropped, and the four IDE rule-detail paths
   replaced with the skill's own `references/`. Every rule-detail file is
   byte-identical to upstream.

## Who owns what

AI-DLC decides **which stages run** on a piece of work, and where the
human approval gates are. Superpowers skills are **techniques used inside
a stage**. dom's `docs/work-guardrails.md` and `check-policy.sh` still
decide what counts as **done**. When they disagree, `.dom/BOSS.md` and
the repo's `CLAUDE.md` win.

## Updating

```bash
# fetch the new upstream tarball, re-apply the two patches above, then:
python3 .github/evals/skills/test_vendored_skills.py
.github/skills/eval-enforcement/scripts/check-policy.sh
```
