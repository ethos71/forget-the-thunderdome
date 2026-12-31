#!/usr/bin/env python3
"""Prompt golden-set RUNNER — the opt-in half of PROMPT-GOLDEN-SETS.

`test_prompt_golden_shape.py` (universal, always-run, zero LLM calls) proves
every shipped prompt HAS a golden scenario. This eval proves the prompt still
PRODUCES it: it hands a model the prompt file plus the scenario's `## Input`,
asks what it would actually do, and scores that plan against the scenario's
`## Expected`. That is the drift nothing else catches — a prompt can hold
perfect frontmatter shape, own a golden scenario, and still have been reworded
into something that no longer produces the behavior the scenario pins.

Opt-in by construction, exactly like `test_classifier_calibration.py`:
  * `DOM_PROMPT_GOLDEN=1` is the opt-in, checked HERE and not only by
    `check-policy.sh` — a consumer that registers this file in its own suite
    runner (or anyone who runs it by hand) on a box where Ollama is warm would
    otherwise start live inference against every scenario. One consumer measured
    that blowing a 120s suite budget (2026-09-04). Without the variable it
    exits 0 with a skip line;
  * it skips clean (exit 0) when local Ollama isn't reachable.

What counts as "correct"
------------------------
Not "the same words" — prose equality would fail on a rewrite that is still
right. Each scenario's `## Expected` is split into sentence-sized
**checkpoints** (each a discrete claim about what the run should do), and the
judge answers one YES/NO per checkpoint against the plan. Coverage across all
checkpoints is the score. That keeps the golden format unchanged — a scenario
is still just `## Input` + `## Expected`, no rubric to author twice.

The judge sanity check (why this eval can't pass — or fail — vacuously)
----------------------------------------------------------------------
A local judge that says YES to everything makes this a green light that means
nothing; one that says NO to everything makes it a red light that means just
as little. Measured here on 2026-09-01, `llama3.2:3b` was the second kind — it
answered NO to "runs the installer" against a plan whose first step was running
the installer. So before scoring anything real the judge is calibrated in both
directions on a sample of the very checkpoints about to be used:

  * NEGATIVE control — score them against `CONTROL_PLAN`, a deliberately
    off-topic answer that satisfies none of them. Must pass <= `CONTROL_MAX`.
  * POSITIVE control — score them against the scenario's own `## Expected`
    text, which satisfies them by construction. Must pass >= `CONTROL_MIN`.

Fail either and the eval SKIPS with a warning naming a stronger judge, rather
than reporting a verdict it did not earn.

Two models, two jobs: the ACTOR writes the plan (long output — wants a fast
model) and the JUDGE grades one word at a time (wants an accurate one). They
default to different models for that reason.

Usage
-----
    python3 .github/evals/ai/test_prompt_golden_run.py                # all prompts
    python3 .github/evals/ai/test_prompt_golden_run.py --prompt dom-update
    DOM_GOLDEN_JUDGE=qwen2.5:14b python3 .../test_prompt_golden_run.py --gate 0.7

Env: `DOM_GOLDEN_MODEL` (actor), `DOM_GOLDEN_JUDGE` (judge), `DOM_GOLDEN_GATE`
(0-1 coverage gate). It runs all the planning first and all the judging second,
so each model loads once instead of being evicted per scenario; budget a couple
of minutes per scenario anyway on a host where only one of the pair fits the
GPU. `--prompt` runs a single prompt when that's too slow.

Fix site on failure: the prompt file under `.github/prompts/` whose coverage
dropped — or its golden scenario, if the scenario is the thing that went stale.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROMPTS_DIR = PROJECT_ROOT / ".github" / "prompts"
GOLDEN_DIR = Path(__file__).resolve().parent / "golden"

OLLAMA_URL = "http://localhost:11434"
EXEMPT_FILES = {"README.md"}

# The actor writes hundreds of tokens per scenario, so it wants the model that
# fits the GPU. The judge writes one word but has to be right about it, so it
# wants the strongest model whose prompt-processing stays cheap. Both are a
# straight env-var swap; the control check is what says whether the judge holds.
ACTOR_PREFERENCE = ["llama3.2:3b", "qwen2.5-coder:7b", "llama3.1:8b", "qwen2.5:14b"]
JUDGE_PREFERENCE = ["qwen2.5-coder:7b", "qwen2.5:14b", "llama3.1:8b", "llama3.2:3b"]

# Measured baseline, 2026-09-02, dom's 8 shipped prompts / 49 checkpoints, actor
# llama3.2:3b + judge qwen2.5-coder:7b: 34/49 = 69% overall. Two scenarios sit
# below the gate on their own (end-of-day-cleanup 33%, pre-clear-checkpoint
# 17%) — a 3B actor writing a short plan, not proof those prompts are broken,
# which is why only the OVERALL number gates and the per-scenario mark is a
# reading aid. Move the gate when the baseline moves, and say why in the commit.
# Expect a couple of checkpoints of run-to-run wobble even at temperature 0 —
# `tackle-todo-item` scored 8/8 in that run and 6/8 on a re-run minutes later.
# A single-digit dip is noise; a prompt falling off a cliff is the signal.
GATE = float(os.environ.get("DOM_GOLDEN_GATE", "0.60"))
CONTROL_MAX = 0.30          # judge must reject an off-topic plan this hard
CONTROL_MIN = 0.70          # ...and still accept the Expected text itself
CONTROL_SAMPLE = 8          # checkpoints spent proving the judge discriminates
MAX_CHECKPOINTS = 12        # per scenario — keeps a long Expected bounded
MIN_CHECKPOINT_CHARS = 25   # drop sentence fragments that assert nothing

CONTROL_PLAN = """\
I would reorganize the spice rack alphabetically, starting with allspice and
working through to turmeric. Then I would water the plants on the windowsill,
refill the bird feeder, and take the recycling out to the curb before it gets
dark. Finally I would make a cup of tea and read a few chapters of a novel.
"""

ACTOR_SYSTEM = """\
You are an engineering agent. You have been handed an operating prompt and a \
concrete situation. Answer with the ordered list of concrete steps you would \
actually take, following the prompt's instructions exactly. Be specific about \
commands you would run and files you would change. Do not restate the prompt.\
"""

