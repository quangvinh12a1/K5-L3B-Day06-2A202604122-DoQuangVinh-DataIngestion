"""Lưu và truy xuất vector bằng Chroma PersistentClient (lưu bền vững trên đĩa), metric cosine.

Mỗi chiến lược chunk có một collection riêng. Cấu hình C dùng lại collection của B
và chỉ thêm `where` filter, nên B–C chỉ khác đúng một yếu tố là lọc metadata.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import chromadb

from .models import Chunk


class ChromaStore:
    def __init__(self, path: str | Path, dimensions: int, model_name: str) -> None:
        self.path = str(path)
        self.client = chromadb.PersistentClient(path=self.path)
        self.dimensions = dimensions
        self.model_name = model_name

    def collection(self, name: str):
        return self.client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine", "embedding_model": self.model_name,
                      "dimensions": self.dimensions},
        )

    def upsert(self, name: str, chunks: list[Chunk], vectors: list[list[float]]) -> dict[str, int]:
        """Upsert theo chunk_id ổn định; xóa chunk cũ không còn trong lần nạp này."""
        if len(chunks) != len(vectors):
            raise ValueError("Số chunk và số vector khác nhau")
        if any(len(v) != self.dimensions for v in vectors):
            raise ValueError("Sai số chiều vector")
        ids = [c.chunk_id for c in chunks]
        if len(set(ids)) != len(ids):
            raise ValueError("chunk_id bị trùng")
        col = self.collection(name)
        before = col.count()
        existing = set(col.get(include=[])["ids"])
        stale = sorted(existing - set(ids))
        if stale:
            col.delete(ids=stale)
        batch = 1000
        for i in range(0, len(chunks), batch):
            part = chunks[i:i + batch]
            col.upsert(ids=ids[i:i + batch], embeddings=vectors[i:i + batch],
                       documents=[c.text for c in part], metadatas=[c.flat_metadata() for c in part])
        return {"before": before, "after": col.count(), "stale_deleted": len(stale),
                "new_ids": len(set(ids) - existing)}

    def search(self, name: str, query_vector: list[float], top_k: int = 3,
               filters: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        col = self.collection(name)
        where = None
        if filters:
            clauses = [{k: {"$eq": v}} for k, v in filters.items()]
            where = clauses[0] if len(clauses) == 1 else {"$and": clauses}
        res = col.query(query_embeddings=[query_vector], n_results=top_k, where=where,
                        include=["documents", "metadatas", "distances"])
        hits = []
        for rank, (cid, doc, meta, dist) in enumerate(zip(res["ids"][0], res["documents"][0],
                                                          res["metadatas"][0], res["distances"][0]), 1):
            hits.append({"rank": rank, "chunk_id": cid, "score": round(1 - dist, 6),
                         "distance": round(dist, 6), "text": doc, "metadata": meta})
        return hits
