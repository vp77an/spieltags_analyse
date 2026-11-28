"""Rank experimental moving-yellow ball candidates against labeled frames."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from evaluate_ball_baseline import color_candidates
from video_annotations import ball_region, load_annotations, read_frame, video_identity


def rank_candidates(current: Any, previous: Any) -> list[dict[str, Any]]:
    import cv2
    import numpy as np

    if current.shape != previous.shape or len(current.shape) != 3 or current.shape[2] != 3:
        raise ValueError("Both frames must have matching color-image dimensions.")
    height, width = current.shape[:2]
    difference = cv2.cvtColor(cv2.absdiff(current, previous), cv2.COLOR_BGR2GRAY)
    candidates = []
    for nx, ny in color_candidates(current, "yellow"):
        x, y = round(nx * width), round(ny * height)
        patch = difference[max(0, y - 5):min(height, y + 6), max(0, x - 5):min(width, x + 6)]
        changed_pixels = int(np.count_nonzero(patch > 25))
        if changed_pixels >= 20:
            candidates.append({"center": [nx, ny], "changed_pixels": changed_pixels})
    return sorted(candidates, key=lambda candidate: -candidate["changed_pixels"])


def summarize_candidates(label: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any]:
    matching = []
    if label["visibility"] == "visible":
        box = ball_region(label)
        if box is not None:
            x1, y1, x2, y2 = box
            matching = [
                index + 1 for index, candidate in enumerate(candidates)
                if x1 <= candidate["center"][0] <= x2
                and y1 <= candidate["center"][1] <= y2
            ]
    return {
        "candidate_count": len(candidates),
        "first_match_rank": matching[0] if matching else None,
        "false_candidates": len(candidates) - min(1, len(matching)),
        "candidates": candidates
    }


def evaluate(video: Path, data: dict[str, Any], split: str, gap: int = 3) -> dict[str, Any]:
    if gap < 1:
        raise ValueError("Frame gap must be positive.")
    labels = data["frames"]
    rally_splits: dict[str, str] = {}
    for label in labels.values():
        if label["split"] == "unassigned":
            continue
        rally = label["rally"].strip()
        if not rally:
            raise ValueError("Every development/test annotation must have a rally label.")
        if rally in rally_splits and rally_splits[rally] != label["split"]:
            raise ValueError(f"Rally {rally!r} occurs in multiple splits.")
        rally_splits[rally] = label["split"]
    selected = sorted((int(i), label) for i, label in labels.items() if label["split"] == split)
    if not selected:
        raise ValueError(f"No annotated frames in split {split!r}.")
    visible = absent = occluded = no_context = hits = top1 = top5 = false = 0
    details = []
    for index, label in selected:
        if label["visibility"] == "occluded":
            occluded += 1
            continue
        if index < gap:
            no_context += 1
            continue
        previous = read_frame(video, index - gap, data["video"]["frame_count"])
        frame = read_frame(video, index, data["video"]["frame_count"])
        candidates = rank_candidates(frame, previous)
        summary = summarize_candidates(label, candidates)
        rank = summary["first_match_rank"]
        if label["visibility"] == "visible":
            visible += 1
            hits += int(rank is not None)
            top1 += int(rank == 1)
            top5 += int(rank is not None and rank <= 5)
        else:
            absent += 1
        false += summary["false_candidates"]
        details.append({"frame": index, "rally": label["rally"],
                        "visibility": label["visibility"], **summary})
    return {
        "method": "yellow_color_plus_frame_difference",
        "warning": "Experimental candidate ranking, not a ball detector or confidence estimate.",
        "split": split, "frame_gap": gap,
        "visible_frames": visible, "absent_frames": absent,
        "occluded_excluded": occluded, "no_previous_frame_excluded": no_context,
        "visible_frames_with_candidate": hits, "visible_frames_top_1": top1,
        "visible_frames_top_5": top5, "false_candidates": false,
        "candidate_precision": hits / (hits + false) if hits + false else None,
        "visible_frame_recall": hits / visible if visible else None,
        "frames": details
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("--split", choices=("development", "test"), default="development")
    parser.add_argument("--gap", type=int, default=3)
    args = parser.parse_args()
    try:
        if not args.annotations.is_file():
            raise FileNotFoundError(f"Annotation file not found: {args.annotations}")
        data = load_annotations(args.annotations, video_identity(args.video))
        print(json.dumps(evaluate(args.video, data, args.split, args.gap), indent=2))
        return 0
    except (OSError, ValueError) as error:
        print(f"Ball candidate experiment failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
