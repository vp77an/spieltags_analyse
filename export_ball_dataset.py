"""Export visible and negative ball examples as an Ultralytics-style YOLO dataset."""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from video_annotations import ball_region, load_annotations, read_frame, video_identity


def safe_name(value: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", value.strip())
    return name.strip("-") or "match"


def export_ball_dataset(matches: list[tuple[str, Path, Path]], output: Path) -> dict[str, Any]:
    if not matches:
        raise ValueError("At least one match is required.")
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    for match_id, video, annotations in matches:
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError("Match ID must be a nonempty string.")
        if not video.is_file():
            raise FileNotFoundError(f"Video not found: {video}")
        if not annotations.is_file():
            raise FileNotFoundError(f"Annotations not found: {annotations}")

    output.mkdir(parents=True)
    split_frames: dict[str, list[dict[str, Any]]] = {"train": [], "test": []}
    seen_match_ids: set[str] = set()
    for match_id, video, annotations in matches:
        if match_id in seen_match_ids:
            raise ValueError(f"Duplicate match ID: {match_id}")
        seen_match_ids.add(match_id)
        identity = video_identity(video)
        data = load_annotations(annotations, identity)

        rally_splits: dict[str, str] = {}
        for frame_label in data["frames"].values():
            split = frame_label["split"]
            if split == "unassigned":
                continue
            rally = frame_label["rally"].strip()
            if not rally:
                raise ValueError("Every development/test annotation must have a rally label.")
            if rally in rally_splits and rally_splits[rally] != split:
                raise ValueError(f"Rally {rally!r} occurs in multiple splits.")
            rally_splits[rally] = split

        for frame_text, frame_label in sorted(
            data["frames"].items(), key=lambda item: int(item[0])
        ):
            split = frame_label["split"]
            if split == "unassigned":
                continue
            split_name = "train" if split == "development" else "test"
            frame = int(frame_text)
            visibility = frame_label["visibility"]
            if visibility == "occluded":
                continue
            box = frame_label.get("box")
            point = frame_label.get("point")
            exported_box = box
            if visibility == "visible" and box is None and point is not None:
                exported_box = ball_region(
                    frame_label,
                    identity["width"],
                    identity["height"],
                    point_radius_pixels=12,
                )
            if visibility == "visible" and exported_box is None:
                raise ValueError(
                    f"Visible ball frame {frame} in {match_id} needs a box or point."
                )
            record = {
                "match_id": match_id,
                "video": video.name,
                "frame": frame,
                "rally": frame_label["rally"],
                "visibility": visibility,
                "point_normalized": point,
                "box_normalized": exported_box,
            }
            split_frames[split_name].append(record)

    for split_name in ("train", "test"):
        for directory in ("images", "labels"):
            (output / directory / split_name).mkdir(parents=True)

    manifest: list[dict[str, Any]] = []
    used_names: set[str] = set()
    import cv2

    match_lookup = {match_id: (video, load_annotations(annotations, video_identity(video)))
                    for match_id, video, annotations in matches}
    for split_name, records in split_frames.items():
        for record in records:
            match_id = record["match_id"]
            video, data = match_lookup[match_id]
            frame = record["frame"]
            base = f"{safe_name(match_id)}-{frame:09d}"
            if base in used_names:
                raise ValueError(f"Duplicate exported frame name: {base}")
            used_names.add(base)

            image = read_frame(video, frame, data["video"]["frame_count"])
            image_path = output / "images" / split_name / f"{base}.jpg"
            if not cv2.imwrite(str(image_path), image):
                raise ValueError(f"Could not write image: {image_path}")

            label_path = output / "labels" / split_name / f"{base}.txt"
            if record["visibility"] == "visible":
                x1, y1, x2, y2 = record["box_normalized"]
                center_x = (x1 + x2) / 2
                center_y = (y1 + y2) / 2
                width = x2 - x1
                height = y2 - y1
                label_path.write_text(
                    f"0 {center_x:.9f} {center_y:.9f} {width:.9f} {height:.9f}\n",
                    encoding="utf-8",
                )
            else:
                label_path.write_text("", encoding="utf-8")
            manifest.append({
                **record,
                "image": str(image_path.relative_to(output)),
                "label": str(label_path.relative_to(output)),
            })

    manifest_path = output / "manifest.json"
    manifest_path.write_text(json.dumps({
        "version": 1,
        "task": "volleyball_ball_detection",
        "class_names": ["ball"],
        "matches": [
            {"match_id": match_id, "video": str(video), "annotations": str(annotations)}
            for match_id, video, annotations in matches
        ],
        "counts": {
            split_name: len(records)
            for split_name, records in split_frames.items()
        },
        "samples": manifest,
    }, indent=2, allow_nan=False), encoding="utf-8")

    dataset_path = output / "dataset.yaml"
    dataset_path.write_text(
        "path: " + str(output.resolve()) + "\n"
        "train: images/train\n"
        "val: images/test\n"
        "names:\n"
        "  0: ball\n",
        encoding="utf-8",
    )
    return {
        "version": 1,
        "output": str(output),
        "counts": {
            split_name: len(records)
            for split_name, records in split_frames.items()
        },
        "manifest": str(manifest_path),
        "dataset_yaml": str(dataset_path),
    }


def parse_match_spec(spec: str) -> tuple[str, Path, Path]:
    parts = spec.split("|")
    if len(parts) != 3:
        raise ValueError("Match spec must be MATCH_ID|VIDEO|ANNOTATIONS.")
    match_id, video, annotations = (part.strip() for part in parts)
    if not match_id or not video or not annotations:
        raise ValueError("Match spec must include a match ID, video and annotation path.")
    return match_id, Path(video), Path(annotations)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--match",
        action="append",
        required=True,
        help="Repeatable MATCH_ID|VIDEO|ANNOTATIONS spec",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = export_ball_dataset(
            [parse_match_spec(spec) for spec in args.match],
            args.output,
        )
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Ball dataset export failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
