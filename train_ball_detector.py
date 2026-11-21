"""Fine-tune an optional ball detector only on a complete held-out match split."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def validate_dataset(dataset_yaml: Path) -> dict[str, Any]:
    if not dataset_yaml.is_file():
        raise FileNotFoundError(f"Dataset YAML not found: {dataset_yaml}")
    manifest_path = dataset_yaml.parent / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Dataset manifest not found: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("task") != "volleyball_ball_detection":
        raise ValueError("Manifest is not a volleyball ball-detection dataset.")
    counts = manifest.get("counts")
    samples = manifest.get("samples")
    if not isinstance(counts, dict) or not isinstance(samples, list):
        raise ValueError("Dataset manifest is incomplete.")
    train_ids = {sample["match_id"] for sample in samples if sample.get("image", "").startswith("images/train/")}
    test_ids = {sample["match_id"] for sample in samples if sample.get("image", "").startswith("images/test/")}
    if not train_ids or not test_ids:
        raise ValueError("Training and held-out test matches are both required.")
    overlap = train_ids & test_ids
    if overlap:
        raise ValueError(
            "Training and held-out test matches must be disjoint; "
            f"these matches overlap: {sorted(overlap)}"
        )
    if counts.get("train", 0) < 20:
        raise ValueError("At least 20 labeled training samples are required.")
    if counts.get("test", 0) < 10:
        raise ValueError("At least 10 held-out test samples are required.")
    return {
        "train_match_ids": sorted(train_ids),
        "test_match_ids": sorted(test_ids),
        "counts": counts,
    }


def train_ball_detector(
    dataset_yaml: Path,
    output: Path,
    epochs: int = 100,
    imgsz: int = 960,
    batch: int = 8,
    device: str = "cpu",
    base_model: str = "yolo11n.pt",
) -> dict[str, Any]:
    if not 1 <= epochs <= 1000:
        raise ValueError("Epochs must be between 1 and 1000.")
    if imgsz < 320 or imgsz > 1920:
        raise ValueError("Image size must be between 320 and 1920.")
    if batch < 1:
        raise ValueError("Batch size must be positive.")
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    dataset = validate_dataset(dataset_yaml)
    try:
        from ultralytics import YOLO
    except ModuleNotFoundError as error:
        raise ValueError(
            "Ultralytics is not installed. Install requirements-video.txt, "
            "then provide a valid held-out ball dataset."
        ) from error

    output.mkdir(parents=True)
    model = YOLO(base_model)
    results = model.train(
        data=str(dataset_yaml.resolve()),
        epochs=epochs,
        imgsz=imgsz,
        batch=batch,
        device=device,
        project=str(output.parent),
        name=output.name,
        exist_ok=False,
    )
    best = output / "weights" / "best.pt"
    report = {
        "version": 1,
        "task": "volleyball_ball_detection",
        "dataset_yaml": str(dataset_yaml.resolve()),
        "dataset": dataset,
        "base_model": base_model,
        "epochs": epochs,
        "imgsz": imgsz,
        "batch": batch,
        "device": device,
        "output": str(output),
        "best_weights": str(best) if best.is_file() else None,
        "results": results if isinstance(results, (dict, str, int, float)) else str(results),
    }
    (output / "training.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_yaml", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--imgsz", type=int, default=960)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--base-model", default="yolo11n.pt")
    args = parser.parse_args()
    try:
        report = train_ball_detector(
            args.dataset_yaml,
            args.output,
            args.epochs,
            args.imgsz,
            args.batch,
            args.device,
            args.base_model,
        )
        print(json.dumps(report, indent=2))
        return 0
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"Ball detector training failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
