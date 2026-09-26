# Golden scenario: memory-consolidate — mid-sprint tier roll

## Input

Mid-sprint. `## 🔴 Short-Term Memory` has grown to eight bullets. Three
describe work that shipped and settled with a durable lesson worth
keeping; two describe work that shipped but taught nothing worth keeping;
three are still genuinely active. `## 🟡 Mid-Term Memory` has one entry
that a later 🔴 item has now superseded. No new mistake happened this
sprint.

## Expected

Touches only `docs/robots/MEMORY.md` — no edits to `TODO.md`, skills, or
scripts. The three settled-with-a-lesson items move up to 🟡 or 🟢 as
takeaways, not diary entries; the two settled-with-nothing items are
dropped; the three still-active items stay in 🔴, tightened if sprawling.
The superseded 🟡 entry is pruned. No new row is added to the Mistakes &
Guardrails table, since nothing new qualifies. `**Last Updated:**` is
bumped to today. `test_memory_architecture.py` is run and passes. The
report names only what moved tiers and what was dropped.
