"""LlamaParse v2 client and result persistence for MaintiDoc."""
from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    try:
        return list(value)
    except TypeError:
        return []


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "model_dump"):
        try:
            return _jsonable(value.model_dump(mode="json", exclude_none=True))
        except TypeError:
            return _jsonable(value.model_dump(exclude_none=True))
    if hasattr(value, "dict"):
        return _jsonable(value.dict(exclude_none=True))
    if hasattr(value, "__dict__"):
        return _jsonable({k: v for k, v in vars(value).items() if not k.startswith("_")})
    return str(value)


def _safe_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._")
    return cleaned or "asset.bin"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_jsonable(payload), ensure_ascii=False, indent=2), encoding="utf-8")


def _download(url: str, destination: Path, timeout: int = 60) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "MaintiDoc-L2/0.2"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read()
    if not data:
        raise IOError(f"Downloaded empty asset from {url}")
    destination.write_bytes(data)


class LlamaParseClient:
    """Thin wrapper around the official LlamaCloud Python SDK."""

    def __init__(self, tier: str = "cost_effective", version: str = "latest") -> None:
        allowed = {"fast", "cost_effective", "agentic", "agentic_plus"}
        if tier not in allowed:
            raise ValueError(f"Unsupported LlamaParse tier '{tier}'. Choose from {sorted(allowed)}")
        try:
            from llama_cloud import LlamaCloud
        except ImportError as exc:
            raise RuntimeError(
                "llama-cloud is not installed. Rebuild the app container after updating requirements.txt."
            ) from exc

        self.client = LlamaCloud()  # Reads LLAMA_CLOUD_API_KEY from the environment.
        self.tier = tier
        self.version = version

    def parse_pdf(
        self,
        pdf_path: Path,
        output_dir: Path,
        document_metadata: dict[str, Any],
        download_images: bool = True,
    ) -> dict[str, Any]:
        pdf_path = pdf_path.resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        if not pdf_path.is_file() or pdf_path.suffix.lower() != ".pdf":
            raise FileNotFoundError(f"PDF not found or invalid: {pdf_path}")

        logger.info("Uploading %s to LlamaCloud", pdf_path.name)
        uploaded_file = self.client.files.create(file=pdf_path, purpose="parse")
        file_id = _get(uploaded_file, "id")
        if not file_id:
            raise RuntimeError(f"LlamaCloud did not return a file ID for {pdf_path.name}")

        # 'layout' saves cropped figures/tables; 'embedded' saves original
        # embedded pictures. Page screenshots are omitted to reduce storage.
        output_options = {
            "images_to_save": ["embedded", "layout"],
            "markdown": {"tables": {"output_tables_as_markdown": True}},
        }
        result = self.client.parsing.parse(
            file_id=file_id,
            tier=self.tier,
            version=self.version,
            expand=["markdown", "items", "images_content_metadata"],
            output_options=output_options,
            verbose=False,
        )

        job = _get(result, "job", {})
        job_id = _get(job, "id")
        markdown_container = _get(result, "markdown")
        page_values = _as_list(_get(markdown_container, "pages"))
        if not page_values:
            raise RuntimeError(f"LlamaParse returned no Markdown pages for {pdf_path.name}")

        pages: list[dict[str, Any]] = []
        pages_dir = output_dir / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        combined_parts: list[str] = []
        failed_pages: list[dict[str, Any]] = []
        for page in page_values:
            page_number = int(_get(page, "page_number", len(pages) + 1))
            success = bool(_get(page, "success", True))
            markdown = str(_get(page, "markdown", "") or "") if success else ""
            page_record = {
                "page_number": page_number,
                "success": success,
                "markdown": markdown,
                "error": _get(page, "error") if not success else None,
                "header": _get(page, "header"),
                "footer": _get(page, "footer"),
            }
            pages.append(page_record)
            if success:
                page_file = pages_dir / f"page-{page_number:04d}.md"
                front_matter = (
                    f"<!-- document_id: {document_metadata.get('document_id')} | "
                    f"page: {page_number} -->\n\n"
                )
                page_file.write_text(front_matter + markdown + "\n", encoding="utf-8")
                combined_parts.append(f"\n\n<!-- PAGE {page_number} -->\n\n{markdown}")
            else:
                failed_pages.append({"page_number": page_number, "error": page_record["error"]})

        (output_dir / "document.md").write_text("".join(combined_parts).lstrip() + "\n", encoding="utf-8")
        _write_json(output_dir / "pages.json", pages)

        items_container = _get(result, "items")
        item_pages = _as_list(_get(items_container, "pages"))
        item_page_map: dict[str, int] = {}
        for item_page in item_pages:
            page_number = int(_get(item_page, "page_number", 0) or 0)
            for item in _as_list(_get(item_page, "items")):
                if _get(item, "type") == "image":
                    item_url = str(_get(item, "url", "") or "")
                    if item_url:
                        item_page_map[Path(item_url.split("?")[0]).name] = page_number
        _write_json(output_dir / "items.json", items_container)

        image_container = _get(result, "images_content_metadata")
        image_values = _as_list(_get(image_container, "images"))
        saved_images: list[dict[str, Any]] = []
        images_dir = output_dir / "images"
        for image_meta in image_values:
            filename = _safe_name(str(_get(image_meta, "filename", "asset.bin")))
            image_record = _jsonable(image_meta)
            image_record["filename"] = filename
            image_record["page_number"] = item_page_map.get(filename)
            image_record["local_path"] = None
            url = _get(image_meta, "presigned_url")
            if download_images and url:
                destination = images_dir / filename
                try:
                    _download(str(url), destination)
                    image_record["local_path"] = str(destination)
                except (OSError, urllib.error.URLError) as exc:
                    image_record["download_error"] = str(exc)
                    logger.warning("Could not download parsed image %s: %s", filename, exc)
            saved_images.append(image_record)
        _write_json(output_dir / "images.json", saved_images)

        metadata_payload = {
            **document_metadata,
            "source_pdf": str(pdf_path),
            "llamacloud_file_id": file_id,
            "llamaparse_job_id": job_id,
            "llamaparse_tier": self.tier,
            "llamaparse_version": self.version,
            "page_count_returned": len(pages),
            "successful_pages": sum(1 for p in pages if p["success"]),
            "failed_pages": failed_pages,
            "parsed_images": len(saved_images),
        }
        _write_json(output_dir / "metadata.json", metadata_payload)

        return {
            "file_id": file_id,
            "job_id": job_id,
            "pages": pages,
            "items": _jsonable(items_container),
            "images": saved_images,
            "failed_pages": failed_pages,
            "metadata": metadata_payload,
        }
