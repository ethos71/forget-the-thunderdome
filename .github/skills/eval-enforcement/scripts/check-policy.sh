#!/usr/bin/env bash
# Run both universal evals plus any project-local evals under
# .github/evals/. Exits 0 only if everything passes or skips cleanly.
set -e

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
cd "$REPO_ROOT"

echo "── skill shape ─────────────────────────────────────────────"
python3 .github/evals/skills/test_skill_shape.py

echo ""
echo "── role shape ──────────────────────────────────────────────"
python3 .github/evals/skills/test_role_shape.py

echo ""
echo "── memory architecture ─────────────────────────────────────"
python3 .github/evals/skills/test_memory_architecture.py

echo ""
echo "── prompt shape ─────────────────────────────────────────────"
python3 .github/evals/skills/test_prompt_shape.py

echo ""
echo "── TODO model-tier tags ─────────────────────────────────────"
python3 .github/evals/skills/test_todo_model_tier.py

echo ""
echo "── prompt golden-shape (every prompt has >=1 golden scenario) ─"
python3 .github/evals/skills/test_prompt_golden_shape.py

echo ""
echo "── vendored skills (superpowers + aidlc v1, no AI-DLC engine) ─"
python3 .github/evals/skills/test_vendored_skills.py

echo ""
echo "── context floor (auto-loaded CLAUDE.md + imports <= 40 KB) ─"
python3 .github/evals/skills/test_context_floor.py

echo ""
echo "── script placement (no stray *.sh at repo root) ───────────"
python3 .github/evals/skills/test_script_placement.py

echo ""
echo "── boss contract (chain of command readable + roster-free) ─"
python3 .github/evals/skills/test_boss_contract.py

echo ""
echo "── escalation capture (off by default; real content when on) ─"
python3 .github/evals/skills/test_capture_privacy.py

echo ""
echo "── toolkit smoke (delegate import + eval freshness) ─────────────"
python3 .github/evals/skills/test_toolkit_smoke.py

echo ""
echo "── classifier calibration (skip-safe: needs local Ollama) ──"
if [[ -f .github/evals/ai/test_classifier_calibration.py ]]; then
  python3 .github/evals/ai/test_classifier_calibration.py
else
  echo "classifier-calibration eval not installed — skipping"
fi

echo ""
echo "── prompt golden-run (opt-in: DOM_PROMPT_GOLDEN=1 + Ollama) ─"
if [[ "${DOM_PROMPT_GOLDEN:-0}" == "1" && -f .github/evals/ai/test_prompt_golden_run.py ]]; then
  python3 .github/evals/ai/test_prompt_golden_run.py
else
  echo "opt-in — set DOM_PROMPT_GOLDEN=1 to run each prompt against its golden set"
fi

echo ""
echo "── metered ask (skip-safe: needs local Ollama + openai) ────"
if [[ -f .github/evals/tools/test_ask_logged.py ]]; then
  python3 .github/evals/tools/test_ask_logged.py
else
  echo "metered-ask eval not installed — skipping"
fi

echo ""
echo "── version drift (dom status knows when a bot is stale) ────"
if [[ -f .github/evals/tools/test_version_drift.py ]]; then
  python3 .github/evals/tools/test_version_drift.py
else
  echo "version-drift eval not installed — skipping"
fi

echo ""
echo "── session reload (open @dom tasks surface on /clear) ──────"
if [[ -f .github/evals/tools/test_session_reload.py ]]; then
  python3 .github/evals/tools/test_session_reload.py
else
  echo "session-reload eval not installed — skipping"
fi

echo ""
echo "── action registry (dom prompt's actions match the code) ───"
if [[ -f .github/evals/tools/test_action_registry.py ]]; then
  python3 .github/evals/tools/test_action_registry.py
else
  echo "action-registry eval not installed — skipping"
fi

echo ""
echo "── fleet report (version drift + task age + compliance) ────"
if [[ -f .github/evals/tools/test_fleet_report.py ]]; then
  python3 .github/evals/tools/test_fleet_report.py
else
  echo "fleet-report eval not installed — skipping"
fi

echo ""
echo "── boss guard (no repo writes into a sibling's tree) ───────"
if [[ -f .github/evals/tools/test_boss_guard.py ]]; then
  python3 .github/evals/tools/test_boss_guard.py
else
  echo "boss-guard eval not installed — skipping"
fi

echo ""
echo "── session ledger (the \$ figure is checked arithmetic) ─────"
if [[ -f .github/evals/tools/test_session_ledger.py ]]; then
  python3 .github/evals/tools/test_session_ledger.py
else
  echo "session-ledger eval not installed — skipping"
fi

echo ""
echo "── delegate model-tag (dom delegate add tags every TODO task) ─"
if [[ -f .github/evals/tools/test_delegate_model_tag.py ]]; then
  python3 .github/evals/tools/test_delegate_model_tag.py
else
  echo "delegate-model-tag eval not installed — skipping"
fi

echo ""
echo "── install guard (no worktree / temp-dir installs) ──────────"
if [[ -f .github/evals/tools/test_install_guard.py ]]; then
  python3 .github/evals/tools/test_install_guard.py
else
  echo "install-guard eval not installed — skipping"
fi

echo ""
echo "── check-rates band (rate vs live endpoint price band) ─────"
if [[ -f .github/evals/tools/test_check_rates_band.py ]]; then
  python3 .github/evals/tools/test_check_rates_band.py
else
  echo "check-rates-band eval not installed — skipping"
fi

echo ""
echo "── long-session warning (once past 250K, never blocks) ─────"
if [[ -f .github/evals/tools/test_context_warning.py ]]; then
  python3 .github/evals/tools/test_context_warning.py
else
  echo "context-warning eval not installed — skipping"
fi

echo ""
echo "── usage audit — Ollama cost gate, last 30d ────────────────"
# Exits 1 if a SIMPLE task was billed to a paid model (dom usage contract).
# No .dom/usage.jsonl (e.g. fresh CI checkout) → renders empty and passes.
if [[ -x .github/skills/dom-usage/scripts/usage.sh ]]; then
  .github/skills/dom-usage/scripts/usage.sh --since 30
else
  echo "dom-usage skill not installed — skipping cost gate"
fi

if [[ -f .github/evals/run_all.py ]]; then
  echo ""
  echo "── project-local evals ─────────────────────────────────────"
  python3 .github/evals/run_all.py
fi
