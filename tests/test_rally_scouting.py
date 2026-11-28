import json
from pathlib import Path

import pytest

from rally_scouting import (
    classify_rally_timeline,
    dataset_summary,
    merge_scouting_matches,
    new_scouting_match,
    rally_end_evidence,
    summarize_interaction_timeline,
    validate_scouting_match,
)


def identity(name: str = "match.mp4") -> dict:
    return {
        "filename": name,
        "size_bytes": 100,
        "sample_sha256": "hash-" + name,
        "fps": 60,
        "frame_count": 600,
        "width": 1920,
        "height": 1080,
    }


def rally(
    number: int = 1,
    interactions: list[dict] | None = None,
    tracking_status: str = "complete",
    serve_status: str = "confirmed",
) -> dict:
    return {
        "rally_number": number,
        "set_number": 1,
        "serving_team": "Team A",
        "score_before": [0, 0],
        "score_after": [1, 0],
        "serve": {
            "status": serve_status,
            "interval": [10, 12],
            "strike_frame": 11,
            "position": [0.2, 0.7],
            "confidence": None,
        },
        "ball_track": [],
        "interactions": interactions or [],
        "tracking_status": tracking_status,
        "outcome": "",
        "split": "unassigned",
    }


def match(document_match_id: str = "match-a", rally_entries: list[dict] | None = None) -> dict:
    document = new_scouting_match(document_match_id, identity(document_match_id + ".mp4"))
    document["court"] = {
        "court_corners": [
            [0.1, 0.2],
            [0.9, 0.2],
            [0.9, 0.8],
            [0.1, 0.8],
        ]
    }
    document["rallies"] = rally_entries or []
    validate_scouting_match(document)
    return document


def player(frame: int, confidence: float | None = None, evidence: str = "manual") -> dict:
    return {
        "frame": frame,
        "time_seconds": frame / 60,
        "type": "player",
        "phase": "rally",
        "position": [0.5, 0.5],
        "evidence": evidence,
        "confidence": confidence,
        "note": "",
    }


def test_schema_round_trip_and_summary() -> None:
    data = match(rally_entries=[rally()])
    assert validate_scouting_match(data) is data
    assert dataset_summary([data]) == {
        "match_count": 1,
        "rally_count": 1,
        "split_counts": {
            "unassigned": 1,
            "development": 0,
            "test": 0,
        },
        "outcome_counts": {
            "ace": 0,
            "service_error": 0,
            "neither_ace_nor_service_error": 0,
            "unknown": 0,
            "": 1,
        },
    }


@pytest.mark.parametrize(
    ("server_won", "interactions", "expected"),
    [
        (True, [], "ace"),
        (True, [player(20)], "ace"),
        (True, [player(20), player(100), player(180)], "neither_ace_nor_service_error"),
        (False, [], "service_error"),
        (False, [player(20)], "neither_ace_nor_service_error"),
        (None, [], "unknown"),
    ],
)
def test_timeline_uses_confirmed_player_interactions(
    server_won: bool | None, interactions: list[dict], expected: str
) -> None:
    result = classify_rally_timeline(rally(interactions=interactions), server_won)
    assert result["outcome"] == expected
    assert result["confidence"] is None


def test_manual_and_detector_interaction_confidence() -> None:
    interactions = [
        player(20, evidence="manual"),
        player(100, confidence=0.49, evidence="detector"),
        player(180, confidence=0.50, evidence="detector"),
    ]
    sample = rally(interactions=interactions)
    summary = summarize_interaction_timeline(sample)
    assert summary["player_interactions"] == 2
    assert classify_rally_timeline(sample, False)["outcome"] == "neither_ace_nor_service_error"


def test_manual_context_can_confirm_an_unknown_interaction_type() -> None:
    interaction = player(20)
    interaction["type"] = "unknown"
    interaction["context"] = {
        "type": "player",
        "evidence": "manual",
        "confidence": None,
        "reason": "Player visible near the reversal",
    }
    sample = rally(interactions=[interaction])
    summary = summarize_interaction_timeline(sample)
    assert summary["player_interactions"] == 1
    assert classify_rally_timeline(sample, False)["outcome"] == "neither_ace_nor_service_error"


def test_unknown_and_incomplete_tracking_never_become_outcomes() -> None:
    unknown = player(20)
    unknown["type"] = "unknown"
    assert classify_rally_timeline(rally(interactions=[unknown]), True)["outcome"] == "unknown"
    assert classify_rally_timeline(rally(tracking_status="partial"), True)["outcome"] == "unknown"
    assert classify_rally_timeline(rally(serve_status="unverified"), True)["outcome"] == "unknown"


