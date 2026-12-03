"""Dense multilingual text embeddings using BAAI/bge-m3."""

from __future__ import annotations

import os
from typing import Sequence

import numpy as np


class TextEmbedder:
    """Lazy BGE-M3 encoder. Model weights are loaded only on first use."""

    def __init__(
        self,
        model_name: str | None = None,
        device: str | None = None,
        batch_size: int = 8,
    ) -> None:
        self.model_name = model_name or os.getenv("TEXT_EMBEDDING_MODEL", "BAAI/bge-m3")
        self.device = device or os.getenv("EMBEDDING_DEVICE", "cpu")
        self.batch_size = batch_size
        self._model = None
        self._dimension: int | None = None

    def _load_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:  # pragma: no cover - depends on runtime extras
                raise RuntimeError(
                    "sentence-transformers is missing. Rebuild the app image after "
                    "updating requirements.txt."
                ) from exc

            self._model = SentenceTransformer(self.model_name, device=self.device)
            self._dimension = self._model.get_sentence_embedding_dimension()
            if not self._dimension:
                raise RuntimeError(f"Could not determine embedding dimension for {self.model_name}")
        return self._model

    @property
    def dimension(self) -> int:
        self._load_model()
        assert self._dimension is not None
        return self._dimension

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        """Encode text to normalized float32 dense vectors."""
        clean_texts = [str(text).strip() for text in texts]
        if not clean_texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        if any(not text for text in clean_texts):
            raise ValueError("Text embedding input contains an empty string")

        model = self._load_model()
        vectors = model.encode(
            clean_texts,
            batch_size=self.batch_size,
            show_progress_bar=len(clean_texts) > self.batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
        )
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.ndim == 1:
            vectors = vectors.reshape(1, -1)
        if vectors.shape[0] != len(clean_texts):
            raise RuntimeError("BGE-M3 returned a different number of vectors than input texts")
        if not np.isfinite(vectors).all():
            raise RuntimeError("BGE-M3 returned NaN or infinite values")
        return vectors
