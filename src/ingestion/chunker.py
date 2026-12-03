"""Page-aware Markdown chunking for MaintiDoc.

The default 2,200-character target is a practical initial setting, not a token
count. It is intentionally configurable and should be validated during L2
retrieval evaluation.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Iterable

TABLE_LINE_RE = re.compile(r"^\s*\|.*\|\s*$")
HTML_TABLE_RE = re.compile(r"<table[\s>].*</table>", re.IGNORECASE | re.DOTALL)


def _is_table_block(block: str) -> bool:
    lines = [line for line in block.splitlines() if line.strip()]
    if HTML_TABLE_RE.search(block):
        return True
    pipe_lines = [line for line in lines if TABLE_LINE_RE.match(line)]
    return len(pipe_lines) >= 2 and any(re.search(r"\|\s*:?-{2,}", line) for line in pipe_lines)


def _split_long_block(block: str, max_chars: int) -> list[str]:
    if len(block) <= max_chars:
        return [block]
    sentences = re.split(r"(?<=[.!?])\s+", block)
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if len(sentence) > max_chars:
            if current:
                pieces.append(current)
                current = ""
            for start in range(0, len(sentence), max_chars):
                pieces.append(sentence[start : start + max_chars])
        elif not current:
            current = sentence
        elif len(current) + 1 + len(sentence) <= max_chars:
            current += " " + sentence
        else:
            pieces.append(current)
            current = sentence
    if current:
        pieces.append(current)
    return pieces


def _blocks(markdown: str) -> list[str]:
    # Keep Markdown tables together where possible; blank-line splitting is a
    # robust first pass and avoids merging content across source pages.
    return [part.strip() for part in re.split(r"\n\s*\n", markdown) if part.strip()]


def chunk_page(
    markdown: str,
    base_metadata: dict[str, Any],
    page_number: int,
    max_chars: int = 2200,
    overlap_chars: int = 280,
) -> list[dict[str, Any]]:
    """Produce stable, page-grounded chunks from a single Markdown page."""
    if max_chars < 300:
        raise ValueError("max_chars must be at least 300")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be >= 0 and smaller than max_chars")

    blocks = _blocks(markdown)
    if not blocks:
        return []

    expanded: list[tuple[str, str]] = []
    for block in blocks:
        element_type = "table" if _is_table_block(block) else "text"
        for part in _split_long_block(block, max_chars):
            expanded.append((part, element_type))

    grouped: list[tuple[str, str]] = []
    current_parts: list[str] = []
    current_type = "text"
    current_len = 0
    for part, element_type in expanded:
        extra = len(part) + (2 if current_parts else 0)
        # Keep tables as standalone chunks to preserve their structure.
        if element_type == "table":
            if current_parts:
                grouped.append(("\n\n".join(current_parts), current_type))
                current_parts, current_len = [], 0
            grouped.append((part, "table"))
            continue
        if current_parts and current_len + extra > max_chars:
            grouped.append(("\n\n".join(current_parts), current_type))
            overlap = ""
            if overlap_chars:
                overlap = grouped[-1][0][-overlap_chars:].strip()
            current_parts = [overlap, part] if overlap else [part]
            current_len = sum(len(x) for x in current_parts) + 2 * (len(current_parts) - 1)
            current_type = element_type
        else:
            current_parts.append(part)
            current_len += extra
            if current_type != "table":
                current_type = element_type
    if current_parts:
        grouped.append(("\n\n".join(p for p in current_parts if p), current_type))

    records: list[dict[str, Any]] = []
    for chunk_index, (content, element_type) in enumerate(grouped, start=1):
        if not content.strip():
            continue
        identity = f"{base_metadata.get('document_id')}|{page_number}|{chunk_index}|{content}"
        chunk_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        record = dict(base_metadata)
        record.update(
            {
                "chunk_id": chunk_id,
                "element_id": f"p{page_number:04d}_chunk{chunk_index:03d}",
                "page": page_number,
                "type_element": element_type,
                "contenu": content,
                "chunk_index": chunk_index,
            }
        )
        records.append(record)
    return records


def chunk_pages(
    pages: Iterable[dict[str, Any]],
    base_metadata: dict[str, Any],
    max_chars: int = 2200,
    overlap_chars: int = 280,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for page in pages:
        if not page.get("success", True):
            continue
        chunks.extend(
            chunk_page(
                str(page.get("markdown", "")),
                base_metadata,
                int(page["page_number"]),
                max_chars=max_chars,
                overlap_chars=overlap_chars,
            )
        )
    return chunks
