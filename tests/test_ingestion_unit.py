from pathlib import Path
import csv

from src.ingestion.chunker import chunk_page
from src.ingestion.metadata import split_semicolon, load_inventory


def test_split_semicolon():
    assert split_semicolon("a ; b;; c ") == ["a", "b", "c"]
    assert split_semicolon("") == []


def test_chunk_page_preserves_page_and_metadata():
    metadata = {
        "document_id": "doc-1",
        "groupes_acces": ["techniciens_impression"],
        "famille": "imprimantes",
    }
    chunks = chunk_page("# Heading\n\nParagraph one.\n\nParagraph two.", metadata, page_number=3)
    assert chunks
    assert all(chunk["page"] == 3 for chunk in chunks)
    assert all(chunk["document_id"] == "doc-1" for chunk in chunks)
    assert all(chunk["groupes_acces"] == ["techniciens_impression"] for chunk in chunks)


def test_tables_are_marked_as_table():
    metadata = {"document_id": "doc-2", "groupes_acces": ["responsables"]}
    markdown = "| Code | Signification |\n|---|---|\n| E-01 | Défaut |"
    chunks = chunk_page(markdown, metadata, page_number=1)
    assert len(chunks) == 1
    assert chunks[0]["type_element"] == "table"
