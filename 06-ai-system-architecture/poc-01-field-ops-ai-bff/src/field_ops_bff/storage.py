"""Tenant-scoped SQLite store for hybrid RAG chunks and HITL AgentRunState snapshots."""

import json
import re
import sqlite3

import numpy as np

from field_ops_bff.models import AgentRunState, ChunkRecord, RetrievalMode, SearchHit


def l2_normalize(vectors: np.ndarray) -> np.ndarray:
    """Return L2-normalized copy of a 1D or 2D array without NaNs on zero vectors."""
    arr = np.asarray(vectors, dtype=np.float64)
    if arr.ndim == 1:
        norm = float(np.linalg.norm(arr))
        return np.zeros_like(arr) if norm == 0.0 else arr / norm
    if arr.ndim == 2:
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        safe = np.where(norms == 0.0, 1.0, norms)
        return np.where(norms == 0.0, 0.0, arr / safe)
    raise ValueError(f"Expected 1D or 2D array, got {arr.ndim}D.")


def sanitize_fts5_query(query_text: str) -> str | None:
    """Convert raw text into a safe FTS5 OR expression preventing operator syntax crashes."""
    tokens = re.findall(r"[A-Za-z0-9_]+", query_text)
    if not tokens:
        return None
    return " OR ".join(f'"{tok}"' for tok in tokens)


