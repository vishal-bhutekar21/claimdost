"""Hybrid semantic + keyword policy clause retriever."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

from src.config import get_settings
from src.rag.ingest import ingest_policies

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _try_chroma_retrieve(
    query: str,
    plan_type: str | None,
    top_k: int,
    chroma_path: Path,
) -> list[dict[str, Any]] | None:
    try:
        import chromadb  # type: ignore
        from chromadb.utils import embedding_functions  # type: ignore
    except ImportError:
        return None

    if not chroma_path.exists():
        return None

    try:
        client = chromadb.PersistentClient(path=str(chroma_path))
        embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
            model_name="all-MiniLM-L6-v2"
        )
        collection = client.get_collection(
            name="claimdost_policies",
            embedding_function=embed_fn,
        )
        where_filter = (
            {"plan_type": {"$in": [plan_type.upper(), "ALL"]}}
            if plan_type and plan_type.upper() in {"HEALTH", "MOTOR", "TRAVEL"}
            else None
        )
        res = collection.query(
            query_texts=[query],
            n_results=top_k,
            where=where_filter,
        )
    except Exception:
        return None

    ids = (res.get("ids") or [[]])[0]
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]

    clauses: list[dict[str, Any]] = []
    for idx, cid in enumerate(ids):
        meta = metas[idx] if idx < len(metas) else {}
        dist = float(dists[idx]) if idx < len(dists) else 1.0
        clauses.append(
            {
                "id": cid,
                "clause_id": meta.get("clause_id", cid),
                "title": meta.get("title", ""),
                "plan_type": meta.get("plan_type", "ALL"),
                "source": meta.get("source", ""),
                "text": docs[idx] if idx < len(docs) else "",
                "score": round(max(0.0, 1.0 - dist), 4),
            }
        )
    return clauses


def _hybrid_tfidf_retrieve(
    query: str,
    plan_type: str | None,
    top_k: int,
    index_dir: Path,
) -> list[dict[str, Any]]:
    index_file = index_dir / "policy_index.json"
    if not index_file.exists():
        ingest_policies(chroma_path=index_dir)

    chunks: list[dict[str, Any]] = json.loads(index_file.read_text(encoding="utf-8"))
    if plan_type and plan_type.upper() in {"HEALTH", "MOTOR", "TRAVEL"}:
        allowed = {plan_type.upper(), "ALL"}
        candidates = [c for c in chunks if c.get("plan_type") in allowed]
    else:
        candidates = chunks

    if not candidates:
        candidates = chunks

    # Compute IDF across candidate clauses
    doc_tokens = [_tokenize(c["text"]) for c in candidates]
    num_docs = len(doc_tokens)
    df: Counter[str] = Counter()
    for tokens in doc_tokens:
        df.update(set(tokens))

    query_tokens = _tokenize(query)
    if not query_tokens:
        return [
            {**c, "score": 0.0} for c in candidates[:top_k]
        ]

    query_tf = Counter(query_tokens)
    query_vec = {
        tok: (1.0 + math.log(cnt)) * (math.log((num_docs + 1) / (df.get(tok, 0) + 1)) + 1.0)
        for tok, cnt in query_tf.items()
    }
    query_norm = math.sqrt(sum(v * v for v in query_vec.values())) or 1.0

    scored: list[tuple[float, dict[str, Any]]] = []
    for chunk, tokens in zip(candidates, doc_tokens):
        tf = Counter(tokens)
        doc_vec = {
            tok: (1.0 + math.log(cnt)) * (math.log((num_docs + 1) / (df.get(tok, 0) + 1)) + 1.0)
            for tok, cnt in tf.items()
        }
        doc_norm = math.sqrt(sum(v * v for v in doc_vec.values())) or 1.0
        dot = sum(query_vec.get(tok, 0.0) * val for tok, val in doc_vec.items())
        cosine = dot / (query_norm * doc_norm)

        # Small keyword overlap boost for exact domain terms (cosmetic, waiting, cataract, windshield, delay)
        overlap = len(set(query_tokens) & set(tokens)) / max(1, len(set(query_tokens)))
        score = round(0.75 * cosine + 0.25 * overlap, 4)
        scored.append((score, {**chunk, "score": score}))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:top_k]]


def retrieve_policy_clauses(
    query: str,
    plan_type: str | None = None,
    top_k: int = 4,
    chroma_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top-k policy clauses relevant to a claim query and plan type."""
    index_dir = chroma_path or get_settings().chroma_path
    chroma_results = _try_chroma_retrieve(query, plan_type, top_k, index_dir)
    if chroma_results is not None:
        return chroma_results
    return _hybrid_tfidf_retrieve(query, plan_type, top_k, index_dir)
