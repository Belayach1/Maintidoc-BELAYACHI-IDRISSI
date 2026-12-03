"""Image and text-to-image retrieval in the multilingual CLIP space."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Sequence

from qdrant_client import QdrantClient

from src.indexation.image_embeddings import VisualEmbedder
from src.recherche.common import query_qdrant


class ImageSearch:
    def __init__(
        self,
        *,
        client: Any | None = None,
        embedder: Any | None = None,
        visual_model: str | None = None,
        collection_name: str | None = None,
        qdrant_url: str | None = None,
    ) -> None:
        self.visual_model = visual_model or os.getenv(
            "VISUAL_EMBEDDING_MODEL", "clip_multilingual_v1"
        )
        self.collection_name = collection_name or (
            f"maintidoc_images_{self.visual_model}"
        )
        self.client = client or QdrantClient(
            url=qdrant_url or os.getenv("QDRANT_URL", "http://qdrant:6333"),
            api_key=os.getenv("QDRANT_API_KEY"),
            timeout=60,
        )
        self.embedder = embedder or VisualEmbedder(model_key=self.visual_model)

    def search_by_text(
        self,
        query: str,
        *,
        allowed_groups: Sequence[str],
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        query = str(query).strip()
        if not query:
            raise ValueError("A non-empty text query is required for text-to-image search")
        vector = self.embedder.encode_texts([query])[0].tolist()
        return query_qdrant(
            self.client,
            collection_name=self.collection_name,
            vector=vector,
            allowed_groups=allowed_groups,
            limit=limit,
        )

    def search_by_image(
        self,
        image_path: str | Path,
        *,
        allowed_groups: Sequence[str],
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        path = Path(image_path)
        if not path.is_file() or path.stat().st_size == 0:
            raise FileNotFoundError(f"Query image is missing or empty: {path}")
        vector = self.embedder.encode_images([path])[0].tolist()
        return query_qdrant(
            self.client,
            collection_name=self.collection_name,
            vector=vector,
            allowed_groups=allowed_groups,
            limit=limit,
        )
