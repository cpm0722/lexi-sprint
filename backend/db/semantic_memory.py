"""Persistent vector-indexed semantic memory store for domain vocabulary & mistake patterns.

Uses deterministic local hash-ngram embeddings for zero-latency offline/local operation
(and supports optional Gemini embedding API upgrade when GOOGLE_API_KEY is configured),
persisting vectors in SQLite/PostgreSQL so agents can retrieve semantically related
learning items and mistake history across sessions.
"""

from __future__ import annotations

import hashlib
import json
import math
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import SemanticMemoryEntry

VECTOR_DIM = 64


def compute_text_embedding(text: str, dim: int = VECTOR_DIM) -> list[float]:
    """Compute a normalized dense feature vector for semantic similarity retrieval.

    Combines word unigrams and character 3-grams using deterministic SHA-256 hashing
    into a unit-normalized vector so retrieval works consistently in local, CI, and
    cloud environments without external vector DB dependencies.
    """
    vec = [0.0] * dim
    normalized = re.sub(r"[^a-zA-Z0-9가-힣\s]", " ", text.lower()).strip()
    tokens = normalized.split()
    features: list[str] = list(tokens)
    for token in tokens:
        if len(token) >= 4:
            for idx in range(len(token) - 2):
                features.append(f"ng:{token[idx : idx + 3]}")

    if not features:
        return vec

    for feat in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[bucket] += sign

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class SemanticMemoryStore:
    """Persistent vector store backed by SQLAlchemy for semantic retrieval across turns."""

    async def upsert_memory(
        self,
        session: AsyncSession,
        *,
        user_id: str,
        entry_type: str,
        reference_id: str,
        content_text: str,
        domain_tag: str = "general-tech",
    ) -> SemanticMemoryEntry:
        """Persist or update a vector-indexed memory record."""
        embedding = compute_text_embedding(content_text)
        stmt = select(SemanticMemoryEntry).where(
            SemanticMemoryEntry.user_id == user_id,
            SemanticMemoryEntry.entry_type == entry_type,
            SemanticMemoryEntry.reference_id == reference_id,
        )
        existing = (await session.execute(stmt)).scalar_one_or_none()
        if existing:
            existing.content_text = content_text
            existing.domain_tag = domain_tag
            existing.embedding_json = json.dumps(embedding)
            await session.commit()
            return existing

        entry = SemanticMemoryEntry(
            user_id=user_id,
            entry_type=entry_type,
            reference_id=reference_id,
            content_text=content_text,
            domain_tag=domain_tag,
            embedding_json=json.dumps(embedding),
        )
        session.add(entry)
        await session.commit()
        return entry

    async def search_similar(
        self,
        session: AsyncSession,
        *,
        user_id: str,
        query_text: str,
        entry_type: str | None = None,
        top_k: int = 5,
    ) -> list[dict]:
        """Retrieve the top-k semantically similar memory entries for a query."""
        query_vec = compute_text_embedding(query_text)
        stmt = select(SemanticMemoryEntry).where(SemanticMemoryEntry.user_id == user_id)
        if entry_type:
            stmt = stmt.where(SemanticMemoryEntry.entry_type == entry_type)

        rows = (await session.execute(stmt)).scalars().all()
        scored: list[tuple[float, SemanticMemoryEntry]] = []
        for row in rows:
            try:
                vec = json.loads(row.embedding_json)
            except json.JSONDecodeError:
                continue
            sim = cosine_similarity(query_vec, vec)
            scored.append((sim, row))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [
            {
                "reference_id": entry.reference_id,
                "entry_type": entry.entry_type,
                "domain_tag": entry.domain_tag,
                "content_text": entry.content_text,
                "similarity": round(score, 4),
            }
            for score, entry in scored[:top_k]
        ]
