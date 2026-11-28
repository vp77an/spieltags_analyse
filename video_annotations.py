"""Persistence and frame access for the local video annotation tool."""

import hashlib
import json
import math
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any


LANDMARKS = (
    "near_left", "near_right", "far_left", "far_right",
    "net_top_left", "net_top_right", "antenna_top_left", "antenna_top_right"
)
VISIBILITIES = ("visible", "occluded", "absent")
SPLITS = ("unassigned", "development", "test")
SERVICE_SIDES = ("near", "far")
RALLY_OUTCOMES = ("", "ace", "service_error", "neither_ace_nor_service_error", "uncertain")
TRACKING_STATUSES = ("unknown", "partial", "complete")
SERVE_STATUSES = ("unknown", "unverified", "confirmed")
INTERACTION_TYPES = ("player", "floor", "net", "wall", "ceiling", "unknown")
INTERACTION_PHASES = ("serve", "rally", "after_rally", "unknown")
EVIDENCE_TYPES = ("manual", "detector", "inferred")


def video_identity(path: Path) -> dict[str, Any]:
    import cv2

    if not path.is_file():
        raise FileNotFoundError(f"Video not found: {path}")
    size = path.stat().st_size
    digest = hashlib.sha256()
    with path.open("rb") as source:
        digest.update(source.read(1024 * 1024))
        if size > 1024 * 1024:
            source.seek(max(0, size - 1024 * 1024))
            digest.update(source.read(1024 * 1024))
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            raise ValueError(f"Cannot open video: {path}")
        fps = capture.get(cv2.CAP_PROP_FPS)
        frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if not math.isfinite(fps) or fps <= 0 or min(frames, width, height) <= 0:
            raise ValueError("Video metadata is missing or invalid.")
        return {
            "filename": path.name, "size_bytes": size,
            "sample_sha256": digest.hexdigest(), "fps": fps,
            "frame_count": frames, "width": width, "height": height
        }
    finally:
        capture.release()


def new_annotations(identity: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 1,
        "video": identity,
        "landmarks": {},
        "service_regions": {},
        "rally_annotations": {},
        "frames": {},
    }


def _coordinates(value: Any, length: int) -> bool:
    return (
        isinstance(value, list) and len(value) == length
        and all(
            isinstance(v, (int, float)) and not isinstance(v, bool)
            and math.isfinite(v) and 0 <= v <= 1 for v in value
        )
    )


