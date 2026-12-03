"""Orchestrate text-only and multimodal retrieval for MaintiDoc."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from src.recherche.fusion_rrf import reciprocal_rank_fusion
from src.recherche.image_search import ImageSearch
from src.recherche.text_search import TextSearch


class MultimodalSearch:
    def __init__(
        self,
        *,
        text_search: TextSearch | None = None,
        image_search: ImageSearch | None = None,
    ) -> None:
        self.text_search = text_search or TextSearch()
        self.image_search = image_search or ImageSearch()

    def search_text_only(
        self,
        query: str,
        *,
        allowed_groups: Sequence[str],
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Baseline configuration required by the L2 evaluation."""
        results = self.text_search.search(
            query, allowed_groups=allowed_groups, limit=limit
        )
        return reciprocal_rank_fusion([("text", results)], limit=limit)

    def search_multimodal(
        self,
        query: str | None = None,
        *,
        image_path: str | Path | None = None,
        allowed_groups: Sequence[str],
        limit: int = 5,
        include_visual_text_search: bool = True,
        rrf_k: int = 60,
    ) -> list[dict[str, Any]]:
        """Combine BGE text, CLIP text-to-image and optional image-to-image retrieval."""
        clean_query = str(query).strip() if query is not None else ""
        if not clean_query and image_path is None:
            raise ValueError("Provide a text query, an image, or both")
        ranked_lists: list[tuple[str, list[dict[str, Any]]]] = []

        if clean_query:
            ranked_lists.append(
                (
                    "text",
                    self.text_search.search(
                        clean_query, allowed_groups=allowed_groups, limit=limit
                    ),
                )
            )
            if include_visual_text_search:
                ranked_lists.append(
                    (
                        "visual_text",
                        self.image_search.search_by_text(
                            clean_query, allowed_groups=allowed_groups, limit=limit
                        ),
                    )
                )

        if image_path is not None:
            ranked_lists.append(
                (
                    "visual_image",
                    self.image_search.search_by_image(
                        image_path, allowed_groups=allowed_groups, limit=limit
                    ),
                )
            )

        return reciprocal_rank_fusion(ranked_lists, limit=limit, k=rrf_k)
