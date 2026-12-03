"""BGE-M3 text retrieval from the MaintiDoc text collection."""
from __future__ import annotations

import os
from typing import Any, Sequence

from qdrant_client import QdrantClient

from src.indexation.text_embeddings import TextEmbedder
from src.recherche.common import query_qdrant


class TextSearch:
    def __init__(
        self,
        *,
        client: Any | None = None,
        embedder: Any | None = None,
        collection_name: str = "maintidoc_text_bge_m3",
        qdrant_url: str | None = None,
    ) -> None:
        self.client = client or QdrantClient(
            url=qdrant_url or os.getenv("QDRANT_URL", "http://qdrant:6333"),
            api_key=os.getenv("QDRANT_API_KEY"),
            timeout=60,
        )
        self.embedder = embedder or TextEmbedder()
        self.collection_name = collection_name

    def search(
        self,
        query: str,
        *,
        allowed_groups: Sequence[str],
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        query = str(query).strip()
        if not query:
            raise ValueError("A non-empty text query is required")
        vector = self.embedder.encode([query])[0].tolist()
        return query_qdrant(
            self.client,
            collection_name=self.collection_name,
            vector=vector,
            allowed_groups=allowed_groups,
            limit=limit,
        )