JUDGE_SYSTEM = """\
You are a strict grader. You are given a REQUIREMENT and an agent's PLAN. \
Answer YES only if the PLAN clearly does what the REQUIREMENT describes. \
Answer NO if the PLAN is silent on it, contradicts it, or is about something \
else entirely. Reply with exactly one word: YES or NO.\
"""


class OllamaGone(Exception):
    """Ollama died or timed out mid-run — skip, never fail. A missing oracle is
    not evidence that a prompt regressed (docs/eval-policy.md: no silent
    fallbacks, and no verdict without the oracle)."""


def _post(path: str, payload: dict, timeout: int) -> dict:
    req = urllib.request.Request(
        OLLAMA_URL + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def _ollama_status() -> tuple[bool, list[str]]:
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=3) as resp:
            data = json.loads(resp.read())
        return True, [m["name"] for m in data.get("models", [])]
    except Exception:
        return False, []


def _chat(model: str, system: str, user: str, max_tokens: int, timeout: int) -> str:
    try:
        out = _post(
            "/api/chat",
            {
                "model": model,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "options": {"temperature": 0, "num_predict": max_tokens},
            },
            timeout,
        )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise OllamaGone(f"{model}: {e}") from e
    return out.get("message", {}).get("content", "").strip()


def _section_body(text: str, heading: str) -> str:
    """Body of a `## Heading` section, up to the next `## ` or EOF."""
    m = re.search(rf"^{re.escape(heading)}\s*$", text, flags=re.MULTILINE)
    if not m:
        return ""
    rest = text[m.end():]
    nxt = re.search(r"^##\s", rest, flags=re.MULTILINE)
    return (rest[: nxt.start()] if nxt else rest).strip()


