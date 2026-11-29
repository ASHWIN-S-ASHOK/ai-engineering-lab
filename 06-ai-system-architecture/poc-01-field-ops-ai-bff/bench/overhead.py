"""Measure the BFF's own overhead per request with the LLM mocked out (zero upstream latency).

What this isolates: JWT verification, PII redaction, FTS5 + NumPy RRF retrieval, citation
verification, pydantic (de)serialization, tracing, ASGI. Upstream model latency is excluded
on purpose; that is what the live runs in RESULTS.md measure.

    uv run python bench/overhead.py --n 300
"""

import argparse
import asyncio
import json
import platform
import statistics
import time

import httpx

from field_ops_bff.app import create_app
from field_ops_bff.auth import mint_token
from field_ops_bff.config import AppSettings
from field_ops_bff.models import ChunkRecord
from field_ops_bff.storage import SqliteBffStore

SECRET = "bench-only-secret-0123456789abcdefghij"


def _mock() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if ":embedContent" in str(request.url):
            return httpx.Response(200, json={"embedding": {"values": [1.0, 0.0, 0.0, 0.0]}})
        text = json.loads(request.content)["contents"][0]["parts"][0]["text"]
        if "Context:" in text:
            out = json.dumps({"answer": "14 days.", "abstained": False,
                              "citations": [{"chunk_id": "c0", "quote": "refund within 14 days"}]})
        else:
            out = "Summary."
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": out}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 8}})
    return httpx.MockTransport(handler)


def _pct(xs: list[float], p: float) -> float:
    return statistics.quantiles(xs, n=100)[int(p) - 1]


async def run(n: int, corpus_size: int) -> dict[str, dict[str, float]]:
    settings = AppSettings(_env_file=None, gemini_api_key="k", auth_jwt_secret=SECRET)
    store = SqliteBffStore(":memory:")
    chunks = [ChunkRecord(chunk_id=f"c{i}", tenant_id="t1", doc_id=f"d{i}",
                          text=f"Policy {i}: damaged parcels qualify for refund within 14 days.")
              for i in range(corpus_size)]
    vecs = [[1.0, (i % 7) / 7, (i % 5) / 5, 0.1] for i in range(corpus_size)]
    store.add_chunks(chunks, vecs)
    app = create_app(settings=settings, store=store, mock_transport=_mock())
    hdr = {"Authorization": "Bearer " + mint_token(settings, subject="b", tenant_id="t1",
                                                   roles=["field_agent"])}
    cases = {
        "POST /v1/summarize": ("/v1/summarize",
                               {"note_text": "SHP-1042 late, call +91 98765 43210, UPI a@ybl"}),
        "POST /v1/rag/query": ("/v1/rag/query", {"query": "damaged parcel refund", "top_k": 3}),
    }
    results: dict[str, dict[str, float]] = {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url="http://bench") as client:
        for name, (path, body) in cases.items():
            for _ in range(20):  # warm-up
                await client.post(path, json=body, headers=hdr)
            samples = []
            for _ in range(n):
                t0 = time.perf_counter()
                r = await client.post(path, json=body, headers=hdr)
                samples.append((time.perf_counter() - t0) * 1000)
                assert r.status_code == 200, r.text
            results[name] = {"p50_ms": round(statistics.median(samples), 2),
                             "p95_ms": round(_pct(samples, 95), 2),
                             "p99_ms": round(_pct(samples, 99), 2)}
    store.close()
    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--corpus", type=int, default=500)
    a = ap.parse_args()
    res = asyncio.run(run(a.n, a.corpus))
    print(f"n={a.n} corpus={a.corpus} chunks python={platform.python_version()} "
          f"machine={platform.machine()}\n")
    print("| endpoint | p50 ms | p95 ms | p99 ms |\n| --- | --- | --- | --- |")
    for k, v in res.items():
        print(f"| `{k}` | {v['p50_ms']} | {v['p95_ms']} | {v['p99_ms']} |")


if __name__ == "__main__":
    main()
