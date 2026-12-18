"""Chunk policy markdown documents with clause metadata and persist to local RAG index (ChromaDB or NumPy TF-IDF)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.config import get_settings

_CLAUSE_HEADING_RE = re.compile(r"^##\s+(Clause\s+[A-Z]?\d+(?:\.\d+)?)\s*:\s*(.+)$", re.MULTILINE)


def _infer_plan_type(filename: str) -> str:
    lower = filename.lower()
    if "health" in lower:
        return "HEALTH"
    if "motor" in lower:
        return "MOTOR"
    if "travel" in lower:
        return "TRAVEL"
    return "ALL"


def parse_policy_chunks(policies_dir: Path | None = None) -> list[dict[str, Any]]:
    """Split policy markdown files into clause-level chunks with structured metadata."""
    target_dir = policies_dir or get_settings().policies_dir
    chunks: list[dict[str, Any]] = []

    for md_file in sorted(target_dir.glob("*.md")):
        content = md_file.read_text(encoding="utf-8")
        plan_type = _infer_plan_type(md_file.name)
        matches = list(_CLAUSE_HEADING_RE.finditer(content))
        if not matches:
            chunks.append(
                {
                    "id": f"{md_file.stem}::full",
                    "clause_id": md_file.stem,
                    "title": md_file.stem.replace("_", " ").title(),
                    "plan_type": plan_type,
                    "source": md_file.name,
                    "text": content.strip(),
                }
            )
            continue

        for idx, match in enumerate(matches):
            start = match.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
            clause_id = match.group(1).strip()
            title = match.group(2).strip()
            body = content[start:end].strip()
            chunks.append(
                {
                    "id": f"{md_file.stem}::{clause_id.replace(' ', '_')}",
                    "clause_id": clause_id,
                    "title": title,
                    "plan_type": plan_type,
                    "source": md_file.name,
                    "text": f"{clause_id}: {title}\n{body}".strip(),
                }
            )

    return chunks


def _try_chroma_ingest(chunks: list[dict[str, Any]], chroma_path: Path) -> bool:
    try:
        import chromadb  # type: ignore
        from chromadb.utils import embedding_functions  # type: ignore
    except ImportError:
        return False

    chroma_path.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_path))
    embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name="all-MiniLM-L6-v2"
    )
    collection = client.get_or_create_collection(
        name="claimdost_policies",
        embedding_function=embed_fn,
    )
    collection.upsert(
        ids=[c["id"] for c in chunks],
        documents=[c["text"] for c in chunks],
        metadatas=[
            {
                "clause_id": c["clause_id"],
                "title": c["title"],
                "plan_type": c["plan_type"],
                "source": c["source"],
            }
            for c in chunks
        ],
    )
    return True


def ingest_policies(
    policies_dir: Path | None = None,
    chroma_path: Path | None = None,
) -> dict[str, Any]:
    """Ingest policy clause chunks into local vector/hybrid index."""
    settings = get_settings()
    target_dir = policies_dir or settings.policies_dir
    index_dir = chroma_path or settings.chroma_path
    index_dir.mkdir(parents=True, exist_ok=True)

    chunks = parse_policy_chunks(target_dir)
    index_file = index_dir / "policy_index.json"
    index_file.write_text(json.dumps(chunks, indent=2), encoding="utf-8")

    used_chroma = _try_chroma_ingest(chunks, index_dir)
    return {
        "chunks_indexed": len(chunks),
        "backend": "chromadb" if used_chroma else "hybrid-tfidf",
        "index_path": str(index_dir),
    }


if __name__ == "__main__":
    summary = ingest_policies()
    print(f"Indexed {summary['chunks_indexed']} policy clauses via {summary['backend']}.")