def valid_polygon(points: Any) -> bool:
    if (not isinstance(points, list) or not 3 <= len(points) <= 32
            or any(not _coordinates(point, 2) for point in points)
            or len({tuple(point) for point in points}) != len(points)):
        return False

    def cross(a: list[float], b: list[float], c: list[float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    count = len(points)
    if abs(sum(points[i][0] * points[(i + 1) % count][1]
               - points[(i + 1) % count][0] * points[i][1] for i in range(count))) < 1e-9:
        return False
    for i in range(count):
        a, b = points[i], points[(i + 1) % count]
        for j in range(i + 1, count):
            if j == i + 1 or (i == 0 and j == count - 1):
                continue
            c, d = points[j], points[(j + 1) % count]
            ab_c, ab_d, cd_a, cd_b = cross(a, b, c), cross(a, b, d), cross(c, d, a), cross(c, d, b)
            if ((ab_c * ab_d <= 0 and cd_a * cd_b <= 0)
                    and max(min(a[0], b[0]), min(c[0], d[0])) <= min(max(a[0], b[0]), max(c[0], d[0]))
                    and max(min(a[1], b[1]), min(c[1], d[1])) <= min(max(a[1], b[1]), max(c[1], d[1]))):
                return False
    return True


def region_points(region: dict[str, Any]) -> list[list[float]]:
    if "polygon" in region:
        return region["polygon"]
    x1, y1, x2, y2 = region["box"]
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def region_distance(point: tuple[float, float], polygon: list[list[float]]) -> float:
    x, y = point
    inside = False
    distance = math.inf
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
        distance = min(distance, math.hypot(x - a[0] - t * dx, y - a[1] - t * dy))
        if (a[1] > y) != (b[1] > y) and x < a[0] + (y - a[1]) * dx / dy:
            inside = not inside
    return 0.0 if inside else distance


def ball_region(
    label: dict[str, Any],
    width: int | None = None,
    height: int | None = None,
    point_radius_pixels: float = 12,
) -> list[float] | None:
    """Return a legacy box or a small approximate box around a point label."""
    box = label.get("box")
    if (
        isinstance(box, list)
        and len(box) == 4
        and _coordinates(box, 4)
        and box[0] < box[2]
        and box[1] < box[3]
    ):
        return [float(value) for value in box]
    point = label.get("point")
    if not _coordinates(point, 2):
        return None
    px, py = point
    if width is not None and height is not None:
        rx = point_radius_pixels / width
        ry = point_radius_pixels / height
    else:
        rx = ry = 0.012
    return [
        max(0.0, px - rx),
        max(0.0, py - ry),
        min(1.0, px + rx),
        min(1.0, py + ry),
    ]


def validate_rally_annotations(data: Any, identity: dict[str, Any]) -> None:
    if data is None:
        return
    if not isinstance(data, dict):
        raise ValueError("Rally annotations must be an object.")
    frame_count = identity["frame_count"]
    for rally_label, rally in data.items():
        if not isinstance(rally_label, str) or not rally_label.strip():
            raise ValueError("Invalid rally annotation label.")
        if not isinstance(rally, dict):
            raise ValueError(f"Invalid rally annotation: {rally_label}")
        start_frame = rally.get("start_frame")
        if start_frame is not None and (
            not isinstance(start_frame, int)
            or isinstance(start_frame, bool)
            or not 0 <= start_frame < frame_count
        ):
            raise ValueError(f"Invalid rally start frame: {rally_label}")
        if rally.get("split") not in SPLITS:
            raise ValueError(f"Invalid rally split: {rally_label}")
        if rally.get("outcome") not in RALLY_OUTCOMES:
            raise ValueError(f"Invalid rally outcome: {rally_label}")
        if rally.get("tracking_status") not in TRACKING_STATUSES:
            raise ValueError(f"Invalid rally tracking status: {rally_label}")
        set_number = rally.get("set_number")
        if set_number is not None and (
            not isinstance(set_number, int)
            or isinstance(set_number, bool)
            or set_number < 1
        ):
            raise ValueError(f"Invalid rally set number: {rally_label}")
        if not isinstance(rally.get("serving_team", ""), str):
            raise ValueError(f"Invalid rally serving team: {rally_label}")

        serve = rally.get("serve")
        if not isinstance(serve, dict):
            raise ValueError(f"Invalid rally serve record: {rally_label}")
        if serve.get("status") not in SERVE_STATUSES:
            raise ValueError(f"Invalid rally serve status: {rally_label}")
        confidence = serve.get("confidence")
        if confidence is not None and (
            not isinstance(confidence, (int, float))
            or isinstance(confidence, bool)
            or not math.isfinite(confidence)
            or not 0 <= confidence <= 1
        ):
            raise ValueError(f"Invalid rally serve confidence: {rally_label}")
        interval = serve.get("interval")
        if interval is not None:
            if (
                not isinstance(interval, list)
                or len(interval) != 2
                or any(
                    not isinstance(frame, int)
                    or isinstance(frame, bool)
                    or not 0 <= frame < frame_count
                    for frame in interval
                )
                or interval[0] > interval[1]
            ):
                raise ValueError(f"Invalid rally serve interval: {rally_label}")
        interval_start = serve.get("interval_start_frame")
        if interval_start is not None and (
            not isinstance(interval_start, int)
            or isinstance(interval_start, bool)
            or not 0 <= interval_start < frame_count
        ):
            raise ValueError(f"Invalid rally serve interval start: {rally_label}")
        strike = serve.get("strike_frame")
        if strike is not None and (
            not isinstance(strike, int)
            or isinstance(strike, bool)
            or not 0 <= strike < frame_count
        ):
            raise ValueError(f"Invalid rally serve strike: {rally_label}")
        position = serve.get("position")
        if position is not None and not _coordinates(position, 2):
            raise ValueError(f"Invalid rally serve position: {rally_label}")

        interactions = rally.get("interactions")
        if not isinstance(interactions, list):
            raise ValueError(f"Invalid rally interactions: {rally_label}")
        seen: set[tuple[int, str, str]] = set()
        for interaction in interactions:
            if not isinstance(interaction, dict):
                raise ValueError(f"Invalid rally interaction: {rally_label}")
            frame = interaction.get("frame")
            kind = interaction.get("type")
            phase = interaction.get("phase")
            evidence = interaction.get("evidence")
            confidence = interaction.get("confidence")
            key = (frame, kind, phase) if isinstance(frame, int) else (-1, kind, phase)
            if (
                not isinstance(frame, int)
                or isinstance(frame, bool)
                or not 0 <= frame < frame_count
                or kind not in INTERACTION_TYPES
                or phase not in INTERACTION_PHASES
                or evidence not in EVIDENCE_TYPES
                or key in seen
                or (
                    confidence is not None
                    and (
                        not isinstance(confidence, (int, float))
                        or isinstance(confidence, bool)
                        or not math.isfinite(confidence)
                        or not 0 <= confidence <= 1
                    )
                )
            ):
                raise ValueError(f"Invalid rally interaction: {rally_label}")
            seen.add(key)
            position = interaction.get("position")
            if position is not None and not _coordinates(position, 2):
                raise ValueError(f"Invalid rally interaction position: {rally_label}")
            if "ends_rally" in interaction and not isinstance(interaction["ends_rally"], bool):
                raise ValueError(f"Invalid rally interaction end flag: {rally_label}")
            if not isinstance(interaction.get("note", ""), str):
                raise ValueError(f"Invalid rally interaction note: {rally_label}")


def normalize_rally_assignments(
    data: dict[str, Any],
    identity: dict[str, Any],
    rally_windows: list[dict[str, Any]] | None = None,
    rally_serving_teams: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Normalize frame, serve and interaction labels onto one CSV rally timeline.

    CSV windows are the default. A rally record's explicit start_frame overrides
    the CSV label only until the next CSV rally boundary.
    """
    normalized = deepcopy(data)
    if not rally_windows:
        return normalized

    windows = sorted(
        (
            window
            for window in rally_windows
            if isinstance(window, dict)
            and isinstance(window.get("label"), str)
            and isinstance(window.get("start_frame"), int)
            and isinstance(window.get("end_frame"), int)
        ),
        key=lambda window: (window["start_frame"], window["end_frame"]),
    )
    serving_teams = rally_serving_teams or {}

    explicit_boundaries: list[tuple[int, str]] = []
    source_records = normalized.get("rally_annotations", {})
    if not isinstance(source_records, dict):
        source_records = {}
    for label, rally in source_records.items():
        if not isinstance(rally, dict):
            continue
        start_frame = rally.get("start_frame")
        if (
            isinstance(start_frame, int)
            and not isinstance(start_frame, bool)
            and 0 <= start_frame < identity["frame_count"]
        ):
            explicit_boundaries.append((start_frame, label))
    explicit_boundaries.sort()

    def csv_label_for_frame(frame: int) -> str | None:
        for window in windows:
            if window["start_frame"] <= frame <= window["end_frame"]:
                return window["label"]
        return None

    def label_for_frame(frame: int) -> str | None:
        latest: tuple[int, str] | None = None
        for boundary in explicit_boundaries:
            if boundary[0] <= frame:
                latest = boundary
            else:
                break
        if latest is not None:
            next_csv_start = min(
                (
                    window["start_frame"]
                    for window in windows
                    if window["start_frame"] > latest[0]
                ),
                default=None,
            )
            if next_csv_start is None or frame < next_csv_start:
                return latest[1]
        return csv_label_for_frame(frame)

    def set_and_rally_number(label: str) -> tuple[int | None, int | None]:
        parts = label.split("-", 1)
        if len(parts) != 2:
            return None, None
        try:
            set_number = int(parts[0])
            rally_number = int(parts[1])
        except ValueError:
            return None, None
        return set_number if set_number >= 1 else None, rally_number if rally_number >= 0 else None

    def new_rally_record(
        label: str,
        split: str = "unassigned",
        serving_team: str = "",
    ) -> dict[str, Any]:
        set_number, _ = set_and_rally_number(label)
        return {
            "set_number": set_number,
            "serving_team": serving_team or serving_teams.get(label, ""),
            "start_frame": None,
            "split": split,
            "outcome": "",
            "tracking_status": "unknown",
            "serve": {
                "status": "unknown",
                "interval_start_frame": None,
                "strike_frame": None,
                "position": None,
                "confidence": None,
            },
            "interactions": [],
        }

    merged: dict[str, dict[str, Any]] = {}

    def ensure_record(
        label: str,
        split: str = "unassigned",
        serving_team: str = "",
    ) -> dict[str, Any]:
        if not label:
            raise ValueError("Cannot create a rally annotation without a label.")
        if label not in merged:
            merged[label] = new_rally_record(label, split, serving_team)
        record = merged[label]
        if record["split"] == "unassigned" and split != "unassigned":
            record["split"] = split
        if not record["serving_team"] and serving_team:
            record["serving_team"] = serving_team
        return record

    def merge_tracking_status(current: str, candidate: str) -> str:
        rank = {"unknown": 0, "partial": 1, "complete": 2}
        return candidate if rank.get(candidate, 0) > rank.get(current, 0) else current

    def merge_serve_status(current: str, candidate: str) -> str:
        rank = {"unknown": 0, "unverified": 1, "confirmed": 2}
        return candidate if rank.get(candidate, 0) > rank.get(current, 0) else current

    def merge_serve(target: dict[str, Any], source: dict[str, Any]) -> None:
        source_status = source.get("status", "unknown")
        target["status"] = merge_serve_status(target.get("status", "unknown"), source_status)
        confidence = source.get("confidence")
        if confidence is not None and target.get("confidence") is None:
            target["confidence"] = confidence
        position = source.get("position")
        if position is not None and target.get("position") is None:
            target["position"] = deepcopy(position)

    def evidence_target(label: str, rally: dict[str, Any]) -> str:
        candidates: list[str] = []
        start_frame = rally.get("start_frame")
        if isinstance(start_frame, int) and 0 <= start_frame < identity["frame_count"]:
            candidates.append(label)
        serve = rally.get("serve")
        if isinstance(serve, dict):
            for key in ("interval_start_frame", "strike_frame"):
                frame = serve.get(key)
                if isinstance(frame, int):
                    candidates.append(label_for_frame(frame) or label)
        interactions = rally.get("interactions")
        if isinstance(interactions, list):
            for interaction in interactions:
                if not isinstance(interaction, dict):
                    continue
                frame = interaction.get("frame")
                if isinstance(frame, int):
                    candidates.append(label_for_frame(frame) or label)
        return candidates[0] if candidates else label

    for index, (frame_text, frame_label) in enumerate(
        sorted(normalized.get("frames", {}).items(), key=lambda item: int(item[0]))
    ):
        if not isinstance(frame_label, dict):
            continue
        frame = int(frame_text)
        target = label_for_frame(frame) or frame_label.get("rally")
        if not isinstance(target, str) or not target.strip():
            continue
        frame_label["rally"] = target
        ensure_record(
            target,
            frame_label.get("split", "unassigned"),
            serving_teams.get(target, ""),
        )

    for label, rally in source_records.items():
        if not isinstance(rally, dict):
            continue
        target = evidence_target(label, rally)
        ensure_record(
            target,
            rally.get("split", "unassigned"),
            rally.get("serving_team", ""),
        )
        merged_rally = merged[target]

        outcome = rally.get("outcome", "")
        if outcome:
            current = merged_rally["outcome"]
            if not current:
                merged_rally["outcome"] = outcome
            elif current != outcome:
                merged_rally["outcome"] = "uncertain"

        merged_rally["tracking_status"] = merge_tracking_status(
            merged_rally["tracking_status"],
            rally.get("tracking_status", "unknown"),
        )

        start_frame = rally.get("start_frame")
        if (
            isinstance(start_frame, int)
            and not isinstance(start_frame, bool)
            and 0 <= start_frame < identity["frame_count"]
        ):
            if merged_rally["start_frame"] is None:
                merged_rally["start_frame"] = start_frame

        serve = rally.get("serve")
        if isinstance(serve, dict):
            serve_targets: set[str] = set()
            interval_frame = serve.get("interval_start_frame")
            if isinstance(interval_frame, int):
                interval_target = label_for_frame(interval_frame) or target
                interval_record = ensure_record(
                    interval_target,
                    rally.get("split", "unassigned"),
                    rally.get("serving_team", ""),
                )
                interval_record["serve"]["interval_start_frame"] = interval_frame
                merge_serve(interval_record["serve"], serve)
                serve_targets.add(interval_target)

            strike_frame = serve.get("strike_frame")
            if isinstance(strike_frame, int):
                strike_target = label_for_frame(strike_frame) or target
                strike_record = ensure_record(
                    strike_target,
                    rally.get("split", "unassigned"),
                    rally.get("serving_team", ""),
                )
                strike_record["serve"]["strike_frame"] = strike_frame
                merge_serve(strike_record["serve"], serve)
                serve_targets.add(strike_target)

            for serve_target in serve_targets:
                serve_record = merged[serve_target]
                if serve_record is not merged_rally:
                    merge_serve(serve_record["serve"], serve)

        interactions = rally.get("interactions")
        if isinstance(interactions, list):
            for interaction in interactions:
                if not isinstance(interaction, dict):
                    continue
                frame = interaction.get("frame")
                interaction_target = (
                    label_for_frame(frame)
                    if isinstance(frame, int)
                    else target
                ) or target
                interaction_record = ensure_record(
                    interaction_target,
                    rally.get("split", "unassigned"),
                    rally.get("serving_team", ""),
                )
                copied = deepcopy(interaction)
                if isinstance(frame, int):
                    copied["time_seconds"] = frame / identity["fps"]
                existing = interaction_record["interactions"]
                if not any(
                    item.get("frame") == copied.get("frame")
                    and item.get("type") == copied.get("type")
                    and item.get("phase") == copied.get("phase")
                    for item in existing
                ):
                    existing.append(copied)

    for rally in merged.values():
        rallies = rally["interactions"]
        rallies.sort(key=lambda item: (
            item.get("frame") if isinstance(item.get("frame"), int) else identity["frame_count"],
            item.get("phase", ""),
            item.get("type", ""),
        ))
        for index, interaction in enumerate(rally["interactions"], start=1):
            interaction["index"] = index

    def label_sort_key(item: tuple[str, dict[str, Any]]) -> tuple[int, int]:
        set_number, rally_number = set_and_rally_number(item[0])
        return (
            set_number if set_number is not None else 10**9,
            rally_number if rally_number is not None else 10**9,
        )

    normalized["rally_annotations"] = dict(sorted(merged.items(), key=label_sort_key))
    return normalized


def validate_annotations(data: Any, identity: dict[str, Any]) -> None:
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Unsupported or invalid annotation document version.")
    video = data.get("video")
    if not isinstance(video, dict) or any(
        video.get(key) != identity[key]
        for key in ("size_bytes", "sample_sha256", "fps", "frame_count", "width", "height")
    ):
        raise ValueError("Annotation file does not match the selected video.")
    landmarks = data.get("landmarks")
    if not isinstance(landmarks, dict):
        raise ValueError("Landmarks must be an object.")
    for name, landmark in landmarks.items():
        if (
            name not in LANDMARKS or not isinstance(landmark, dict)
            or not _coordinates(landmark.get("point"), 2)
            or not isinstance(landmark.get("uncertain"), bool)
            or not isinstance(landmark.get("frame"), int)
            or isinstance(landmark.get("frame"), bool)
            or not 0 <= landmark["frame"] < identity["frame_count"]
        ):
            raise ValueError(f"Invalid landmark: {name}")
    regions = data.get("service_regions", {})
    if not isinstance(regions, dict):
        raise ValueError("Service regions must be an object.")
    for side, region in regions.items():
        if (
            side not in SERVICE_SIDES or not isinstance(region, dict)
            or ("polygon" in region) == ("box" in region)
            or ("polygon" in region and not valid_polygon(region["polygon"]))
            or ("box" in region and (
                not _coordinates(region["box"], 4)
                or region["box"][0] >= region["box"][2] or region["box"][1] >= region["box"][3]
            ))
            or not isinstance(region.get("uncertain"), bool)
            or not isinstance(region.get("frame"), int) or isinstance(region.get("frame"), bool)
            or not 0 <= region["frame"] < identity["frame_count"]
        ):
            raise ValueError(f"Invalid service region: {side}")
    if "rally_annotations" in data:
        validate_rally_annotations(data["rally_annotations"], identity)
    frames = data.get("frames")
    if not isinstance(frames, dict):
        raise ValueError("Frames must be an object.")
    for index, annotation in frames.items():
        if (
            not isinstance(index, str) or not index.isascii() or not index.isdigit()
            or str(int(index)) != index or int(index) >= identity["frame_count"]
            or not isinstance(annotation, dict)
        ):
            raise ValueError(f"Invalid frame annotation: {index}")
        visibility = annotation.get("visibility")
        if visibility not in VISIBILITIES or annotation.get("split") not in SPLITS:
            raise ValueError(f"Invalid visibility or split for frame {index}.")
        if not isinstance(annotation.get("rally", ""), str):
            raise ValueError(f"Invalid rally label for frame {index}.")
        box = annotation.get("box")
        point = annotation.get("point")
        if point is not None and not _coordinates(point, 2):
            raise ValueError(f"Invalid ball point for frame {index}.")
        if visibility == "visible":
            valid_box = (
                isinstance(box, list)
                and _coordinates(box, 4)
                and box[0] < box[2]
                and box[1] < box[3]
            )
            valid_point = point is not None
            if box is not None and not valid_box:
                raise ValueError(f"Invalid ball box for frame {index}.")
            if not valid_box and not valid_point:
                raise ValueError(f"Visible frame {index} needs a ball box or point.")
        elif box is not None or point is not None:
            raise ValueError(
                f"Non-visible frame {index} must not have a ball box or point."
            )


def load_annotations(path: Path, identity: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return new_annotations(identity)
    with path.open(encoding="utf-8") as source:
        data = json.load(source)
    validate_annotations(data, identity)
    return data


def save_annotations(path: Path, data: dict[str, Any], identity: dict[str, Any]) -> None:
    validate_annotations(data, identity)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
            prefix=f".{path.name}.", suffix=".tmp"
        ) as output:
            temporary = output.name
            json.dump(data, output, indent=2, allow_nan=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        temporary = None
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary is not None:
            os.unlink(temporary)


def read_frame(video: Path, frame_index: int, frame_count: int) -> Any:
    import cv2

    if not 0 <= frame_index < frame_count:
        raise ValueError("Frame is outside the video.")
    capture = cv2.VideoCapture(str(video))
    try:
        if not capture.isOpened():
            raise ValueError(f"Cannot open video: {video}")
        if not capture.set(cv2.CAP_PROP_POS_FRAMES, frame_index):
            raise ValueError(f"Cannot seek to frame {frame_index}.")
        ok, frame = capture.read()
        if not ok:
            raise ValueError(f"Cannot read frame {frame_index}.")
        return frame
    finally:
        capture.release()
