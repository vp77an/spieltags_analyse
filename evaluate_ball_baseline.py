"""Evaluate a simple color-candidate baseline against manually labeled frames."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from video_annotations import ball_region, load_annotations, read_frame, video_identity


def color_candidates(frame: Any, color: str) -> list[tuple[float, float]]:
    import cv2
    import numpy as np

    ranges = {
        "yellow": ((18, 100, 100), (40, 255, 255)),
        "green": ((35, 100, 70), (90, 255, 255))
    }
    if color not in ranges:
        raise ValueError(f"Unknown color profile: {color}")
    lower, upper = ranges[color]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array(lower, dtype=np.uint8), np.array(upper, dtype=np.uint8))
    count, _, stats, centers = cv2.connectedComponentsWithStats(mask, connectivity=8)
    height, width = frame.shape[:2]
    return [
        (float(centers[i][0]) / width, float(centers[i][1]) / height)
        for i in range(1, count) if 3 <= stats[i, cv2.CC_STAT_AREA] <= 900
    ]


def evaluate(video: Path, data: dict[str, Any], split: str, color: str) -> dict[str, Any]:
    rally_splits: dict[str, str] = {}
    for label in data["frames"].values():
        assigned = label["split"]
        if assigned == "unassigned":
            continue
        rally = label["rally"].strip()
        if not rally:
            raise ValueError("Every development/test annotation must have a rally label.")
        if rally in rally_splits and rally_splits[rally] != assigned:
            raise ValueError(f"Rally {rally!r} occurs in multiple splits.")
        rally_splits[rally] = assigned

    selected = [(int(i), label) for i, label in data["frames"].items() if label["split"] == split]
    if not selected:
        raise ValueError(f"No annotated frames in split {split!r}.")
    tp = fp = fn = occluded = visible = absent = 0
    details = []
    for index, label in sorted(selected):
        if label["visibility"] == "occluded":
            occluded += 1
            continue
        candidates = color_candidates(
            read_frame(video, index, data["video"]["frame_count"]), color
        )
        matched = False
        if label["visibility"] == "visible":
            visible += 1
            region = ball_region(
                label,
                data["video"]["width"],
                data["video"]["height"],
            )
            if region is None:
                raise ValueError(f"Visible ball frame {index} has no box or point.")
            x1, y1, x2, y2 = region
            matched = any(x1 <= x <= x2 and y1 <= y <= y2 for x, y in candidates)
            tp += int(matched)
            fn += int(not matched)
        else:
            absent += 1
        false_count = len(candidates) - int(matched)
        fp += false_count
        details.append({"frame": index, "rally": label["rally"], "visibility": label["visibility"],
                        "candidates": len(candidates), "matched": matched, "false_candidates": false_count})
    return {
        "baseline": f"hsv-{color}", "split": split, "visible_frames": visible,
        "absent_frames": absent, "occluded_frames_excluded": occluded,
        "true_positive_frames": tp, "false_negative_frames": fn, "false_candidates": fp,
        "candidate_precision": tp / (tp + fp) if tp + fp else None,
        "visible_frame_recall": tp / (tp + fn) if tp + fn else None,
        "frames": details
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("--split", choices=("development", "test"), default="test")
    parser.add_argument("--color", choices=("yellow", "green"), default="yellow")
    args = parser.parse_args()
    try:
        if not args.annotations.is_file():
            raise FileNotFoundError(f"Annotation file not found: {args.annotations}")
        data = load_annotations(args.annotations, video_identity(args.video))
        print(json.dumps(evaluate(args.video, data, args.split, args.color), indent=2))
        return 0
    except (OSError, ValueError) as error:
        print(f"Ball evaluation error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
