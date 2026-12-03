"""Inventory loading and metadata normalization for MaintiDoc."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

REQUIRED_COLUMNS = {
    "document_id",
    "fichier",
    "titre",
    "famille_equipement",
    "equipement_id",
    "type_document",
    "version",
    "format",
    "groupe_acces",
}


def split_semicolon(value: str | None) -> list[str]:
    """Split inventory multi-values such as access groups and equipment IDs."""
    if not value:
        return []
    return [part.strip() for part in value.split(";") if part.strip()]


def normalize_inventory_row(row: dict[str, Any], source_path: Path) -> dict[str, Any]:
    """Convert one CSV row into stable metadata used by ingestion and retrieval."""
    metadata = {str(k): (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
    metadata["equipement_ids"] = split_semicolon(metadata.get("equipement_id"))
    metadata["groupes_acces"] = split_semicolon(metadata.get("groupe_acces"))
    metadata["source_file"] = str(source_path)
    metadata["famille"] = metadata.get("famille_equipement", "")
    metadata["document_id"] = str(metadata.get("document_id", "")).strip()
    return metadata


def load_inventory(inventory_path: Path, corpus_root: Path) -> list[dict[str, Any]]:
    """Load and validate the MaintiDoc inventory against files in the corpus."""
    inventory_path = inventory_path.resolve()
    corpus_root = corpus_root.resolve()
    if not inventory_path.is_file():
        raise FileNotFoundError(f"Inventory not found: {inventory_path}")
    if inventory_path.stat().st_size == 0:
        raise ValueError(f"Inventory is empty: {inventory_path}")

    with inventory_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = set(reader.fieldnames or [])
        missing_columns = sorted(REQUIRED_COLUMNS - columns)
        if missing_columns:
            raise ValueError(f"Inventory is missing required columns: {missing_columns}")
        raw_rows = list(reader)

    if not raw_rows:
        raise ValueError("Inventory contains a header but no data rows")

    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    missing_files: list[str] = []

    for line_number, row in enumerate(raw_rows, start=2):
        record = normalize_inventory_row(row, inventory_path)
        document_id = record["document_id"]
        rel_file = Path(str(record.get("fichier", "")))
        if not document_id:
            raise ValueError(f"Empty document_id at CSV line {line_number}")
        if document_id in seen_ids:
            raise ValueError(f"Duplicate document_id '{document_id}' at CSV line {line_number}")
        seen_ids.add(document_id)
        if rel_file.is_absolute() or ".." in rel_file.parts:
            raise ValueError(f"Unsafe corpus path at CSV line {line_number}: {rel_file}")
        full_path = (corpus_root / rel_file).resolve()
        if not full_path.is_relative_to(corpus_root):
            raise ValueError(f"Path escapes corpus root at CSV line {line_number}: {rel_file}")
        if not full_path.is_file():
            missing_files.append(str(rel_file))
        record["fichier"] = str(rel_file)
        record["absolute_path"] = str(full_path)
        records.append(record)

    if missing_files:
        raise FileNotFoundError(
            "Inventory references missing corpus files:\n- " + "\n- ".join(missing_files)
        )
    return records