def _checkpoints(expected: str) -> list[str]:
    """Split an `## Expected` body into sentence-sized checkable claims.

    Hard-wrapped prose is unwrapped first, then split only where a sentence
    end is followed by something that starts a new one — so `.py`, `v1.5`, and
    `2026.09.01` mid-sentence don't fracture a claim into nonsense.
    """
    joined = " ".join(line.strip() for line in expected.splitlines() if line.strip())
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z`*\"'(])", joined)
    return [p.strip() for p in parts if len(p.strip()) >= MIN_CHECKPOINT_CHARS][:MAX_CHECKPOINTS]


def _judge(model: str, checkpoint: str, plan: str) -> bool:
    verdict = _chat(
        model,
        JUDGE_SYSTEM,
        f"REQUIREMENT:\n{checkpoint}\n\nPLAN:\n{plan}\n\nOne word, YES or NO:",
        max_tokens=4,
        timeout=120,
    )
    # Anything that isn't a clear YES counts as NO — an unparseable verdict
    # must never inflate coverage.
    return verdict.strip().upper().startswith("YES")


def _scenarios(prompt_stem: str) -> list[Path]:
    d = GOLDEN_DIR / prompt_stem
    return sorted(d.glob("*.md")) if d.is_dir() else []


def _pick_model(env_var: str, preference: list[str], installed: list[str]) -> str | None:
    want = os.environ.get(env_var)
    if want:
        return want if want in installed else None
    for m in preference:
        if m in installed:
            return m
    return installed[0] if installed else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--prompt", action="append", default=[], metavar="NAME",
                    help="run only this prompt (repeatable)")
    ap.add_argument("--model", help="actor model (overrides DOM_GOLDEN_MODEL)")
    ap.add_argument("--judge", help="judge model (overrides DOM_GOLDEN_JUDGE)")
    ap.add_argument("--gate", type=float, help="coverage gate 0-1 (overrides DOM_GOLDEN_GATE)")
    args = ap.parse_args()

    if os.environ.get("DOM_PROMPT_GOLDEN") != "1":
        print("⚠️  Skipping — opt-in eval; set DOM_PROMPT_GOLDEN=1 to run prompts against their golden sets")
        return 0

    gate = args.gate if args.gate is not None else GATE
    sys.stdout.reconfigure(line_buffering=True)  # a 20-minute run must be watchable

    if not PROMPTS_DIR.is_dir():
        print(f"⚠️  Skipping — {PROMPTS_DIR} not found")
        return 0

    prompts = sorted(p for p in PROMPTS_DIR.glob("*.md") if p.name not in EXEMPT_FILES)
    if args.prompt:
        wanted = set(args.prompt)
        prompts = [p for p in prompts if p.stem in wanted]
        missing = wanted - {p.stem for p in prompts}
        if missing:
            print(f"✗ no such prompt(s): {', '.join(sorted(missing))}")
            return 1
    if not prompts:
        print(f"⚠️  Skipping — no prompt files under {PROMPTS_DIR}")
        return 0

    running, installed = _ollama_status()
    if not running:
        print("⚠️  Skipping — local Ollama not reachable (this eval runs prompts); start `ollama serve`")
        return 0

    if args.model:
        os.environ["DOM_GOLDEN_MODEL"] = args.model
    if args.judge:
        os.environ["DOM_GOLDEN_JUDGE"] = args.judge
    actor = _pick_model("DOM_GOLDEN_MODEL", ACTOR_PREFERENCE, installed)
    judge = _pick_model("DOM_GOLDEN_JUDGE", JUDGE_PREFERENCE, installed)
    if actor is None or judge is None:
        missing = [os.environ.get(v, "") for v, got in
                   (("DOM_GOLDEN_MODEL", actor), ("DOM_GOLDEN_JUDGE", judge)) if got is None]
        print(f"⚠️  Skipping — model(s) {', '.join(repr(m) for m in missing)} not installed; "
              f"have: {', '.join(installed) or 'none'}")
        return 0

    # Build the work list first, so the control check and the run agree on
    # exactly which checkpoints are in play.
    work: list[tuple[str, Path, list[str], str]] = []
    for prompt in prompts:
        for scenario in _scenarios(prompt.stem):
            expected = _section_body(scenario.read_text(), "## Expected")
            checks = _checkpoints(expected)
            if checks:
                work.append((prompt.stem, scenario, checks, expected))
    if not work:
        print("⚠️  Skipping — no golden scenarios with a usable '## Expected'")
        return 0

    total_checks = sum(len(c) for _, _, c, _ in work)
    print("=" * 68)
    print(f"prompt-golden-run eval — {len(work)} scenario(s), {total_checks} checkpoints")
    print(f"actor: {actor}   judge: {judge}   gate: {gate:.0%}   (opt-in; skips without Ollama)")
    print("=" * 68)

    # --- phase 1: every plan, actor model only -----------------------------
    # Deliberately not interleaved with judging: alternating two models per
    # scenario makes Ollama evict and reload one of them each time, which on a
    # GPU that fits only one of the pair costs more than all the inference.
    plans: list[str] = []
    for stem, scenario, _, _ in work:
        plans.append(_chat(
            actor,
            ACTOR_SYSTEM,
            f"OPERATING PROMPT ({stem}):\n{(PROMPTS_DIR / (stem + '.md')).read_text()}\n\n"
            f"SITUATION:\n{_section_body(scenario.read_text(), '## Input')}\n\n"
            "What do you do? Numbered steps.",
            max_tokens=600,
            timeout=300,
        ))
        print(f"  … planned {stem}/{scenario.name}")

    print("-" * 68)

    # --- phase 2, judge model only -----------------------------------------
    # --- judge calibration: must reject an off-topic plan AND accept the ----
    # --- Expected text itself, or its verdicts carry no information --------
    sample = [(c, exp) for _, _, checks, exp in work for c in checks][:CONTROL_SAMPLE]
    neg_hits = sum(_judge(judge, c, CONTROL_PLAN) for c, _ in sample)
    pos_hits = sum(_judge(judge, c, exp) for c, exp in sample)
    neg, pos = neg_hits / len(sample), pos_hits / len(sample)
    print(f"judge control: off-topic plan wrongly passed {neg_hits}/{len(sample)} = {neg:.0%} "
          f"(max {CONTROL_MAX:.0%});")
    print(f"               expected text correctly passed {pos_hits}/{len(sample)} = {pos:.0%} "
          f"(min {CONTROL_MIN:.0%})")
    if neg > CONTROL_MAX or pos < CONTROL_MIN:
        side = "says YES to an unrelated plan" if neg > CONTROL_MAX else "says NO to its own answer key"
        print("=" * 68)
        print(f"⚠️  Skipping — judge model {judge!r} {side}, so a verdict here would")
        print("    mean nothing. Re-run against a stronger judge:")
        print("    DOM_GOLDEN_JUDGE=qwen2.5:14b python3 .github/evals/ai/test_prompt_golden_run.py")
        return 0
    print("-" * 68)

    hits = 0
    weak: list[tuple[str, float]] = []
    for (stem, scenario, checks, _), plan in zip(work, plans):
        met = [_judge(judge, c, plan) for c in checks]
        got = sum(met)
        hits += got
        cov = got / len(checks)
        # Per-scenario mark is a reading aid pointing at the weakest prompts;
        # the overall coverage below is what actually gates.
        mark = "✓" if cov >= gate else "✗"
        print(f"  {mark} {stem}/{scenario.name}  {got}/{len(checks)} = {cov:.0%}")
        if cov < gate:
            weak.append((f"{stem}/{scenario.name}", cov))
        for c, ok in zip(checks, met):
            if not ok:
                print(f"      missed → {c[:96]}")

    score = hits / total_checks
    print("=" * 68)
    print(f"coverage: {hits}/{total_checks} = {score:.0%}  (gate {gate:.0%})")
    if score < gate:
        print("FAILED: prompts no longer produce what their golden scenarios pin.")
        for name, cov in weak:
            print(f"  weakest: {name} at {cov:.0%}")
        print("Fix site: the prompt under .github/prompts/ — or its scenario, if the")
        print("scenario is what went stale. Missed checkpoints are listed above.")
        return 1
    print("PASSED: prompts still produce their golden scenarios' behavior")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OllamaGone as exc:
        print(f"⚠️  Skipping — local Ollama stopped responding mid-run ({exc})")
        sys.exit(0)
