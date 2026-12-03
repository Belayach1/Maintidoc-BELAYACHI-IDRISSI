from src.indexation.qdrant_manager import (
    build_parsed_pdf_image_records,
    derive_document_id,
    infer_page_number,
    metadata_by_document,
    stable_point_id,
    _clean_payload,
)


def test_stable_point_id_is_deterministic():
    assert stable_point_id("collection", "abc") == stable_point_id("collection", "abc")
    assert stable_point_id("collection", "abc") != stable_point_id("collection", "def")


def test_derive_document_id_from_llamaparse_path():
    path = "/app/data/processed/llamaparse/manuel_markjet_450/images/page_8_chart_1.jpg"
    assert derive_document_id(path) == "manuel_markjet_450"


def test_infer_page_from_filename_when_api_page_is_missing():
    assert infer_page_number({"page_number": None, "filename": "page_14_table_2.jpg"}) == 14


def test_parsed_image_inherits_document_access_metadata():
    chunks = [
        {
            "document_id": "manuel_markjet_450",
            "titre": "Manuel MarkJet 450",
            "groupes_acces": ["techniciens_impression", "responsables"],
            "famille": "imprimantes",
        }
    ]
    images = [
        {
            "filename": "page_8_chart_1.jpg",
            "index": 0,
            "local_path": "/app/data/processed/llamaparse/manuel_markjet_450/images/page_8_chart_1.jpg",
            "page_number": None,
            "category": "layout",
            "label": "chart",
        }
    ]
    prepared = build_parsed_pdf_image_records(images, metadata_by_document(chunks))
    assert len(prepared) == 1
    assert prepared[0]["document_id"] == "manuel_markjet_450"
    assert prepared[0]["page"] == 8
    assert "techniciens_impression" in prepared[0]["groupes_acces"]


def test_payload_requires_access_groups():
    try:
        _clean_payload({"document_id": "example"})
    except ValueError as exc:
        assert "groupes_acces" in str(exc)
    else:
        raise AssertionError("Payload without access groups should be rejected")
