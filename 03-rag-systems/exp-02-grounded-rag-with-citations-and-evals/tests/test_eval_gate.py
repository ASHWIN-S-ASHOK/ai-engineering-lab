"""The offline retrieval gate must pass on the committed golden set and catch regressions."""

import json

from grounded_rag_poc.eval_gate import EVAL_DIR, HashingEmbedder, ModeScore, check, score


async def test_golden_set_meets_committed_thresholds() -> None:
    thresholds = json.loads((EVAL_DIR / "thresholds.json").read_text())
    scores = await score(k=3, kind="hashing")
    assert {s.mode for s in scores} == {"bm25", "dense", "hybrid"}
    assert check(scores, thresholds) == []


def test_gate_reports_regressions() -> None:
    regressed = [ModeScore("hybrid", 0.5, 0.4, {}, ["x"])]
    failures = check(regressed, {"hybrid": {"min_recall_at_k": 0.9, "min_mrr": 0.8}})
    assert len(failures) == 2


def test_hashing_embedder_is_deterministic() -> None:
    a = HashingEmbedder().embed(["SKU-4812-X battery"])
    b = HashingEmbedder().embed(["SKU-4812-X battery"])
    assert a == b
    assert len(a[0]) == 1024
