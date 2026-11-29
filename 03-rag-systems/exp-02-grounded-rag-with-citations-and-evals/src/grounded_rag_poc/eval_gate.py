"""Retrieval regression gate: golden set -> recall@k / MRR per mode -> pass/fail vs thresholds.

Runs in CI with no network and no API keys, using a deterministic char n-gram
feature-hashing embedder as the "dense" leg. That embedder is *lexical*, not semantic, so
offline numbers are a regression floor for the retrieval stack (FTS5 sanitizer, RRF fusion,
tenant/ranking code paths), not a model-quality claim. Run with ``--embedder live`` and a
real ``EMBEDDING_PROVIDER`` to measure true dense vs hybrid quality.

Usage:
    uv run python -m grounded_rag_poc.eval_gate                     # offline gate (CI)
    uv run python -m grounded_rag_poc.eval_gate --embedder live     # real embeddings
    uv run python -m grounded_rag_poc.eval_gate --write-baseline    # refresh results file
"""

import argparse
import asyncio
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from statistics import mean
from typing import Literal

import numpy as np

from grounded_rag_poc.evaluation import recall_at_k, reciprocal_rank
from grounded_rag_poc.models import ChunkRecord, RagEvalCase, RetrievalMode
from grounded_rag_poc.store import SqliteHybridStore

EVAL_DIR = Path(__file__).resolve().parents[2] / "evals"
MODES: tuple[RetrievalMode, ...] = ("bm25", "dense", "hybrid")
EmbedderKind = Literal["hashing", "live"]