class SqliteBffStore:
    """Unified SQLite persistence for tenant-scoped RAG and HITL state snapshots."""

    def __init__(
        self, db_path: str = ":memory:", *, rrf_k: int = 60, candidate_depth: int = 50
    ) -> None:
        self._rrf_k = rrf_k
        # Each leg contributes at most this many candidates to fusion (standard RRF practice);
        # keeps query cost bounded as the corpus grows instead of ranking every chunk.
        self._depth = candidate_depth
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # Per-tenant (chunk_ids, unit-normalised matrix). Built lazily on first query and
        # dropped on writes, so queries do one matmul instead of re-parsing every embedding.
        self._matrix_cache: dict[str, tuple[list[str], np.ndarray]] = {}
        self._init_schema()

    def close(self) -> None:
        """Close the SQLite connection."""
        self._conn.close()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    doc_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    text TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
                USING fts5(chunk_id UNINDEXED, tenant_id UNINDEXED, title, text)
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_runs (
                    run_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    state_json TEXT NOT NULL
                )
                """
            )

    def add_chunks(
        self,
        chunks: list[ChunkRecord],
        vectors: list[list[float]] | np.ndarray,
    ) -> None:
        """Upsert tenant-scoped chunks and unit-normalized embeddings."""
        if not chunks:
            return
        mat = np.asarray(vectors, dtype=np.float64)
        if mat.ndim != 2 or mat.shape[0] != len(chunks):
            raise ValueError(f"Expected ({len(chunks)}, D) vectors, got {mat.shape}.")
        normed = l2_normalize(mat)
        for tenant in {c.tenant_id for c in chunks}:
            self._matrix_cache.pop(tenant, None)

        with self._conn:
            for chunk, vec in zip(chunks, normed, strict=True):
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO chunks (
                        chunk_id, tenant_id, doc_id, title, text, embedding_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.chunk_id,
                        chunk.tenant_id,
                        chunk.doc_id,
                        chunk.title,
                        chunk.text,
                        json.dumps(vec.tolist()),
                    ),
                )
                self._conn.execute(
                    "DELETE FROM chunks_fts WHERE chunk_id = ?",
                    (chunk.chunk_id,),
                )
                self._conn.execute(
                    "INSERT INTO chunks_fts (chunk_id, tenant_id, title, text) VALUES (?, ?, ?, ?)",
                    (chunk.chunk_id, chunk.tenant_id, chunk.title, chunk.text),
                )

    def search_chunks(
        self,
        *,
        tenant_id: str,
        query_text: str,
        query_vector: list[float] | np.ndarray,
        top_k: int = 3,
        mode: RetrievalMode = "hybrid",
    ) -> list[SearchHit]:
        """Search chunks strictly within ``tenant_id`` using dense, BM25, or hybrid RRF."""
        dense_ranked = self._dense_rank(tenant_id=tenant_id, query_vector=query_vector)
        if not dense_ranked:
            return []

        bm25_ranked = (
            self._bm25_rank(tenant_id=tenant_id, query_text=query_text)
            if mode in {"bm25", "hybrid"}
            else []
        )
        dense_pos = {cid: rank for rank, (cid, _) in enumerate(dense_ranked, start=1)}
        bm25_pos = {cid: rank for rank, cid in enumerate(bm25_ranked, start=1)}

        if mode == "dense":
            ordered_ids = [cid for cid, _ in dense_ranked[:top_k]]
            scores = {cid: round(score, 6) for cid, score in dense_ranked}
        elif mode == "bm25":
            ordered_ids = bm25_ranked[:top_k]
            scores = {cid: round(1.0 / rank, 6) for rank, cid in enumerate(bm25_ranked, start=1)}
        else:
            all_ids = set(dense_pos) | set(bm25_pos)
            scores = {
                cid: round(
                    (1.0 / (self._rrf_k + dense_pos[cid]) if cid in dense_pos else 0.0)
                    + (1.0 / (self._rrf_k + bm25_pos[cid]) if cid in bm25_pos else 0.0),
                    6,
                )
                for cid in all_ids
            }
            ordered_ids = sorted(
                scores,
                key=lambda cid: (-scores[cid], dense_pos.get(cid, 10_000)),
            )[:top_k]

        records = self._load_records(tenant_id=tenant_id, chunk_ids=ordered_ids)
        return [
            SearchHit(
                chunk=records[cid],
                score=scores[cid],
                dense_rank=dense_pos.get(cid),
                bm25_rank=bm25_pos.get(cid),
            )
            for cid in ordered_ids
        ]

    def _tenant_matrix(self, tenant_id: str) -> tuple[list[str], np.ndarray]:
        cached = self._matrix_cache.get(tenant_id)
        if cached is not None:
            return cached
        rows = self._conn.execute(
            "SELECT chunk_id, embedding_json FROM chunks WHERE tenant_id = ? ORDER BY chunk_id",
            (tenant_id,),
        ).fetchall()
        ids = [str(r["chunk_id"]) for r in rows]
        mat = (
            np.asarray([json.loads(str(r["embedding_json"])) for r in rows], dtype=np.float64)
            if rows
            else np.empty((0, 0))
        )
        self._matrix_cache[tenant_id] = (ids, mat)
        return ids, mat

    def _dense_rank(
        self,
        *,
        tenant_id: str,
        query_vector: list[float] | np.ndarray,
    ) -> list[tuple[str, float]]:
        ids, mat = self._tenant_matrix(tenant_id)
        if not ids:
            return []
        q_norm = l2_normalize(np.asarray(query_vector, dtype=np.float64))
        scores = mat @ q_norm
        depth = min(self._depth, len(ids))
        if depth < len(ids):
            top = np.argpartition(-scores, depth - 1)[:depth]
        else:
            top = np.arange(len(ids))
        order = top[np.argsort(-scores[top], kind="stable")]
        return [(ids[int(i)], float(scores[int(i)])) for i in order]

    def _load_records(self, *, tenant_id: str, chunk_ids: list[str]) -> dict[str, ChunkRecord]:
        """Materialise only the final top-k chunks (tenant re-checked in SQL)."""
        if not chunk_ids:
            return {}
        placeholders = ",".join("?" * len(chunk_ids))
        rows = self._conn.execute(
            f"SELECT chunk_id, tenant_id, doc_id, title, text FROM chunks "
            f"WHERE tenant_id = ? AND chunk_id IN ({placeholders})",
            (tenant_id, *chunk_ids),
        ).fetchall()
        return {
            str(r["chunk_id"]): ChunkRecord(
                chunk_id=str(r["chunk_id"]),
                tenant_id=str(r["tenant_id"]),
                doc_id=str(r["doc_id"]),
                title=str(r["title"]),
                text=str(r["text"]),
            )
            for r in rows
        }

    def _bm25_rank(self, *, tenant_id: str, query_text: str) -> list[str]:
        fts_query = sanitize_fts5_query(query_text)
        if not fts_query:
            return []
        rows = self._conn.execute(
            """
            SELECT chunk_id
            FROM chunks_fts
            WHERE chunks_fts MATCH ? AND tenant_id = ?
            ORDER BY bm25(chunks_fts)
            LIMIT ?
            """,
            (fts_query, tenant_id, self._depth),
        ).fetchall()
        return [str(row["chunk_id"]) for row in rows]

    def save_run(self, state: AgentRunState) -> None:
        """Persist or update an AgentRunState snapshot."""
        with self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO agent_runs (run_id, tenant_id, status, state_json)
                VALUES (?, ?, ?, ?)
                """,
                (state.run_id, state.tenant_id, state.status, state.model_dump_json()),
            )

    def get_run(self, run_id: str) -> AgentRunState | None:
        """Load a persisted AgentRunState by ``run_id``."""
        row = self._conn.execute(
            "SELECT state_json FROM agent_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        if row is None:
            return None
        return AgentRunState.model_validate_json(str(row["state_json"]))

    def list_pending_runs(self, *, tenant_id: str) -> list[AgentRunState]:
        """List runs awaiting approval for exactly one tenant (no unscoped listing)."""
        rows = self._conn.execute(
            """
            SELECT state_json FROM agent_runs
            WHERE status = 'PENDING_APPROVAL' AND tenant_id = ?
            """,
            (tenant_id,),
        ).fetchall()
        return [AgentRunState.model_validate_json(str(r["state_json"])) for r in rows]
