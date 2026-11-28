"""Versioned cross-match data and conservative serve-timeline rules."""

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
OUTCOMES = (
    "ace",
    "service_error",
    "neither_ace_nor_service_error",
)
INTERACTION_TYPES = ("player", "floor", "net", "wall", "ceiling", "unknown")
INTERACTION_PHASES = ("serve", "rally", "after_rally", "unknown")
EVIDENCE_TYPES = ("manual", "detector", "inferred")
TRACKING_STATUSES = ("unknown", "partial", "complete")
SPLITS = ("unassigned", "development", "test")
IDENTITY_KEYS = (
    "filename",
    "size_bytes",
    "sample_sha256",
    "fps",
    "frame_count",
    "width",
    "height",
)


def new_scouting_match(
    match_id: str,
    video_identity: dict[str, Any],
    court_calibration: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(match_id, str) or not match_id.strip():
        raise ValueError("Match ID must be a nonempty string.")
    return {
        "version": SCHEMA_VERSION,
        "match_id": match_id.strip(),
        "video": dict(video_identity),
        "court": dict(court_calibration or {}),
        "rallies": [],
    }


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _validate_normalized_point(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 2
        and all(_is_number(part) and 0 <= part <= 1 for part in value)
    )


def _validate_normalized_box(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 4
        and all(_is_number(part) and 0 <= part <= 1 for part in value)
        and value[0] < value[2]
        and value[1] < value[3]
    )


def _validate_frame(frame: Any, frame_count: int) -> bool:
    return (
        isinstance(frame, int)
        and not isinstance(frame, bool)
        and 0 <= frame < frame_count
    )


def _validate_confidence(value: Any) -> bool:
    return value is None or (_is_number(value) and 0 <= value <= 1)


def validate_scouting_match(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Scout document must be an object.")
    if data.get("version") != SCHEMA_VERSION:
        raise ValueError("Unsupported scouting document version.")
    if not isinstance(data.get("match_id"), str) or not data["match_id"].strip():
        raise ValueError("Scout document has an invalid match ID.")
    video = data.get("video")
    if not isinstance(video, dict) or any(
        key not in video for key in IDENTITY_KEYS
    ):
        raise ValueError("Scout document has incomplete video identity.")
    if (
        not isinstance(video["filename"], str)
        or not isinstance(video["size_bytes"], int)
        or isinstance(video["size_bytes"], bool)
        or video["size_bytes"] <= 0
        or not isinstance(video["sample_sha256"], str)
        or not isinstance(video["fps"], (int, float))
        or isinstance(video["fps"], bool)
        or not math.isfinite(video["fps"])
        or video["fps"] <= 0
        or not isinstance(video["frame_count"], int)
        or isinstance(video["frame_count"], bool)
        or video["frame_count"] <= 0
        or not isinstance(video["width"], int)
        or isinstance(video["width"], bool)
        or video["width"] <= 0
        or not isinstance(video["height"], int)
        or isinstance(video["height"], bool)
        or video["height"] <= 0
    ):
        raise ValueError("Scout document has invalid video identity.")
    if not isinstance(data.get("court"), dict):
        raise ValueError("Court calibration must be an object.")
    rallies = data.get("rallies")
    if not isinstance(rallies, list):
        raise ValueError("Rallies must be a list.")

    frame_count = video["frame_count"]
    seen_rally_numbers: set[int] = set()
    previous_number = 0
    for rally in rallies:
        if not isinstance(rally, dict):
            raise ValueError("A rally entry must be an object.")
        number = rally.get("rally_number")
        set_number = rally.get("set_number")
        if (
            not isinstance(number, int)
            or isinstance(number, bool)
            or number < 1
            or number in seen_rally_numbers
            or number <= previous_number
        ):
            raise ValueError("Rally numbers must be unique and in ascending order.")
        seen_rally_numbers.add(number)
        previous_number = number
        if (
            not isinstance(set_number, int)
            or isinstance(set_number, bool)
            or set_number < 1
        ):
            raise ValueError(f"Rally {number} has an invalid set number.")
        if not isinstance(rally.get("serving_team"), str) or not rally["serving_team"].strip():
            raise ValueError(f"Rally {number} has no serving team.")

        for score_name in ("score_before", "score_after"):
            score = rally.get(score_name)
            if (
                not isinstance(score, list)
                or len(score) != 2
                or any(
                    not isinstance(value, int)
                    or isinstance(value, bool)
                    or value < 0
                    for value in score
                )
            ):
                raise ValueError(f"Rally {number} has invalid {score_name}.")

        outcome = rally.get("outcome")
        if outcome not in (*OUTCOMES, "unknown", ""):
            raise ValueError(f"Rally {number} has an invalid outcome.")
        if rally.get("split") not in SPLITS:
            raise ValueError(f"Rally {number} has an invalid split.")
        if rally.get("tracking_status") not in TRACKING_STATUSES:
            raise ValueError(f"Rally {number} has an invalid tracking status.")

        serve = rally.get("serve")
        if not isinstance(serve, dict):
            raise ValueError(f"Rally {number} has an invalid serve record.")
        if serve.get("status") not in ("unknown", "unverified", "confirmed"):
            raise ValueError(f"Rally {number} has an invalid serve status.")
        if (
            not _validate_confidence(serve.get("confidence"))
            or (serve.get("strike_frame") is not None
                and not _validate_frame(serve["strike_frame"], frame_count))
            or (serve.get("interval") is not None
                and (
                    not isinstance(serve["interval"], list)
                    or len(serve["interval"]) != 2
                    or any(not _validate_frame(frame, frame_count) for frame in serve["interval"])
                    or serve["interval"][0] > serve["interval"][1]
                ))
            or (serve.get("interval_start_frame") is not None
                and not _validate_frame(serve["interval_start_frame"], frame_count))
        ):
            raise ValueError(f"Rally {number} has an invalid serve interval or confidence.")
        position = serve.get("position")
        if position is not None and not _validate_normalized_point(position):
            raise ValueError(f"Rally {number} has an invalid serve position.")

        ball_track = rally.get("ball_track")
        if not isinstance(ball_track, list):
            raise ValueError(f"Rally {number} has an invalid ball track.")
        seen_track_frames: set[int] = set()
        for observation in ball_track:
            if not isinstance(observation, dict):
                raise ValueError(f"Rally {number} has an invalid ball observation.")
            frame = observation.get("frame")
            if not _validate_frame(frame, frame_count) or frame in seen_track_frames:
                raise ValueError(f"Rally {number} has duplicate or invalid ball frames.")
            seen_track_frames.add(frame)
            visibility = observation.get("visibility")
            if visibility not in ("visible", "occluded", "absent"):
                raise ValueError(f"Rally {number} has an invalid ball visibility.")
            if not _validate_confidence(observation.get("confidence")):
                raise ValueError(f"Rally {number} has an invalid ball confidence.")
            if observation.get("source") not in EVIDENCE_TYPES:
                raise ValueError(f"Rally {number} has an invalid ball source.")
            position = observation.get("position")
            box = observation.get("box")
            if visibility == "visible":
                if position is not None and not _validate_normalized_point(position):
                    raise ValueError(f"Rally {number} has an invalid ball position.")
                if box is not None and not _validate_normalized_box(box):
                    raise ValueError(f"Rally {number} has an invalid ball box.")
            elif position is not None or box is not None:
                raise ValueError(
                    f"Rally {number} non-visible ball observations cannot have a position or box."
                )

        interactions = rally.get("interactions")
        if not isinstance(interactions, list):
            raise ValueError(f"Rally {number} has an invalid interaction list.")
        seen_interaction_frames: set[tuple[int, str, str]] = set()
        for interaction in interactions:
            if not isinstance(interaction, dict):
                raise ValueError(f"Rally {number} has an invalid interaction.")
            frame = interaction.get("frame")
            kind = interaction.get("type")
            phase = interaction.get("phase")
            evidence = interaction.get("evidence")
            key = (frame, kind, phase) if isinstance(frame, int) else (-1, kind, phase)
            if (
                not _validate_frame(frame, frame_count)
                or kind not in INTERACTION_TYPES
                or phase not in INTERACTION_PHASES
                or evidence not in EVIDENCE_TYPES
                or not _validate_confidence(interaction.get("confidence"))
                or key in seen_interaction_frames
            ):
                raise ValueError(f"Rally {number} has an invalid or duplicate interaction.")
            seen_interaction_frames.add(key)
            position = interaction.get("position")
            if position is not None and not _validate_normalized_point(position):
                raise ValueError(f"Rally {number} has an invalid interaction position.")
            if "ends_rally" in interaction and not isinstance(interaction["ends_rally"], bool):
                raise ValueError(f"Rally {number} has an invalid rally-end flag.")

    return data


def _confirmed_interaction(
    interaction: dict[str, Any],
    detector_min_confidence: float,
) -> bool:
    context = interaction.get("context")
    if interaction["type"] == "unknown" and isinstance(context, dict):
        evidence = context.get("evidence", interaction["evidence"])
        confidence = context.get("confidence", interaction.get("confidence"))
    else:
        evidence = interaction["evidence"]
        confidence = interaction.get("confidence")
    if evidence == "manual":
        return True
    if evidence == "detector":
        return confidence is not None and confidence >= detector_min_confidence
    return confidence is not None and confidence >= detector_min_confidence


def _effective_interaction_type(interaction: dict[str, Any]) -> str:
    kind = interaction["type"]
    if kind != "unknown":
        return kind
    context = interaction.get("context")
    if isinstance(context, dict) and context.get("type") in INTERACTION_TYPES:
        return context["type"]
    return "unknown"


def summarize_interaction_timeline(
    rally: dict[str, Any],
    detector_min_confidence: float = 0.5,
) -> dict[str, Any]:
    if not 0 <= detector_min_confidence <= 1:
        raise ValueError("Detector confidence threshold must be between zero and one.")
    interactions = rally.get("interactions", [])
    confirmed = [interaction for interaction in interactions
                 if _confirmed_interaction(interaction, detector_min_confidence)]
    unknown = [interaction for interaction in interactions
               if _effective_interaction_type(interaction) == "unknown"]
    player = [interaction for interaction in confirmed
              if _effective_interaction_type(interaction) == "player"]
    floor = [interaction for interaction in confirmed
             if _effective_interaction_type(interaction) == "floor"]
    net = [interaction for interaction in confirmed
           if _effective_interaction_type(interaction) == "net"]
    wall = [interaction for interaction in confirmed
            if _effective_interaction_type(interaction) == "wall"]
    ceiling = [interaction for interaction in confirmed
               if _effective_interaction_type(interaction) == "ceiling"]
    return {
        "player_interactions": len(player),
        "floor_interactions": len(floor),
        "net_interactions": len(net),
        "wall_interactions": len(wall),
        "ceiling_interactions": len(ceiling),
        "unknown_interactions": len(unknown),
        "confirmed_interaction_count": len(confirmed),
        "timeline_complete": rally.get("tracking_status") == "complete",
    }


def rally_end_evidence(
    rally: dict[str, Any],
    detector_min_confidence: float = 0.5,
) -> dict[str, Any] | None:
    """Return manual or detector end cues; net/player interactions do not end a rally."""
    if not 0 <= detector_min_confidence <= 1:
        raise ValueError("Detector confidence threshold must be between zero and one.")
    candidates = []
    for interaction in rally.get("interactions", []):
        kind = _effective_interaction_type(interaction)
        explicit = interaction.get("ends_rally")
        is_end_cue = (
            explicit is True
            if isinstance(explicit, bool)
            else kind in ("floor", "wall", "ceiling")
        )
        if is_end_cue and _confirmed_interaction(interaction, detector_min_confidence):
            candidates.append(interaction)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item["frame"])
    latest = candidates[-1]
    kind = _effective_interaction_type(latest)
    return {
        "frame": latest["frame"],
        "time_seconds": latest.get("time_seconds"),
        "type": kind,
        "phase": latest.get("phase"),
        "evidence": latest["evidence"],
        "status": "review_required",
        "confidence": None,
        "reason": (
            f"A confirmed {kind} interaction is treated as rally-ending evidence."
        ),
    }


def classify_rally_timeline(
    rally: dict[str, Any],
    server_won_point: bool | None,
    detector_min_confidence: float = 0.5,
) -> dict[str, Any]:
    if server_won_point not in (True, False, None):
        raise ValueError("Server point winner must be true, false or unknown.")
    if rally.get("tracking_status") != "complete":
        return {
            "outcome": "unknown",
            "status": "unknown",
            "reason": "Ball tracking is not complete.",
            "confidence": None,
            "rally_end_evidence": None,
        }
    serve = rally.get("serve", {})
    if serve.get("status") != "confirmed":
        return {
            "outcome": "unknown",
            "status": "unknown",
            "reason": "Serve contact is not confirmed.",
            "confidence": None,
            "rally_end_evidence": None,
        }
    if server_won_point is None:
        return {
            "outcome": "unknown",
            "status": "unknown",
            "reason": "Point winner is unknown.",
            "confidence": None,
            "rally_end_evidence": rally_end_evidence(rally, detector_min_confidence),
        }

    summary = summarize_interaction_timeline(rally, detector_min_confidence)
    rally_end = rally_end_evidence(rally, detector_min_confidence)
    if summary["unknown_interactions"]:
        return {
            "outcome": "unknown",
            "status": "unknown",
            "reason": "One or more interactions are ambiguous.",
            "confidence": None,
            "rally_end_evidence": rally_end,
        }
    player_count = summary["player_interactions"]
    serve_phase_fault = any(
        _effective_interaction_type(interaction) in ("floor", "net")
        and interaction["phase"] == "serve"
        and _confirmed_interaction(interaction, detector_min_confidence)
        for interaction in rally["interactions"]
    )
    if serve_phase_fault:
        return {
            "outcome": "service_error",
            "status": "review_required",
            "reason": "A confirmed floor or net interaction overlaps serve play.",
            "confidence": None,
            "rally_end_evidence": rally_end,
        }
    if player_count >= 3:
        outcome = "neither_ace_nor_service_error"
        reason = "At least three confirmed player interactions were observed."
    elif server_won_point:
        outcome = "ace"
        reason = "The serving team won with fewer than three confirmed player interactions."
    elif player_count == 0:
        outcome = "service_error"
        reason = "The receiving team won without a confirmed player interaction."
    else:
        outcome = "neither_ace_nor_service_error"
        reason = "The receiving team won after one or two confirmed player interactions."
    return {
        "outcome": outcome,
        "status": "review_required",
        "reason": reason,
        "confidence": None,
        "rally_end_evidence": rally_end,
    }


def merge_scouting_matches(matches: list[dict[str, Any]]) -> dict[str, Any]:
    merged_rallies: list[dict[str, Any]] = []
    match_ids: set[str] = set()
    videos: set[tuple[Any, ...]] = set()
    for match in matches:
        validate_scouting_match(match)
        match_id = match["match_id"]
        if match_id in match_ids:
            raise ValueError(f"Duplicate match ID: {match_id}")
        match_ids.add(match_id)
        video_key = tuple(match["video"][key] for key in IDENTITY_KEYS)
        if video_key in videos:
            raise ValueError(f"Duplicate video identity in match: {match_id}")
        videos.add(video_key)
        for rally in match["rallies"]:
            merged_rallies.append({
                "match_id": match_id,
                **rally,
            })
    return {
        "version": SCHEMA_VERSION,
        "match_ids": sorted(match_ids),
        "match_count": len(match_ids),
        "rally_count": len(merged_rallies),
        "rallies": merged_rallies,
    }


def dataset_summary(matches: list[dict[str, Any]]) -> dict[str, Any]:
    split_counts = {split: 0 for split in SPLITS}
    outcome_counts = {outcome: 0 for outcome in (*OUTCOMES, "unknown", "")}
    for match in matches:
        validate_scouting_match(match)
        for rally in match["rallies"]:
            split_counts[rally["split"]] += 1
            outcome_counts[rally["outcome"] or ""] += 1
    return {
        "match_count": len(matches),
        "rally_count": sum(len(match["rallies"]) for match in matches),
        "split_counts": split_counts,
        "outcome_counts": outcome_counts,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("files", type=Path, nargs="+")
    merge_parser = subparsers.add_parser("merge")
    merge_parser.add_argument("files", type=Path, nargs="+")
    merge_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        matches = []
        for path in getattr(args, "files", []):
            matches.append(validate_scouting_match(json.loads(path.read_text(encoding="utf-8"))))
        if args.command == "validate":
            print(json.dumps(dataset_summary(matches), indent=2))
            return 0
        if args.output.exists():
            raise ValueError(f"Output already exists: {args.output}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(merge_scouting_matches(matches), indent=2), encoding="utf-8")
        print(f"Saved {args.output}")
        return 0
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"Rally scouting dataset failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
