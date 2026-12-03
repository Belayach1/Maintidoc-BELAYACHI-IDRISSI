#!/usr/bin/env python3
"""Measure local indexing cost for two multilingual image-text encoders.

Quality is deliberately not fabricated here. Complete the labelled retrieval
set first, then report Recall@5/MRR@10 for both encoders in the final benchmark.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.indexation.image_embeddings import VISUAL_MODELS, VisualEmbedder  # noqa: E402
def read_jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError(path)
    records = []
    with path.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if line.strip():
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid JSON in {path}:{line_number}") from exc
    return records


def peak_rss_mb() -> float:
    # Linux reports ru_maxrss in KiB.
    return float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) / 1024.0


def worker(model_key: str, image_paths: list[str], output: Path, batch_size: int, device: str) -> None:
    before = peak_rss_mb()
    started = time.perf_counter()
    encoder = VisualEmbedder(model_key=model_key, device=device, batch_size=batch_size)
    vectors = encoder.encode_images(image_paths)
    elapsed = time.perf_counter() - started
    result = {
        "model_key": model_key,
        "model": VISUAL_MODELS[model_key]["description"],
        "license": VISUAL_MODELS[model_key]["license"],
        "images": len(image_paths),
        "dimension": int(vectors.shape[1]),
        "elapsed_seconds": round(elapsed, 3),
        "images_per_second": round(len(image_paths) / elapsed, 3) if elapsed else None,
        "peak_rss_mb": round(peak_rss_mb(), 2),
        "rss_before_model_mb": round(before, 2),
        "quality": None,
        "quality_note": "Not measured: requires manually verified image relevance labels in the evaluation set.",
    }
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark two multilingual visual encoders")
    parser.add_argument("--data-dir", default="data/processed")
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--device", default=os.getenv("EMBEDDING_DEVICE", "cpu"))
    parser.add_argument("--models", nargs="+", choices=sorted(VISUAL_MODELS), default=list(VISUAL_MODELS))
    parser.add_argument("--allow-remote-code", action="store_true", help="Required to run Jina CLIP v2 custom model code")
    parser.add_argument("--output", default="eval/benchmark_outils.csv")
    parser.add_argument("--worker-model", choices=sorted(VISUAL_MODELS), help=argparse.SUPPRESS)
    parser.add_argument("--worker-output", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker_model:
        paths = json.loads(Path(args.worker_output + ".inputs.json").read_text(encoding="utf-8"))
        worker(args.worker_model, paths, Path(args.worker_output), args.batch_size, args.device)
        return 0

    data_dir = Path(args.data_dir)
    original = read_jsonl(data_dir / "original_image_assets.jsonl")
    parsed = read_jsonl(data_dir / "parsed_pdf_images.jsonl")
    image_paths = [str(record.get("image_path")) for record in original if record.get("image_path")]
    image_paths.extend(str(record.get("local_path")) for record in parsed if record.get("local_path"))
    image_paths = [path for path in image_paths if Path(path).is_file() and Path(path).stat().st_size > 0]
    if not image_paths:
        raise RuntimeError("No existing image assets found")

    if "jina_clip_v2" in args.models and not args.allow_remote_code:
        parser.error("jina_clip_v2 requires --allow-remote-code because its model card requires custom model code")

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = output_path.parent / ".visual_benchmark_tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    input_path = temp_dir / "image_paths.json"
    input_path.write_text(json.dumps(image_paths), encoding="utf-8")

    rows = []
    script = Path(__file__).resolve()
    for model_key in args.models:
        result_path = temp_dir / f"{model_key}.json"
        worker_args = [
            sys.executable, str(script),
            "--data-dir", str(data_dir),
            "--batch-size", str(args.batch_size),
            "--device", args.device,
            "--worker-model", model_key,
            "--worker-output", str(result_path),
        ]
        # Worker reads the shared image list from <worker-output>.inputs.json.
        result_path.with_suffix(result_path.suffix + ".inputs.json").write_text(
            json.dumps(image_paths), encoding="utf-8"
        )
        started = time.perf_counter()
        subprocess.run(worker_args, check=True)
        result = json.loads(result_path.read_text(encoding="utf-8"))
        result["wall_seconds_including_process_start"] = round(time.perf_counter() - started, 3)
        rows.append(result)
        print(json.dumps(result, ensure_ascii=False))

    fieldnames = [
        "composant", "outil", "qualite", "temps_secondes", "memoire_mb",
        "licence", "decision", "commentaires",
    ]
    existing_rows = []
    if output_path.exists() and output_path.stat().st_size > 0:
        with output_path.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames:
                if list(reader.fieldnames) != fieldnames:
                    raise ValueError(
                        f"{output_path} has columns {reader.fieldnames}; expected {fieldnames}. "
                        "Back up/rename the existing CSV before rerunning."
                    )
                existing_rows = list(reader)

    for result in rows:
        existing_rows.append({
            "composant": "encodeur_texte_image",
            "outil": result["model_key"],
            "qualite": "À mesurer avec le jeu annoté (Recall@5/MRR@10)",
            "temps_secondes": result["elapsed_seconds"],
            "memoire_mb": result["peak_rss_mb"],
            "licence": result["license"],
            "decision": "À évaluer",
            "commentaires": f"{result['images']} images; {result['dimension']} dimensions; {result['images_per_second']} images/s",
        })
    with output_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(existing_rows)

    print(f"Benchmark measurements appended to {output_path}")
    print("Reminder: visual retrieval quality is not measured until expected image/document labels are added.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
