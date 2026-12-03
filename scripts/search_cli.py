#!/usr/bin/env python3
"""Developer CLI for testing MaintiDoc text-only and multimodal retrieval."""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.recherche.multimodal_search import MultimodalSearch  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Search MaintiDoc Qdrant indexes")
    parser.add_argument("--query", help="Question in French or English")
    parser.add_argument("--image", help="Optional local image path inside the app container")
    parser.add_argument(
        "--groups", nargs="+", required=True,
        help="Authorized groups; in the API these must come from authenticated identity",
    )
    parser.add_argument("--mode", choices=["text-only", "multimodal"], default="multimodal")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--visual-model", default="clip_multilingual_v1")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.mode == "text-only" and not args.query:
        parser.error("--query is required in text-only mode")
    if args.mode == "multimodal" and not args.query and not args.image:
        parser.error("Provide --query, --image, or both")

    import os
    os.environ["VISUAL_EMBEDDING_MODEL"] = args.visual_model
    service = MultimodalSearch()

    if args.mode == "text-only":
        results = service.search_text_only(
            args.query, allowed_groups=args.groups, limit=args.limit
        )
    else:
        results = service.search_multimodal(
            args.query, image_path=args.image, allowed_groups=args.groups,
            limit=args.limit,
        )

    print(json.dumps(results, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
