---
name: dom-usage
description: Report AI token usage, cost, and latency per model and audit that Ollama routing is being enforced. Use when you want to know what tokens/cost went to which model (Ollama vs Haiku/Sonnet/Opus via OpenRouter), what Ollama saved vs paid tiers, the cost-vs-time tradeoff, or to verify the four-tier waterfall is keeping cheap/free work on local Ollama. Invoked as `dom usage` (named dom-usage to avoid colliding with Claude Code's built-in /usage). Reads the log that delegate_task/ask_local write.
---

# dom-usage

Answers four questions for any project that delegates work through dom's
`dom task` / `delegate_task` / `ask_local` router:

1. **What tokens are going to what models?** — per-model table (calls,
   tokens, estimated cost, wall-clock time) with a grand total.
2. **Is Ollama being enforced correctly?** — the free-vs-paid split plus a
   list of any task that was billed to a paid model when the routing
   contract said it should have run free on local Ollama.
3. **What did Ollama save us?** — the free tokens re-priced at Haiku /
   Sonnet / Opus rates vs actual paid spend.
4. **What did the savings cost in time?** — measured Ollama latency vs paid
   latency, expressed as dollars saved per extra minute waited.

## Where the data comes from
`delegate_task` and `ask_local` (in the installed agent_tools.py, wherever
install.sh put it — the layout differs per repo, which is why no directory
path is named or backticked here: a path that resolves in one consumer is
a dead reference in the next, and this line has broken a consumer's
doc-references gate twice) append one JSON line per **real
model call** to `.dom/usage.jsonl`: model, backend
(`ollama` = free / `openrouter` = paid), purpose
(`delegation`/`routing`/`adhoc`), the classifier's complexity verdict,
whether Ollama was up, token counts, latency, and estimated USD cost.
The shell `ask` helper is local/free but not yet logged — prefer
`ask_local` when you want metered Q&A.

If there's no log yet, nothing has been delegated — run a task first:
```bash
dom task path/to/file 'some change' 'echo test'
```

## Run it
```bash
dom usage                  # via the umbrella command (preferred); `dom --usage` also works
dom usage --since 7        # last 7 days only
dom usage --json           # machine-readable aggregates (for CI/dashboards)
dom usage --md             # markdown-wrapped, for saving as a report file
dom usage --log PATH       # point at a specific usage.jsonl
dom usage --bot acme       # ANOTHER bot's report (@dom only; resolves via its roster)
# equivalent direct path: .github/skills/dom-usage/scripts/usage.sh
```

`--bot <name>` lets @dom pull any registered bot's report without leaving its
own repo — e.g. `@dom --usage acme` → `dom usage --bot acme`. It
reads that bot's `.dom/usage.jsonl` under the workspace root (`$DOM_WORKSPACE`
or the dom repo's parent dir); reading a log never modifies the bot's repo.

Log location is autodetected: `--log` > `$DOM_USAGE_LOG` > the nearest
`.dom/usage.jsonl` walking up from the working directory.

## Reading the enforcement verdict
- **PASS** — no free-tier (SIMPLE) task hit a paid model. Routing is holding.
- **PASS (with warnings)** — no misrouted work, but some calls were forced to
  a paid model because **Ollama was down** (`ollama_up:false`). Start
  `ollama serve` so the free tier is available; nothing was misrouted by the
  code.
- **FAIL** — a SIMPLE task was billed to OpenRouter. That's money spent on
  work Ollama should do for free. The exit code is `1`, so you can gate CI on
  it. Investigate the offending call (a forced `model=` override, or a
  classifier that mislabeled the task).

## Two pipes, and the small one is not the bill

`dom usage` prints **both** meters, because for most of dom's life it printed
only the first one and that number was ~3% of real consumption:

| Pipe | Source | What it covers |
|---|---|---|
| Delegations | `.dom/usage.jsonl` | Calls routed through `dom task` / `delegate_task` / `ask_local` — the tier dom exists to keep cheap |
| Sessions | `~/.claude/projects/*/*.jsonl` via `bin/session-usage.py` | Interactive Claude Code sessions — where nearly all real spend lives |

The session ledger reads only **this repo's own** transcripts by default
(`--scope self`). The directory names under `~/.claude/projects` are a list of
every project on the host, so an unscoped copy would leak the same way the
roster did before `DOM-20260713-4`. Only `@dom` itself passes `--scope all`.

Session figures are **list rates, not an invoice**. On a subscription this is
the quota being spent. Every call is bucketed by (project, model, month), so a
project's dollar figure uses the model mix that project actually had — this is
what `dom fleet`'s `$/wk` column reads. Parsed rows are cached in
`.dom/sessions-cache.json` behind a byte cursor, so a repeat run is under a
second instead of ~12; `--no-cache` forces a full rescan, and
`test_session_ledger.py` pins the two against each other.

## What this skill does NOT do
- The session figures are **consumption at list rates**, not a bill. Claude
  Code's built-in `/usage` is the authority on your actual plan usage.
- OpenRouter costs are **estimates** from a rate table in `agent_tools.py`
  (`_OPENROUTER_RATES`, USD per 1M tokens). Edit it to match your plan; token
  counts are exact. `scripts/check-rates.py` flags an entry only when it is
  >2x outside the live price band across the model's OpenRouter endpoints —
  dom pins no provider, so any endpoint's price is a legitimate bill (a
  headline-only check flapped on llama-3.3-70b between $0.10 and $0.71).

See `references/usage-log-format.md` for the record schema, the enforcement
rules, and how to extend the audit.
