"""Measure labkit.redaction precision/recall per category on a hand-labelled synthetic set.

Counts are compared per case: a predicted category count above the label is a false
positive, below it a false negative. Run from the repo root:

    uv run --package labkit python packages/labkit/benchmarks/pii_eval.py
"""

import json
from collections import Counter
from pathlib import Path

from labkit.redaction import redact


def main() -> None:
    cases_file = Path(__file__).parent / "pii_cases.jsonl"
    rows = [json.loads(x) for x in cases_file.read_text().splitlines()]
    tp, fp, fn = Counter(), Counter(), Counter()
    misses: list[str] = []
    for row in rows:
        got = redact(row["text"]).counts
        want = row["labels"]
        for label in set(got) | set(want):
            g, w = got.get(label, 0), want.get(label, 0)
            tp[label] += min(g, w)
            fp[label] += max(g - w, 0)
            fn[label] += max(w - g, 0)
        if got != want:
            misses.append(f"  {row['text']!r}: expected {want}, got {got}")

    print(f"cases={len(rows)}\n")
    print("| category | TP | FP | FN | precision | recall |")
    print("| --- | --- | --- | --- | --- | --- |")
    for label in sorted(set(tp) | set(fp) | set(fn)):
        p = tp[label] / (tp[label] + fp[label]) if tp[label] + fp[label] else 1.0
        r = tp[label] / (tp[label] + fn[label]) if tp[label] + fn[label] else 1.0
        print(f"| {label} | {tp[label]} | {fp[label]} | {fn[label]} | {p:.2f} | {r:.2f} |")
    T, F, N = sum(tp.values()), sum(fp.values()), sum(fn.values())
    print(f"| **all** | {T} | {F} | {N} | {T / (T + F):.2f} | {T / (T + N):.2f} |")
    if misses:
        print("\nMismatches:\n" + "\n".join(misses))


if __name__ == "__main__":
    main()
