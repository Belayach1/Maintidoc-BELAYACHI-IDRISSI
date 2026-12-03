#!/usr/bin/env python3
"""Full-corpus MaintiDoc ingestion using LlamaParse.

PDF pages become page-grounded Markdown and chunks. Six original photographs
are copied as visual assets for the later CLIP indexing stage. The process is
resumable through manifest.json and SHA-256 input fingerprints.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ingestion.chunker import chunk_pages
from src.ingestion.llamaparse_client import LlamaParseClient
from src.ingestion.metadata import load_inventory

LOG = logging.getLogger("maintidoc.ingest")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    temporary.replace(path)


def read_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": 1, "documents": {}, "updated_at": None}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise RuntimeError(f"Cannot read ingestion manifest {path}: {exc}") from exc


def make_base_metadata(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "document_id": record["document_id"],
        "titre": record.get("titre", ""),
        "version": record.get("version", ""),
        "famille": record.get("famille", ""),
        "equipement_id": record.get("equipement_id", ""),
        "equipement_ids": record.get("equipement_ids", []),
        "type_document": record.get("type_document", ""),
        "groupes_acces": record.get("groupes_acces", []),
        "langue": record.get("langue", "fr"),
        "source_file": record.get("fichier", ""),
        "provenance": record.get("provenance", ""),
        "usage_test": record.get("usage_test", ""),
    }


def copy_original_image(record: dict[str, Any], output_root: Path) -> dict[str, Any]:
    source = Path(record["absolute_path"])
    destination = output_root / "original_images" / f"{record['document_id']}{source.suffix.lower()}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return {
        **make_base_metadata(record),
        "element_id": record["document_id"],
        "type_element": "photo",
        "page": None,
        "image_path": str(destination),
        "original_path": record["fichier"],
        "sha256": sha256_file(source),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest the MaintiDoc corpus with LlamaParse")
    parser.add_argument("--corpus", type=Path, default=ROOT / "corpus")
    parser.add_argument("--inventory", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "processed")
    parser.add_argument(
        "--tier",
        choices=["fast", "cost_effective", "agentic", "agentic_plus"],
        default=os.getenv("LLAMAPARSE_TIER", "cost_effective"),
    )
    parser.add_argument("--force", action="store_true", help="Reparse all PDFs, even if unchanged")
    parser.add_argument("--dry-run", action="store_true", help="Validate inventory without calling LlamaCloud")
    parser.add_argument("--limit", type=int, default=None, help="Optional document limit for debugging only")
    parser.add_argument("--no-download-images", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    corpus_root = args.corpus.resolve()
    inventory_path = args.inventory.resolve() if args.inventory else corpus_root / "inventaire.csv"
    output_root = args.output.resolve()
    records = load_inventory(inventory_path, corpus_root)
    pdf_records = [r for r in records if str(r.get("format", "")).lower().startswith("pdf") or Path(r["fichier"]).suffix.lower() == ".pdf"]
    image_records = [r for r in records if str(r.get("format", "")).lower() == "image" or Path(r["fichier"]).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}]

    LOG.info("Validated inventory: %d records, %d PDFs, %d original photos", len(records), len(pdf_records), len(image_records))
    if args.dry_run:
        for row in pdf_records:
            LOG.info("PDF ready: %s (%s)", row["document_id"], row.get("format"))
        for row in image_records:
            LOG.info("Image ready: %s", row["document_id"])
        LOG.info("Dry run complete. No API calls were made.")
        return 0

    if not os.getenv("LLAMA_CLOUD_API_KEY"):
        LOG.error("LLAMA_CLOUD_API_KEY is not set in the app container environment")
        return 2

    if args.limit is not None:
        if args.limit < 1:
            parser.error("--limit must be >= 1")
        pdf_records = pdf_records[: args.limit]

    output_root.mkdir(parents=True, exist_ok=True)
    manifest_path = output_root / "manifest.json"
    manifest = read_manifest(manifest_path)
    manifest.setdefault("documents", {})
    parser_client = LlamaParseClient(tier=args.tier)
    image_asset_records: list[dict[str, Any]] = []
    all_pdf_image_records: list[dict[str, Any]] = []
    processed_count = 0
    skipped_count = 0
    failed_count = 0
    started = time.time()

    for index, record in enumerate(pdf_records, start=1):
        document_id = record["document_id"]
        source = Path(record["absolute_path"])
        source_hash = sha256_file(source)
        doc_output = output_root / "llamaparse" / document_id
        chunk_file = output_root / "chunks" / f"{document_id}.jsonl"
        previous = manifest["documents"].get(document_id, {})
        cached_ok = (
            not args.force
            and previous.get("status") == "completed"
            and previous.get("sha256") == source_hash
            and (doc_output / "document.md").is_file()
            and chunk_file.is_file()
        )
        if cached_ok:
            LOG.info("[%d/%d] Skipping unchanged document: %s", index, len(pdf_records), document_id)
            skipped_count += 1
            image_manifest = doc_output / "images.json"
            if image_manifest.exists():
                try:
                    all_pdf_image_records.extend(json.loads(image_manifest.read_text(encoding="utf-8")))
                except json.JSONDecodeError:
                    LOG.warning("Could not read saved image manifest for %s", document_id)
            continue

        LOG.info("[%d/%d] Parsing %s", index, len(pdf_records), document_id)
        manifest["documents"][document_id] = {
            "status": "processing",
            "sha256": source_hash,
            "source_file": record["fichier"],
            "started_at_epoch": time.time(),
        }
        write_json(manifest_path, manifest)
        try:
            parsed = parser_client.parse_pdf(
                source,
                doc_output,
                make_base_metadata(record),
                download_images=not args.no_download_images,
            )
            chunks = chunk_pages(parsed["pages"], make_base_metadata(record))
            write_jsonl(chunk_file, chunks)
            all_pdf_image_records.extend(parsed["images"])
            manifest["documents"][document_id] = {
                "status": "completed",
                "sha256": source_hash,
                "source_file": record["fichier"],
                "llamacloud_file_id": parsed["file_id"],
                "llamaparse_job_id": parsed["job_id"],
                "tier": args.tier,
                "page_count": len(parsed["pages"]),
                "successful_pages": sum(1 for p in parsed["pages"] if p["success"]),
                "failed_pages": parsed["failed_pages"],
                "chunk_count": len(chunks),
                "parsed_image_count": len(parsed["images"]),
                "completed_at_epoch": time.time(),
            }
            processed_count += 1
            LOG.info("Completed %s: %d pages, %d chunks, %d image assets", document_id, len(parsed["pages"]), len(chunks), len(parsed["images"]))
        except Exception as exc:  # Keep the full run moving; failures are recorded for retry.
            failed_count += 1
            LOG.exception("Failed to parse %s", document_id)
            manifest["documents"][document_id] = {
                "status": "failed",
                "sha256": source_hash,
                "source_file": record["fichier"],
                "error": f"{type(exc).__name__}: {exc}",
                "failed_at_epoch": time.time(),
            }
        write_json(manifest_path, manifest)

    # Copy all original photos as visual assets for the subsequent CLIP stage.
    for record in image_records:
        try:
            image_asset_records.append(copy_original_image(record, output_root))
        except OSError as exc:
            failed_count += 1
            LOG.exception("Could not copy source image %s: %s", record["document_id"], exc)

    # Rebuild the combined JSONL deterministically from per-document chunk files.
    combined_chunks: list[dict[str, Any]] = []
    chunk_dir = output_root / "chunks"
    for chunk_path in sorted(chunk_dir.glob("*.jsonl")):
        with chunk_path.open("r", encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    combined_chunks.append(json.loads(line))
    write_jsonl(output_root / "chunks.jsonl", combined_chunks)
    write_jsonl(output_root / "original_image_assets.jsonl", image_asset_records)
    write_jsonl(output_root / "parsed_pdf_images.jsonl", all_pdf_image_records)

    manifest["updated_at_epoch"] = time.time()
    manifest["summary"] = {
        "inventory_records": len(records),
        "pdf_records_selected": len(pdf_records),
        "original_images": len(image_records),
        "processed_this_run": processed_count,
        "skipped_unchanged": skipped_count,
        "failed_this_run": failed_count,
        "chunk_count": len(combined_chunks),
        "elapsed_seconds": round(time.time() - started, 2),
    }
    write_json(manifest_path, manifest)
    write_json(output_root / "ingestion_summary.json", manifest["summary"])
    LOG.info("Ingestion summary: %s", json.dumps(manifest["summary"], ensure_ascii=False))
    return 1 if failed_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