def test_floor_wall_and_ceiling_are_rally_end_evidence_but_net_is_not() -> None:
    for kind in ("floor", "wall", "ceiling"):
        interaction = {
            "frame": 20,
            "time_seconds": 20 / 60,
            "type": kind,
            "phase": "rally",
            "position": [0.5, 0.5],
            "evidence": "manual",
            "confidence": None,
            "ends_rally": True,
            "note": "",
        }
        evidence = rally_end_evidence(rally(interactions=[interaction]))
        assert evidence is not None
        assert evidence["frame"] == 20
        assert evidence["type"] == kind
        result = classify_rally_timeline(rally(interactions=[interaction]), True)
        assert result["rally_end_evidence"]["type"] == kind

    net = {
        "frame": 20,
        "time_seconds": 20 / 60,
        "type": "net",
        "phase": "rally",
        "position": [0.5, 0.5],
        "evidence": "manual",
        "confidence": None,
        "ends_rally": False,
        "note": "",
    }
    assert rally_end_evidence(rally(interactions=[net])) is None
    assert classify_rally_timeline(rally(interactions=[net]), True)["rally_end_evidence"] is None

    unknown = {
        "frame": 20,
        "time_seconds": 20 / 60,
        "type": "unknown",
        "phase": "rally",
        "position": [0.5, 0.5],
        "evidence": "manual",
        "confidence": None,
        "ends_rally": True,
        "note": "Net post or bench",
    }
    evidence = rally_end_evidence(rally(interactions=[unknown]))
    assert evidence is not None
    assert evidence["type"] == "unknown"


def test_confirmed_serve_net_or_floor_hint_is_service_error() -> None:
    interaction = {
        "frame": 11,
        "time_seconds": 11 / 60,
        "type": "net",
        "phase": "serve",
        "position": [0.5, 0.3],
        "evidence": "manual",
        "confidence": None,
        "note": "",
    }
    assert classify_rally_timeline(rally(interactions=[interaction]), False)["outcome"] == "service_error"
    assert classify_rally_timeline(rally(interactions=[interaction]), True)["outcome"] == "service_error"


def test_invalid_provenance_outcomes_and_duplicate_rally_numbers() -> None:
    data = match(rally_entries=[rally()])
    data["rallies"][0]["rally_number"] = 0
    with pytest.raises(ValueError, match="Rally numbers"):
        validate_scouting_match(data)

    data = match(rally_entries=[rally(), rally(2)])
    data["rallies"][1]["outcome"] = "attack_winner"
    with pytest.raises(ValueError, match="invalid outcome"):
        validate_scouting_match(data)

    data = new_scouting_match("duplicate-rally-match", identity("duplicate-rally-match.mp4"))
    data["rallies"] = [rally(), rally()]
    with pytest.raises(ValueError, match="Rally numbers"):
        validate_scouting_match(data)


def test_ball_track_validation_and_cross_match_merge() -> None:
    data = match(rally_entries=[rally()])
    data["rallies"][0]["ball_track"] = [
        {
            "frame": 20,
            "visibility": "visible",
            "position": [0.5, 0.5],
            "box": [0.49, 0.49, 0.51, 0.51],
            "confidence": 0.8,
            "source": "detector",
        },
        {
            "frame": 20,
            "visibility": "visible",
            "position": [0.5, 0.5],
            "box": [0.49, 0.49, 0.51, 0.51],
            "confidence": 0.8,
            "source": "detector",
        },
    ]
    with pytest.raises(ValueError, match="duplicate or invalid ball frames"):
        validate_scouting_match(data)

    first = match("match-a", [rally()])
    second = match("match-b", [rally(1)])
    merged = merge_scouting_matches([first, second])
    assert merged["match_count"] == 2
    assert merged["rally_count"] == 2
    assert {entry["match_id"] for entry in merged["rallies"]} == {"match-a", "match-b"}
    with pytest.raises(ValueError, match="Duplicate match ID"):
        merge_scouting_matches([first, first])


def test_cli_validate_and_merge(tmp_path: Path) -> None:
    first = match("match-a", [rally()])
    second = match("match-b", [rally(1)])
    first_path, second_path = tmp_path / "match-a.json", tmp_path / "match-b.json"
    first_path.write_text(json.dumps(first), encoding="utf-8")
    second_path.write_text(json.dumps(second), encoding="utf-8")

    from rally_scouting import main

    old_argv = __import__("sys").argv
    try:
        __import__("sys").argv = ["rally_scouting.py", "validate", str(first_path), str(second_path)]
        assert main() == 0
        merged_path = tmp_path / "merged.json"
        __import__("sys").argv = [
            "rally_scouting.py",
            "merge",
            str(first_path),
            str(second_path),
            "--output",
            str(merged_path),
        ]
        assert main() == 0
        assert json.loads(merged_path.read_text(encoding="utf-8"))["rally_count"] == 2
    finally:
        __import__("sys").argv = old_argv
