MaintiDoc L2 ingestion patch
============================

Files in this patch:
- src/ingestion/metadata.py: validates the 20-column CSV inventory and normalizes metadata.
- src/ingestion/chunker.py: page-aware Markdown chunking with separate table chunks.
- src/ingestion/llamaparse_client.py: official LlamaCloud SDK wrapper, page Markdown, item JSON and image downloads.
- scripts/ingest.py: resumable full-corpus ingestion, manifest and JSONL outputs.
- tests/test_ingestion_unit.py: offline unit tests.

Install into the root of the existing MaintiDoc repository, preserving current files.
The patch deliberately does not overwrite requirements.txt or docker-compose.yml.

Run from the repository root:
  docker compose exec app python scripts/ingest.py --corpus corpus/ --dry-run
  docker compose exec app python scripts/ingest.py --corpus corpus/ --tier cost_effective

The normal command processes all PDFs listed in the inventory. LlamaParse may apply
its hosted OCR pipeline to scanned pages. This is separate from the required local
OCR benchmark in the teacher's instructions; that benchmark still has to be done.

Outputs are written under data/processed/:
  llamaparse/<document_id>/document.md
  llamaparse/<document_id>/pages/page-XXXX.md
  llamaparse/<document_id>/items.json
  llamaparse/<document_id>/images/
  chunks/<document_id>.jsonl
  chunks.jsonl
  original_image_assets.jsonl
  parsed_pdf_images.jsonl
  manifest.json
  ingestion_summary.json

The manifest makes successful, unchanged documents resumable. Use --force to reparse.
Keep data/processed and .env out of Git unless project policy explicitly says otherwise.
