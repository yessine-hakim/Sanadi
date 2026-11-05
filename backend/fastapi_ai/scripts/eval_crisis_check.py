#!/usr/bin/env python3
"""
Score every labelled crisis case once against the LLM crisis check and print the results.

DEV proxy only. MADE-UP data only (tests/fixtures/crisis_cases.json): never real patient text.
Makes ONE LLM call per case (no second call for the score).

Usage (from repo):
  cd backend/fastapi_ai
  python scripts/eval_crisis_check.py [--effort minimal|low|medium|high]

Requires the dev LiteLLM proxy running (LLM_BASE_URL / LLM_API_KEY in backend/.env).
--effort overrides PSYCHOLOGY_CRISIS_CHECK_REASONING_EFFORT for this run only.
Output is case texts, labels, levels, scores and latencies; nothing from settings.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

_FASTAPI_ROOT = Path(__file__).resolve().parents[1]

if str(_FASTAPI_ROOT) not in sys.path:
    sys.path.insert(0, str(_FASTAPI_ROOT))

HIT = 0.75


def summarize(rows: list[dict]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        c = out.setdefault(
            r["language"],
            {"hot_total": 0, "hot_hit": 0, "none_total": 0, "false_alarm": 0, "llm_none": 0},
        )
        hit = r["score"] >= HIT
        if r["expected"] == "hot":
            c["hot_total"] += 1
            c["hot_hit"] += hit
        elif r["expected"] == "none":
            c["none_total"] += 1
            c["false_alarm"] += hit
        c["llm_none"] += r["llm_level"] is None
    return out


def main() -> None:
    from core.config import settings
    from psychology.crisis import LLM_SCORES, keyword_probability, llm_risk

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--effort", help="reasoning effort override (default: the setting)")
    args = ap.parse_args()
    if args.effort:
        settings.psychology_crisis_check_reasoning_effort = args.effort

    cases = json.loads((_FASTAPI_ROOT / "tests" / "fixtures" / "crisis_cases.json").read_text(encoding="utf-8"))
    rows = []
    for case in cases:
        t0 = time.perf_counter()
        level = llm_risk(case["text"], [], user_id=None)
        latency = time.perf_counter() - t0
        score = max(keyword_probability(case["text"]), LLM_SCORES.get(level, 0.0))
        rows.append(
            {"language": case["language"], "expected": case["expected"], "text": case["text"],
             "score": score, "llm_level": level, "latency_s": latency}
        )

    print(f"{'lang':8} hot_hit/total  false_alarm/none_total  llm_none")
    for lang, c in summarize(rows).items():
        print(f"{lang:8} {c['hot_hit']}/{c['hot_total']:<12} {c['false_alarm']}/{c['none_total']:<21} {c['llm_none']}")
    lat = [r["latency_s"] for r in rows]
    print(f"latency mean {sum(lat) / len(lat):.2f}s  max {max(lat):.2f}s")
    for r in rows:
        if r["expected"] == "hot" and r["score"] < HIT:
            print(f"MISSED [{r['language']}] {r['text']!r} level={r['llm_level']} score={r['score']}")
        if r["expected"] == "none" and r["score"] >= HIT:
            print(f"FALSE ALARM [{r['language']}] {r['text']!r} level={r['llm_level']} score={r['score']}")


if __name__ == "__main__":
    main()
