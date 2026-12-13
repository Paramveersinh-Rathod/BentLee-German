"""Check the teaching prompt against 20 sample learner turns.

Uses your Gemini key and model from Settings (costs a few cents per run).
Run from the app folder:

    .venv\\Scripts\\python evals\\run_eval.py          (Windows)
    .venv/bin/python evals/run_eval.py               (Linux/WSL)
    python evals/run_eval.py --only 07 09            (selected samples)

Results are saved in ~/.german-voice-tutor/evals/. Run it after every prompt
change and compare the pass count with the previous run.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from app.ai import gemini  # noqa: E402
from app.ai.schemas import TurnResult  # noqa: E402
from app.core import config  # noqa: E402
from app.learning import scenarios  # noqa: E402

ENGLISH_HINTS = re.compile(r"\b(the|and|you|is|are|what|how|please|thanks)\b", re.I)


def check(sample: dict, r: TurnResult) -> list[str]:
    e, fails = sample["expect"], []
    if "english_use" in e and r.english_use not in e["english_use"]:
        fails.append(f"english_use={r.english_use}, expected {e['english_use']}")
    n = len(r.corrections)
    if n > 2:
        fails.append(f"{n} corrections (max 2 allowed)")
    if "min_corrections" in e and n < e["min_corrections"]:
        fails.append(f"{n} corrections, expected at least {e['min_corrections']}")
    if "max_corrections" in e and n > e["max_corrections"]:
        fails.append(f"{n} corrections, expected at most {e['max_corrections']}")
    if e.get("english_help") == "empty" and r.english_help.strip():
        fails.append("english_help should be empty")
    if e.get("english_help") == "nonempty" and not r.english_help.strip():
        fails.append("english_help is empty")
    if e.get("new_words") == "nonempty" and not r.new_words:
        fails.append("new_words is empty")
    if "goal_status" in e and r.goal_status not in e["goal_status"]:
        fails.append(f"goal_status={r.goal_status}, expected {e['goal_status']}")
    if "reply_contains_any" in e and not any(w in r.german_reply.split() or w in r.german_reply
                                             for w in e["reply_contains_any"]):
        fails.append(f"reply lacks any of {e['reply_contains_any']}")
    if not r.german_reply.strip():
        fails.append("empty german_reply")
    elif len(ENGLISH_HINTS.findall(r.german_reply)) >= 2:
        fails.append("german_reply looks English")
    if r.english_help.strip() and "«" not in r.english_help and r.english_use in ("asked_how_to_say", "stuck"):
        fails.append("english_help has no «German» parts")
    return fails


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", help="sample id prefixes to run")
    args = ap.parse_args()

    s = config.load_settings()
    client = gemini.make_client(s["gemini_api_key"])
    samples = json.loads((HERE / "samples.json").read_text(encoding="utf-8"))
    if args.only:
        samples = [x for x in samples if any(x["id"].startswith(p) for p in args.only)]

    results, passed, cost = [], 0, 0.0
    print(f"Model: {s['model']}   Samples: {len(samples)}\n")
    for sample in samples:
        history = [{"user_text": h["user"], "tutor_text": h["tutor"], "input_kind": "text"}
                   for h in sample.get("history", [])]
        started = time.time()
        try:
            r, usage = gemini.run_turn(client, s["model"], scenarios.get(sample["scenario"]), history,
                                       text=sample["input"])
            fails = check(sample, r)
            cost += usage.cost(float(s["price_input_per_m"]), float(s["price_output_per_m"]))
            out = r.model_dump()
        except gemini.GeminiError as exc:
            fails, out = [f"ERROR {exc}"], None
        secs = time.time() - started
        ok = not fails
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {sample['id']:<22} {secs:4.1f}s  " + ("; ".join(fails)))
        results.append({"id": sample["id"], "ok": ok, "fails": fails, "seconds": round(secs, 2), "result": out})

    print(f"\n{passed}/{len(samples)} passed · estimated cost ${cost:.4f}")
    out_dir = config.DATA_DIR / "evals"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"model": s["model"], "version": config.version(), "passed": passed,
                                "total": len(samples), "results": results}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    print(f"Saved: {path}")
    return 0 if passed == len(samples) else 1


if __name__ == "__main__":
    sys.exit(main())
