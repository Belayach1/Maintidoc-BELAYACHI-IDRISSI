#!/usr/bin/env python3
"""Create MaintiDoc text and image vector indexes in Qdrant."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.indexation.image_embeddings import VISUAL_MODELS, VisualEmbedder  # noqa: E402
from src.indexation.qdrant_manager import (  # noqa: E402
    QdrantManager,
    build_original_image_records,
    build_parsed_pdf_image_records,
    metadata_by_document,
)
from src.indexation.text_embeddings import TextEmbedder  # noqa: E402

LOG = logging.getLogger("maintidoc.indexer")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"Required JSONL file not found: {path}")
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in {path}:{line_number}: {exc}") from exc
            if not isinstance(item, dict):
                raise ValueError(f"Expected JSON object in {path}:{line_number}")
            records.append(item)
    return records


def image_external_id(record: dict[str, Any]) -> str:
    value = record.get("element_id")
    if value:
        return str(value)
    return f"{record.get('document_id', 'unknown')}:{record.get('filename', record.get('image_path', 'image'))}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Index MaintiDoc text and visual assets in Qdrant")
    parser.add_argument("--data-dir", default="data/processed", help="Directory produced by scripts/ingest.py")
    parser.add_argument("--qdrant-url", default=os.getenv("QDRANT_URL", "http://qdrant:6333"))
    parser.add_argument("--text-collection", default="maintidoc_text_bge_m3")
    parser.add_argument("--visual-model", choices=sorted(VISUAL_MODELS), default=os.getenv("VISUAL_EMBEDDING_MODEL", "clip_multilingual_v1"))
    parser.add_argument("--image-collection", default=None, help="Defaults to maintidoc_images_<visual-model>")
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--upsert-batch-size", type=int, default=64)
    parser.add_argument("--skip-text", action="store_true")
    parser.add_argument("--skip-images", action="store_true")
    parser.add_argument("--recreate", action="store_true", help="DELETE and recreate target collections; destructive")
    parser.add_argument("--device", default=os.getenv("EMBEDDING_DEVICE", "cpu"))
    parser.add_argument("--dry-run", action="store_true", help="Validate input assets without loading embedding models")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    data_dir = Path(args.data_dir)
    text_records = read_jsonl(data_dir / "chunks.jsonl")
    original_image_records = read_jsonl(data_dir / "original_image_assets.jsonl")
    parsed_image_records = read_jsonl(data_dir / "parsed_pdf_images.jsonl")

    document_meta = metadata_by_document(text_records)
    image_records = build_original_image_records(original_image_records)
    image_records.extend(build_parsed_pdf_image_records(parsed_image_records, document_meta))

    existing_images: list[dict[str, Any]] = []
    missing_images: list[str] = []
    for record in image_records:
        image_path = Path(str(record.get("image_path", "")))
        if image_path.is_file() and image_path.stat().st_size > 0:
            existing_images.append(record)
        else:
            missing_images.append(str(image_path))

    LOG.info("Text records: %d", len(text_records))
    LOG.info("Visual records: %d (%d missing files)", len(existing_images), len(missing_images))
    if missing_images:
        for path in missing_images[:20]:
            LOG.warning("Missing visual asset: %s", path)

    if args.dry_run:
        if not args.skip_text:
            invalid_text = [r for r in text_records if not str(r.get("contenu", "")).strip()]
            invalid_access = [r for r in text_records if not r.get("groupes_acces")]
            LOG.info("Text chunks without content: %d", len(invalid_text))
            LOG.info("Text chunks without access groups: %d", len(invalid_access))
        LOG.info("Visual records ready: %d", len(existing_images))
        return 0

    manager = QdrantManager(url=args.qdrant_url, api_key=os.getenv("QDRANT_API_KEY"))
    summary: dict[str, Any] = {
        "text_records": len(text_records),
        "visual_records": len(existing_images),
        "missing_visual_files": missing_images,
        "text_collection": None,
        "image_collection": None,
        "text_indexed": 0,
        "images_indexed": 0,
        "visual_model": args.visual_model,
    }

    if not args.skip_text:
        contents = [str(record.get("contenu", "")).strip() for record in text_records]
        valid_pairs = [(record, content) for record, content in zip(text_records, contents) if content]
        if not valid_pairs:
            raise RuntimeError("No non-empty text chunks found")
        valid_records = [pair[0] for pair in valid_pairs]
        valid_contents = [pair[1] for pair in valid_pairs]
        LOG.info("Loading BGE-M3 and encoding %d text chunks", len(valid_contents))
        text_encoder = TextEmbedder(device=args.device, batch_size=args.batch_size)
        text_vectors = text_encoder.encode(valid_contents)
        manager.ensure_collection(args.text_collection, text_vectors.shape[1], recreate=args.recreate)
        text_ids = [str(r.get("chunk_id") or f"{r.get('document_id')}:{r.get('page')}:{r.get('chunk_index')}") for r in valid_records]
        text_payloads = []
        for record, content in zip(valid_records, valid_contents):
            payload = dict(record)
            payload["record_type"] = "text_chunk"
            payload["contenu"] = content
            payload["embedding_model"] = text_encoder.model_name
            text_payloads.append(payload)
        summary["text_indexed"] = manager.upsert(
            args.text_collection, text_ids, text_vectors, text_payloads, args.upsert_batch_size
        )
        summary["text_collection"] = args.text_collection
        LOG.info("Indexed %d text chunks into %s", summary["text_indexed"], args.text_collection)

    if not args.skip_images:
        if not existing_images:
            raise RuntimeError("No accessible image files found for visual indexing")
        collection = args.image_collection or f"maintidoc_images_{args.visual_model}"
        image_paths = [str(record["image_path"]) for record in existing_images]
        LOG.info("Loading visual model %s and encoding %d images", args.visual_model, len(image_paths))
        visual_encoder = VisualEmbedder(
            model_key=args.visual_model,
            device=args.device,
            batch_size=args.batch_size,
        )
        image_vectors = visual_encoder.encode_images(image_paths)
        manager.ensure_collection(collection, image_vectors.shape[1], recreate=args.recreate)
        image_ids = [image_external_id(record) for record in existing_images]
        image_payloads = []
        for record in existing_images:
            payload = dict(record)
            payload["embedding_model"] = args.visual_model
            image_payloads.append(payload)
        summary["images_indexed"] = manager.upsert(
            collection, image_ids, image_vectors, image_payloads, args.upsert_batch_size
        )
        summary["image_collection"] = collection
        LOG.info("Indexed %d images into %s", summary["images_indexed"], collection)

    summary_path = data_dir / f"indexing_summary_{args.visual_model}.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    LOG.info("Indexing summary saved: %s", summary_path)
    LOG.info("Indexing summary: %s", json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
