#!/usr/bin/env python3
"""Turn every saved eval run into one comparison table (eval/SCOREBOARD.md).

    python3 eval/run_eval.py --url ... --out eval/results/aureon-1.1-q4.json
    python3 eval/run_eval.py --url ... --out eval/results/gemma-4-e4b-q4.json   # other models, same hardware
    python3 eval/scoreboard.py
"""
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def main():
    runs = []
    for p in sorted((HERE / "results").glob("*.json")):
        s = json.loads(p.read_text())["summary"]
        runs.append((p.stem, s))
    if not runs:
        print("no results yet in eval/results/")
        return
    cats = sorted({c for _, s in runs for c in s["by_category"]})
    head = "| run | score | passed | passes per 1k tokens | output tokens | seconds | " + " | ".join(cats) + " |"
    sep = "|" + " --- |" * (6 + len(cats))
    rows = [f"| {name} | {s['score']}% | {s['passed']}/{s['total']} | {s['passes_per_1k_tokens']} | {s['output_tokens']} | {s['seconds']} | "
            + " | ".join(s["by_category"].get(c, "–") for c in cats) + " |"
            for name, s in sorted(runs, key=lambda r: (-r[1]["score"], -r[1]["passes_per_1k_tokens"]))]
    text = ("# aureon scoreboard\n\nevery run of `eval/run_eval.py` saved in `eval/results/`, best first. "
            "same tasks, temperature 0. \"passes per 1k tokens\" rewards getting it right without rambling.\n\n"
            + "\n".join([head, sep] + rows) + "\n")
    (HERE / "SCOREBOARD.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
