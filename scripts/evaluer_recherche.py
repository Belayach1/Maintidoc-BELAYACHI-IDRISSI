#!/usr/bin/env python3
"""Evaluate MaintiDoc text-only and fused text+image retrieval.

Expected-elements syntax in questions_test.csv:
  document_id:PAGE  -> a result for this document and page
  document_id:photo -> an original-photo result for this document
Multiple alternatives are separated with semicolons.

Run inside the app container from /app:
  python scripts/evaluer_recherche.py
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.acces.permissions import get_user_context  # noqa: E402
from src.recherche.multimodal_search import MultimodalSearch  # noqa: E402

QUESTIONS_PATH = PROJECT_ROOT / "eval" / "questions_test.csv"
RESULTS_PATH = PROJECT_ROOT / "eval" / "resultats_evaluation.csv"
METRICS_PATH = PROJECT_ROOT / "eval" / "metriques.json"
CORRECTED_RESULTS_PATH = PROJECT_ROOT / "eval" / "resultats_evaluation_corriges.csv"
CORRECTED_METRICS_PATH = PROJECT_ROOT / "eval" / "metriques_corrigees.json"


@dataclass(frozen=True)
class ExpectedElement:
    document_id: str
    page: int | None = None
    is_photo: bool = False

    @classmethod
    def parse(cls, value: str) -> "ExpectedElement":
        document_id, separator, target = value.strip().rpartition(":")
        if not separator or not document_id.strip() or not target.strip():
            raise ValueError(f"Expected element must be document_id:page or document_id:photo: {value!r}")
        if target.strip().lower() == "photo":
            return cls(document_id=document_id.strip(), is_photo=True)
        try:
            page = int(target)
        except ValueError as exc:
            raise ValueError(f"Invalid expected page in {value!r}") from exc
        if page < 1:
            raise ValueError(f"Expected page must be >= 1 in {value!r}")
        return cls(document_id=document_id.strip(), page=page)

    def label(self) -> str:
        return f"{self.document_id}:{'photo' if self.is_photo else self.page}"


def parse_expected(raw: str) -> list[ExpectedElement]:
    items = [ExpectedElement.parse(part) for part in (raw or "").split(";") if part.strip()]
    if not items:
        raise ValueError("elements_attendus must contain at least one expected element")
    return items


def result_matches(result: dict[str, Any], expected: ExpectedElement) -> bool:
    payload = result.get("payload") or {}
    if not isinstance(payload, dict) or payload.get("document_id") != expected.document_id:
        return False
    if expected.is_photo:
        return payload.get("record_type") == "original_photo" or payload.get("type_document") == "photo"
    try:
        return int(payload.get("page")) == expected.page
    except (TypeError, ValueError):
        return False


def first_relevant_rank(results: list[dict[str, Any]], expected: list[ExpectedElement], cutoff: int) -> int | None:
    for rank, result in enumerate(results[:cutoff], start=1):
        if any(result_matches(result, item) for item in expected):
            return rank
    return None


def technical_expected(expected: list[ExpectedElement]) -> list[ExpectedElement]:
    """Return answer targets, excluding query photos from evaluation targets."""
    return [item for item in expected if not item.is_photo]


def matched_expected_count(
    results: list[dict[str, Any]], expected: list[ExpectedElement], cutoff: int
) -> int:
    """Count distinct technical targets present in the first *cutoff* results."""
    return sum(
        any(result_matches(result, item) for result in results[:cutoff])
        for item in technical_expected(expected)
    )


def strict_success(
    results: list[dict[str, Any]], expected: list[ExpectedElement], cutoff: int
) -> bool:
    """A question succeeds only when every technical target is retrieved."""
    targets = technical_expected(expected)
    return bool(targets) and matched_expected_count(results, targets, cutoff) == len(targets)


def first_relevant_technical_rank(
    results: list[dict[str, Any]], expected: list[ExpectedElement], cutoff: int
) -> int | None:
    """Find the first relevant technical result; query-photo hits never count."""
    return first_relevant_rank(results, technical_expected(expected), cutoff)


def normalize_result(result: dict[str, Any], rank: int) -> dict[str, Any]:
    payload = result.get("payload") or {}
    return {
        "rank": rank,
        "document_id": payload.get("document_id"),
        "titre": payload.get("titre"),
        "page": payload.get("page"),
        "type_element": payload.get("type_element"),
        "record_type": payload.get("record_type"),
        "element_id": payload.get("element_id"),
        "collection": result.get("collection"),
        "point_id": result.get("point_id"),
        "rrf_score": result.get("rrf_score"),
        "vector_scores": result.get("vector_scores", {}),
        "sources": result.get("sources", []),
    }


def load_questions(path: Path) -> list[dict[str, str]]:
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(f"Evaluation CSV absent ou vide : {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"question_id", "question", "photo", "utilisateur", "elements_attendus", "type_question"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Missing columns in {path}: {', '.join(sorted(missing))}")
        rows = list(reader)
    if len(rows) != 20:
        raise ValueError(f"The L2 evaluation set must contain exactly 20 questions; found {len(rows)}")
    ids = [row["question_id"].strip() for row in rows]
    if len(set(ids)) != len(ids):
        raise ValueError("question_id values must be unique")
    return rows


def validate_question(row: dict[str, str]) -> tuple[list[ExpectedElement], list[str], str | None]:
    expected = parse_expected(row["elements_attendus"])
    user = get_user_context(row["utilisateur"].strip())
    photo_value = (row.get("photo") or "").strip()
    photo_path: str | None = None
    if photo_value:
        candidate = (PROJECT_ROOT / photo_value).resolve()
        corpus_root = (PROJECT_ROOT / "corpus").resolve()
        if corpus_root not in candidate.parents:
            raise ValueError(f"Photo path must remain inside corpus/: {photo_value}")
        if not candidate.is_file() or candidate.stat().st_size == 0:
            raise FileNotFoundError(f"Photo de test introuvable ou vide : {candidate}")
        photo_path = str(candidate)
    return expected, sorted(user.groups), photo_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare text-only and multimodal retrieval on the 20-question L2 set")
    parser.add_argument("--questions", type=Path, default=QUESTIONS_PATH)
    parser.add_argument(
        "--results", type=Path, default=CORRECTED_RESULTS_PATH,
        help="Corrected output CSV; the original raw CSV is never overwritten by default",
    )
    parser.add_argument(
        "--metrics", type=Path, default=CORRECTED_METRICS_PATH,
        help="Corrected metrics JSON; the original raw metrics are never overwritten by default",
    )
    parser.add_argument("--limit", type=int, default=10, help="Retrieve up to 10 results to calculate MRR@10")
    parser.add_argument("--dry-run", action="store_true", help="Validate questions, accounts and photo files without loading embedding models")
    args = parser.parse_args()
    if not 5 <= args.limit <= 10:
        parser.error("--limit must be between 5 and 10")

    questions = load_questions(args.questions)
    prepared: list[tuple[dict[str, str], list[ExpectedElement], list[str], str | None]] = []
    photo_count = 0
    ambiguous_count = 0
    for row in questions:
        expected, groups, photo_path = validate_question(row)
        prepared.append((row, expected, groups, photo_path))
        photo_count += bool(photo_path)
        ambiguous_count += row["type_question"].strip().lower() in {"ambigu", "contradictoire"}
    if photo_count < 5:
        raise ValueError(f"At least 5 photo questions are required; found {photo_count}")
    if ambiguous_count < 3:
        raise ValueError(f"At least 3 ambiguous/contradictory questions are required; found {ambiguous_count}")

    print(f"Validated {len(prepared)} questions; photos={photo_count}; ambiguous/contradictory={ambiguous_count}")
    if args.dry_run:
        print("Dry run complete. No models loaded and no result files written.")
        return 0

    engine = MultimodalSearch()
    output_rows: list[dict[str, Any]] = []
    measurements: dict[str, list[dict[str, Any]]] = {"text-only": [], "multimodal": []}
    total = len(prepared) * 2
    run_index = 0

    for row, expected, groups, photo_path in prepared:
        question = row["question"].strip()
        for mode in ("text-only", "multimodal"):
            run_index += 1
            started = time.perf_counter()
            if mode == "text-only":
                found = engine.search_text_only(question, allowed_groups=groups, limit=args.limit)
            else:
                found = engine.search_multimodal(
                    question or None,
                    image_path=photo_path,
                    allowed_groups=groups,
                    limit=args.limit,
                )
            elapsed = time.perf_counter() - started
            if not isinstance(found, list):
                raise TypeError(f"{mode} returned {type(found).__name__}, expected list")
            normalized = [normalize_result(item, index) for index, item in enumerate(found, start=1)]
            # Keep the source payload transiently for strict matching; do not serialize internal paths.
            technical_targets = technical_expected(expected)
            matched_at_5 = matched_expected_count(found, technical_targets, 5)
            matched_at_10 = matched_expected_count(found, technical_targets, 10)
            strict_at_5 = strict_success(found, technical_targets, 5)
            strict_at_10 = strict_success(found, technical_targets, 10)
            rank5 = first_relevant_technical_rank(found, technical_targets, 5)
            rank10 = first_relevant_technical_rank(found, technical_targets, 10)
            reciprocal = 1.0 / rank10 if rank10 else 0.0
            expected_labels = [item.label() for item in expected]
            technical_labels = [item.label() for item in technical_targets]
            output_rows.append({
                "question_id": row["question_id"],
                "mode": mode,
                "utilisateur": row["utilisateur"],
                "groupes_autorises": ";".join(groups),
                "type_question": row["type_question"],
                "elements_attendus": ";".join(expected_labels),
                "cibles_techniques": ";".join(technical_labels),
                "photo": row.get("photo", ""),
                "matched_targets_at_5": matched_at_5,
                "matched_targets_at_10": matched_at_10,
                "strict_success_at_5": int(strict_at_5),
                "strict_success_at_10": int(strict_at_10),
                "premier_bon_rang_at_10": rank10 or "",
                "reciprocal_rank_at_10": round(reciprocal, 6),
                "temps_secondes": round(elapsed, 3),
                "top_results_json": json.dumps(normalized, ensure_ascii=False),
            })
            measurements[mode].append({
                "question_id": row["question_id"],
                "technical_target_count": len(technical_targets),
                "matched_targets_at_5": matched_at_5,
                "strict_success_at_5": int(strict_at_5),
                "strict_success_at_10": int(strict_at_10),
                "reciprocal_rank_at_10": reciprocal,
                "latency_seconds": elapsed,
            })
            print(f"[{run_index}/{total}] {row['question_id']} {mode}: strict@5={int(strict_at_5)} strict@10={int(strict_at_10)} MRR contribution={reciprocal:.3f} ({elapsed:.2f}s)")

    args.results.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "question_id", "mode", "utilisateur", "groupes_autorises", "type_question",
        "elements_attendus", "cibles_techniques", "photo", "matched_targets_at_5",
        "matched_targets_at_10", "strict_success_at_5", "strict_success_at_10",
        "premier_bon_rang_at_10",
        "reciprocal_rank_at_10", "temps_secondes", "top_results_json",
    ]
    with args.results.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(output_rows)

    metrics: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "questions": len(prepared),
        "runs": total,
        "photo_questions": photo_count,
        "ambiguous_or_contradictory_questions": ambiguous_count,
        "retrieval_limit": args.limit,
        "definitions": {
            "strict_success_at_5": "Fraction of questions for which every expected technical document/page is among the first five results; query photos are excluded.",
            "strict_success_at_10": "Fraction of questions for which every expected technical document/page is among the first ten results; query photos are excluded.",
            "target_coverage_at_5": "Technical document/page targets retrieved in the first five results divided by all technical targets; query photos are excluded.",
            "mrr_at_10": "Mean reciprocal rank of the first relevant technical document/page among the first ten results; query photos are excluded and misses contribute zero.",
            "timing_note": "Latency is diagnostic only; cold-start and model-loading effects mean these are not final performance timings.",
        },
        "configurations": {},
    }
    for mode, entries in measurements.items():
        metrics["configurations"][mode] = {
            "strict_success_at_5": round(sum(x["strict_success_at_5"] for x in entries) / len(entries), 6),
            "strict_success_at_10": round(sum(x["strict_success_at_10"] for x in entries) / len(entries), 6),
            "target_coverage_at_5": round(
                sum(x["matched_targets_at_5"] for x in entries)
                / sum(x["technical_target_count"] for x in entries), 6
            ),
            "mrr_at_10": round(sum(x["reciprocal_rank_at_10"] for x in entries) / len(entries), 6),
            "mean_latency_seconds": round(statistics.mean(x["latency_seconds"] for x in entries), 3),
            "questions_strict_success_at_5": sum(x["strict_success_at_5"] for x in entries),
            "questions_strict_success_at_10": sum(x["strict_success_at_10"] for x in entries),
        }
    args.metrics.parent.mkdir(parents=True, exist_ok=True)
    args.metrics.write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("\n===== METRICS =====")
    print(json.dumps(metrics["configurations"], indent=2, ensure_ascii=False))
    print(f"\nResults: {args.results}")
    print(f"Metrics: {args.metrics}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
