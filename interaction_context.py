"""Heuristic person/floor/net context for explicitly reviewed interaction frames."""

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

from video_annotations import load_annotations, read_frame, video_identity


INTERACTION_TYPES = ("player", "floor", "net", "wall", "ceiling", "unknown")


def normalized_point(value: Any) -> tuple[float, float] | None:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or any(
            not isinstance(part, (int, float))
            or isinstance(part, bool)
            or not math.isfinite(part)
            or not 0 <= part <= 1
            for part in value
        )
    ):
        return None
    return float(value[0]), float(value[1])


def point_in_expanded_box(
    point: tuple[float, float],
    box: list[float],
    padding: float = 0.02,
) -> bool:
    x, y = point
    x1, y1, x2, y2 = box
    return (
        x1 - padding <= x <= x2 + padding
        and y1 - padding <= y <= y2 + padding
    )


def nearest_person_distance(
    point: tuple[float, float],
    person_boxes: list[list[float]],
) -> float:
    if not person_boxes:
        return 1.0
    x, y = point
    distance = 1.0
    for box in person_boxes:
        x1, y1, x2, y2 = box
        dx = max(x1 - x, 0.0, x - x2)
        dy = max(y1 - y, 0.0, y - y2)
        distance = min(distance, math.hypot(dx, dy))
    return distance


def net_distance(
    point: tuple[float, float],
    landmarks: dict[str, Any] | None,
) -> float:
    if not landmarks:
        return 1.0
    left = landmarks.get("net_top_left")
    right = landmarks.get("net_top_right")
    if not isinstance(left, dict) or not isinstance(right, dict):
        return 1.0
    left_point = normalized_point(left.get("point"))
    right_point = normalized_point(right.get("point"))
    if left_point is None or right_point is None:
        return 1.0
    x0, y0 = left_point
    x1, y1 = right_point
    if x1 == x0:
        return 1.0
    x, y = point
    if not x0 - 0.06 <= x <= x1 + 0.06:
        return 1.0
    net_y = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return abs(y - net_y)


def detect_person_boxes(
    frame: Any,
    max_width: int = 960,
) -> list[list[float]]:
    import cv2

    hog_type = getattr(cv2, "HOGDescriptor", None)
    svm_people = getattr(cv2, "HOGDescriptor_getDefaultPeopleDetector", None)
    if hog_type is None or svm_people is None:
        return []
    height, width = frame.shape[:2]
    if width > max_width:
        scale = max_width / width
        detected_frame = cv2.resize(
            frame,
            (max_width, max(1, round(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        scale = 1.0
        detected_frame = frame
    hog = hog_type()
    hog.setSVMDetector(svm_people())
    found, weights = hog.detectMultiScale(
        detected_frame,
        winStride=(8, 8),
        padding=(16, 16),
        scale=1.05,
        finalThreshold=1,
    )
    detected_height, detected_width = detected_frame.shape[:2]
    boxes = []
    for (x, y, box_width, box_height), weight in zip(found, weights, strict=True):
        x1 = x / detected_width
        y1 = y / detected_height
        x2 = (x + box_width) / detected_width
        y2 = (y + box_height) / detected_height
        if x2 > x1 and y2 > y1:
            boxes.append([
                max(0.0, min(1.0, x1)),
                max(0.0, min(1.0, y1)),
                max(0.0, min(1.0, x2)),
                max(0.0, min(1.0, y2)),
            ])
    return boxes


def classify_interaction_context(
    interaction: dict[str, Any],
    identity: dict[str, Any] | None = None,
    landmarks: dict[str, Any] | None = None,
    person_boxes: list[list[float]] | None = None,
) -> dict[str, Any]:
    point = normalized_point(interaction.get("position"))
    boxes = person_boxes or []
    if point is None:
        return {
            "type": "unknown",
            "evidence": "detector",
            "confidence": None,
            "status": "review_required",
            "reason": "No interaction position is available.",
            "person_distance_normalized": None,
            "net_distance_normalized": None,
        }
    person_distance = nearest_person_distance(point, boxes)
    net_distance_value = net_distance(point, landmarks)
    if net_distance_value <= 0.07:
        context_type = "net"
        reason = "The position is close to the annotated net band."
    elif person_distance <= 0.05 or any(
        point_in_expanded_box(point, box, padding=0.03) for box in boxes
    ):
        context_type = "player"
        reason = "The position overlaps or is close to a detected person box."
    else:
        x, y = point
        near_side_floor = y >= 0.62
        context_type = "floor" if near_side_floor else "unknown"
        reason = (
            "The position is in a low-floor image region with no nearby person."
            if context_type == "floor"
            else "There is no nearby player or net evidence."
        )
    return {
        "type": context_type,
        "evidence": "detector",
        "confidence": None,
        "status": "review_required",
        "reason": reason,
        "person_distance_normalized": round(person_distance, 4),
        "net_distance_normalized": round(net_distance_value, 4),
        "person_boxes": boxes,
    }


def add_context_to_interaction(
    interaction: dict[str, Any],
    identity: dict[str, Any],
    landmarks: dict[str, Any] | None,
    person_boxes: list[list[float]] | None,
) -> dict[str, Any]:
    updated = dict(interaction)
    updated["context"] = classify_interaction_context(
        interaction,
        identity=identity,
        landmarks=landmarks,
        person_boxes=person_boxes,
    )
    return updated


def analyze_rally_interactions(
    video: Path,
    annotations: dict[str, Any],
    rally_label: str | None = None,
) -> dict[str, Any]:
    identity = video_identity(video)
    if identity != annotations["video"]:
        raise ValueError("Selected video does not match the annotation identity.")
    rally_annotations = annotations.get("rally_annotations", {})
    if rally_label is not None and rally_label not in rally_annotations:
        raise ValueError(f"Rally {rally_label!r} has no annotation record.")
    labels = ([rally_label] if rally_label is not None
              else sorted(rally_annotations))
    samples = []
    for label in labels:
        rally = rally_annotations[label]
        interactions = rally.get("interactions", [])
        updated_interactions = []
        for interaction in interactions:
            frame = interaction.get("frame")
            if not isinstance(frame, int) or not 0 <= frame < identity["frame_count"]:
                updated_interactions.append(dict(interaction))
                continue
            image = read_frame(video, frame, identity["frame_count"])
            person_boxes = detect_person_boxes(image)
            updated_interactions.append(add_context_to_interaction(
                interaction,
                identity,
                annotations.get("landmarks"),
                person_boxes,
            ))
        samples.append({
            "rally": label,
            "interactions": updated_interactions,
        })
    return {
        "version": 1,
        "video": identity,
        "task": "interaction_context",
        "status": "review_required",
        "confidence": None,
        "rallies": samples,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("--rally", help="Optional rally label, for example 1-00")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.annotations.read_text(encoding="utf-8"))
        identity = video_identity(args.video)
        from video_annotations import validate_annotations

        validate_annotations(data, identity)
        report = analyze_rally_interactions(args.video, data, args.rally)
        rendered = json.dumps(report, indent=2, allow_nan=False)
        if args.output:
            if args.output.exists():
                raise ValueError(f"Output already exists: {args.output}")
            args.output.write_text(rendered, encoding="utf-8")
            print(args.output)
        else:
            print(rendered)
        return 0
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(f"Interaction context failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
