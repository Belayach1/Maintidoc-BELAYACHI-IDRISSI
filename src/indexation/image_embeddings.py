"""Multilingual text-image encoders used for MaintiDoc visual retrieval.

Candidates:
- clip_multilingual_v1: Apache-2.0; CLIP ViT-B/32 image tower + multilingual
  DistilBERT text tower aligned to the CLIP image space.
- jina_clip_v2: CC-BY-NC-4.0; multilingual joint text/image encoder.

The license difference must be documented before selecting a production model.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

import numpy as np
from PIL import Image


VISUAL_MODELS = {
    "clip_multilingual_v1": {
        "description": "Multilingual CLIP ViT-B/32 (50+ languages)",
        "license": "Apache-2.0",
        "dimension": 512,
    },
    "jina_clip_v2": {
        "description": "Jina CLIP v2 (89 languages; 512-d Matryoshka output)",
        "license": "CC-BY-NC-4.0",
        "dimension": 512,
    },
}


class VisualEmbedder:
    """Encode images and text in a shared multilingual embedding space."""

    def __init__(
        self,
        model_key: str = "clip_multilingual_v1",
        device: str | None = None,
        batch_size: int = 8,
    ) -> None:
        if model_key not in VISUAL_MODELS:
            raise ValueError(f"Unsupported visual model {model_key!r}; choose {list(VISUAL_MODELS)}")
        self.model_key = model_key
        self.device = device or os.getenv("EMBEDDING_DEVICE", "cpu")
        self.batch_size = batch_size
        self._image_model = None
        self._text_model = None
        self._dimension = VISUAL_MODELS[model_key]["dimension"]

    def _load_models(self) -> None:
        if self._image_model is not None:
            return
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - depends on runtime extras
            raise RuntimeError(
                "sentence-transformers[image] is missing. Rebuild the app image."
            ) from exc

        if self.model_key == "clip_multilingual_v1":
            # The multilingual text tower is explicitly distilled into the
            # original CLIP ViT-B/32 image tower's shared embedding space.
            self._image_model = SentenceTransformer("clip-ViT-B-32", device=self.device)
            self._text_model = SentenceTransformer(
                "sentence-transformers/clip-ViT-B-32-multilingual-v1",
                device=self.device,
            )
        elif self.model_key == "jina_clip_v2":
            self._image_model = SentenceTransformer(
                "jinaai/jina-clip-v2",
                trust_remote_code=True,
                truncate_dim=512,
                device=self.device,
            )
            self._text_model = self._image_model

        image_dim = self._image_model.get_sentence_embedding_dimension()
        text_dim = self._text_model.get_sentence_embedding_dimension()
        if image_dim != text_dim:
            raise RuntimeError(
                f"Visual model text/image dimensions differ: {text_dim} vs {image_dim}"
            )
        self._dimension = int(image_dim)

    @property
    def dimension(self) -> int:
        self._load_models()
        return self._dimension

    @staticmethod
    def _load_rgb_images(paths: Sequence[str | Path]) -> list[Image.Image]:
        images: list[Image.Image] = []
        for raw_path in paths:
            path = Path(raw_path)
            if not path.is_file():
                raise FileNotFoundError(f"Visual asset does not exist: {path}")
            if path.stat().st_size == 0:
                raise ValueError(f"Visual asset is empty: {path}")
            with Image.open(path) as image:
                images.append(image.convert("RGB"))
        return images

    def encode_images(self, paths: Sequence[str | Path]) -> np.ndarray:
        if not paths:
            return np.empty((0, self.dimension), dtype=np.float32)
        self._load_models()
        images = self._load_rgb_images(paths)
        try:
            vectors = self._image_model.encode(
                images,
                batch_size=self.batch_size,
                show_progress_bar=len(images) > self.batch_size,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )
        finally:
            for image in images:
                image.close()
        return self._validate_vectors(vectors, len(paths))

    def encode_texts(self, texts: Sequence[str]) -> np.ndarray:
        clean_texts = [str(text).strip() for text in texts]
        if not clean_texts:
            return np.empty((0, self.dimension), dtype=np.float32)
        if any(not text for text in clean_texts):
            raise ValueError("Visual text embedding input contains an empty string")
        self._load_models()
        vectors = self._text_model.encode(
            clean_texts,
            batch_size=self.batch_size,
            show_progress_bar=len(clean_texts) > self.batch_size,
            convert_to_numpy=True,
            normalize_embeddings=True,
        )
        return self._validate_vectors(vectors, len(clean_texts))

    def _validate_vectors(self, vectors, expected_rows: int) -> np.ndarray:
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.ndim == 1:
            vectors = vectors.reshape(1, -1)
        if vectors.shape[0] != expected_rows:
            raise RuntimeError("Visual encoder returned an unexpected number of vectors")
        if vectors.shape[1] != self._dimension:
            raise RuntimeError(
                f"Visual encoder returned dimension {vectors.shape[1]}, expected {self._dimension}"
            )
        if not np.isfinite(vectors).all():
            raise RuntimeError("Visual encoder returned NaN or infinite values")
        return vectors