class HashingEmbedder:
    """Deterministic char 3-5-gram + word unigram feature hashing (signed), L2-normalised later.

    A classic offline baseline (Weinberger et al., 2009): no model download, stable across
    machines, good enough to exercise dense-ranking and fusion code paths.
    """

    def __init__(self, dim: int = 1024) -> None:
        self.dim = dim

    def _features(self, text: str) -> list[str]:
        words = re.findall(r"[a-z0-9]+", text.lower())
        feats = [f"w:{w}" for w in words]
        for w in words:
            padded = f" {w} "
            for n in (3, 4, 5):
                feats.extend(f"c{n}:{padded[i : i + n]}" for i in range(len(padded) - n + 1))
        return feats

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = np.zeros(self.dim, dtype=np.float64)
            for feat in self._features(text):
                digest = hashlib.blake2b(feat.encode(), digest_size=8).digest()
                h = int.from_bytes(digest, "little")
                vec[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
            out.append(vec.tolist())
        return out


@dataclass(frozen=True)
class ModeScore:
    mode: RetrievalMode
    mean_recall_at_k: float
    mrr: float
    per_category_recall: dict[str, float]
    misses: list[str]


def load_golden() -> tuple[list[ChunkRecord], list[RagEvalCase]]:
    chunks = []
    for line in (EVAL_DIR / "golden_corpus.jsonl").read_text().splitlines():
        row = json.loads(line)
        chunks.append(
            ChunkRecord(
                chunk_id=f"{row['doc_id']}#0",
                doc_id=row["doc_id"],
                chunk_index=0,
                title=row["title"],
                text=row["text"],
            )
        )
    cases = [
        RagEvalCase.model_validate_json(line)
        for line in (EVAL_DIR / "golden_cases.jsonl").read_text().splitlines()
    ]
    return chunks, cases


async def _embed(texts: list[str], *, kind: EmbedderKind, task: str) -> list[list[float]]:
    if kind == "hashing":
        return HashingEmbedder().embed(texts)

    from grounded_rag_poc.config import AppSettings
    from grounded_rag_poc.providers import EMBEDDER_REGISTRY
    from grounded_rag_poc.transport import ResilientHttpTransport

    settings = AppSettings()
    runtime, key = settings.resolve_embedder(require_credentials=True)
    embedder = EMBEDDER_REGISTRY[runtime.provider]  # type: ignore[index]
    async with ResilientHttpTransport(timeout_seconds=settings.http_timeout_seconds) as t:
        return await embedder.embed_batch(
            texts, task=task, runtime=runtime, api_key=key, transport=t  # type: ignore[arg-type]
        )


async def score(*, k: int, kind: EmbedderKind) -> list[ModeScore]:
    chunks, cases = load_golden()
    answerable = [c for c in cases if c.relevant_doc_ids]

    store = SqliteHybridStore(":memory:")
    try:
        doc_texts = [f"{c.title}. {c.text}" for c in chunks]
        store.add_chunks(chunks, await _embed(doc_texts, kind=kind, task="document"))
        q_vecs = await _embed([c.query for c in answerable], kind=kind, task="query")

        scores: list[ModeScore] = []
        for mode in MODES:
            recalls: dict[str, list[float]] = {}
            rrs: list[float] = []
            misses: list[str] = []
            for case, qv in zip(answerable, q_vecs, strict=True):
                hits = store.search(query_text=case.query, query_vector=qv, top_k=k, mode=mode)
                docs = [h.chunk.doc_id for h in hits]
                r = recall_at_k(docs, case.relevant_doc_ids, k=k)
                recalls.setdefault(case.category, []).append(r)
                rrs.append(reciprocal_rank(docs, case.relevant_doc_ids))
                if r < 1.0:
                    misses.append(case.case_id)
            flat = [v for vs in recalls.values() for v in vs]
            scores.append(
                ModeScore(
                    mode=mode,
                    mean_recall_at_k=round(mean(flat), 4),
                    mrr=round(mean(rrs), 4),
                    per_category_recall={
                        cat: round(mean(v), 4) for cat, v in sorted(recalls.items())
                    },
                    misses=misses,
                )
            )
        return scores
    finally:
        store.close()


def check(scores: list[ModeScore], thresholds: dict[str, dict[str, float]]) -> list[str]:
    """Return human-readable threshold violations (empty list == pass)."""
    failures = []
    for s in scores:
        floor = thresholds.get(s.mode, {})
        if not isinstance(floor, dict):
            continue
        if s.mean_recall_at_k < floor.get("min_recall_at_k", 0.0):
            failures.append(
                f"{s.mode}: recall@k {s.mean_recall_at_k} < {floor['min_recall_at_k']}"
            )
        if s.mrr < floor.get("min_mrr", 0.0):
            failures.append(f"{s.mode}: MRR {s.mrr} < {floor['min_mrr']}")
    return failures


def _render(scores: list[ModeScore], k: int, kind: str) -> str:
    lines = [f"Retrieval eval (k={k}, embedder={kind})", "", "| mode | recall@k | MRR | misses |"]
    lines.append("| --- | --- | --- | --- |")
    for s in scores:
        lines.append(
            f"| {s.mode} | {s.mean_recall_at_k:.4f} | {s.mrr:.4f} | {', '.join(s.misses) or '-'} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieval regression gate.")
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--embedder", choices=["hashing", "live"], default="hashing")
    parser.add_argument("--write-baseline", action="store_true")
    args = parser.parse_args()

    scores = asyncio.run(score(k=args.k, kind=args.embedder))
    print(_render(scores, args.k, args.embedder))

    result = {
        "k": args.k,
        "embedder": args.embedder,
        "modes": {s.mode: s.__dict__ for s in scores},
    }
    if args.write_baseline:
        out = EVAL_DIR / f"results-{args.embedder}.json"
        out.write_text(json.dumps(result, indent=2) + "\n")
        print(f"\nWrote {out.name}")

    if args.embedder == "hashing":
        thresholds = json.loads((EVAL_DIR / "thresholds.json").read_text())
        failures = check(scores, thresholds)
        if failures:
            print("\nEVAL GATE FAILED:\n  " + "\n  ".join(failures), file=sys.stderr)
            sys.exit(1)
        print("\nEval gate passed.")


if __name__ == "__main__":
    main()
