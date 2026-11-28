import json
import subprocess
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer
from pathlib import Path

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from evaluate_ball_baseline import evaluate
from experiment_ball_candidates import (
    evaluate as evaluate_motion_candidates,
    rank_candidates,
    summarize_candidates
)
from experiment_ball_track import automatic_seed, track
from export_ball_dataset import export_ball_dataset
from video_annotations import (
    ball_region, load_annotations, new_annotations, read_frame, region_distance, save_annotations,
    normalize_rally_assignments, validate_rally_annotations, video_identity
)
from video_annotator import make_handler, score_progression_state


@pytest.fixture
def video(tmp_path: Path) -> Path:
    path = tmp_path / "test.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (80, 60))
    assert writer.isOpened()
    for frame_index in range(3):
        frame = np.zeros((60, 80, 3), dtype=np.uint8)
        if frame_index == 0:
            cv2.circle(frame, (40, 30), 4, (0, 255, 255), -1)
        writer.write(frame)
    writer.release()
    return path


def test_annotation_roundtrip_and_video_identity(video: Path, tmp_path: Path) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    data["landmarks"]["near_left"] = {
        "point": [0.1, 0.9], "frame": 0, "uncertain": False
    }
    data["frames"]["0"] = {
        "visibility": "visible", "box": [0.4, 0.4, 0.6, 0.6],
        "rally": "1-01", "split": "test"
    }
    target = tmp_path / "annotations.json"
    save_annotations(target, data, identity)
    assert load_annotations(target, identity) == data
    assert read_frame(video, 0, identity["frame_count"]).shape[:2] == (60, 80)
    with pytest.raises(ValueError, match="does not match"):
        load_annotations(target, {**identity, "sample_sha256": "different"})
    with pytest.raises(ValueError, match="outside"):
        read_frame(video, 3, 3)


def test_score_progression_serving_team_mapping(tmp_path: Path) -> None:
    csv_path = tmp_path / "score.csv"
    fields = [
        "event_type", "serving_team", "team_a", "team_a_sets", "team_a_points",
        "team_b", "team_b_sets", "team_b_points", "timestamp"
    ]
    rows = [
        dict(zip(fields, ["rally", "Team A", "Team A", "0", "1", "Team B", "0", "0", "00:00:01.000"], strict=True)),
        dict(zip(fields, ["rally", "Team A", "Team A", "0", "2", "Team B", "0", "0", "00:00:03.000"], strict=True)),
        dict(zip(fields, ["rally", "Team B", "Team A", "1", "0", "Team B", "0", "1", "00:00:10.000"], strict=True)),
        dict(zip(fields, ["rally", "Team B", "Team A", "1", "1", "Team B", "0", "1", "00:00:12.000"], strict=True)),
    ]
    import csv
    with csv_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    state = score_progression_state(csv_path)
    assert state["rally_count"] == 4
    assert state["rally_serving_teams"] == {
        "1-00": "Team A",
        "1-01": "Team A",
        "2-00": "Team B",
        "2-01": "Team B",
    }


def test_score_progression_rally_windows(tmp_path: Path) -> None:
    csv_path = tmp_path / "score-windows.csv"
    fields = [
        "event_type", "serving_team", "team_a", "team_a_sets", "team_a_points",
        "team_b", "team_b_sets", "team_b_points", "timestamp",
        "start_timestamp", "end_timestamp",
    ]
    rows = [
        dict(zip(fields, [
            "rally", "Team A", "Team A", "0", "1", "Team B", "0", "0",
            "00:00:03.000", "00:00:01.000", "00:00:03.000",
        ], strict=True)),
        dict(zip(fields, [
            "rally", "Team B", "Team A", "0", "1", "Team B", "0", "1",
            "00:00:05.000", "00:00:03.000", "00:00:05.000",
        ], strict=True)),
    ]
    import csv
    with csv_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    state = score_progression_state(csv_path, fps=10, frame_count=100)
    assert state["rally_count"] == 2
    assert state["rally_windows"] == [
        {
            "label": "1-00",
            "set_number": 1,
            "rally_number": 0,
            "start_seconds": 1.0,
            "end_seconds": 3.0,
            "start_frame": 10,
            "end_frame": 30,
        },
        {
            "label": "1-01",
            "set_number": 1,
            "rally_number": 1,
            "start_seconds": 3.0,
            "end_seconds": 5.0,
            "start_frame": 30,
            "end_frame": 50,
        },
    ]


def test_visible_ball_point_roundtrip_and_region(
    video: Path, tmp_path: Path
) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    data["frames"]["0"] = {
        "visibility": "visible",
        "box": None,
        "point": [0.5, 0.5],
        "rally": "1-01",
        "split": "test",
    }
    target = tmp_path / "annotations.json"
    save_annotations(target, data, identity)
    assert load_annotations(target, identity) == data
    assert ball_region(data["frames"]["0"], identity["width"], identity["height"]) == [
        pytest.approx(0.5 - 12 / 80),
        pytest.approx(0.5 - 12 / 60),
        pytest.approx(0.5 + 12 / 80),
        pytest.approx(0.5 + 12 / 60),
    ]

    invalid = json.loads(json.dumps(data))
    invalid["frames"]["0"]["point"] = [1.1, 0.5]
    with pytest.raises(ValueError, match="Invalid ball point"):
        save_annotations(target, invalid, identity)

    invalid = json.loads(json.dumps(data))
    invalid["frames"]["0"]["visibility"] = "absent"
    invalid["frames"]["0"]["point"] = [0.5, 0.5]
    with pytest.raises(ValueError, match="must not have a ball box or point"):
        save_annotations(target, invalid, identity)


def test_rally_annotations_roundtrip_and_validation(video: Path, tmp_path: Path) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    data["rally_annotations"]["1-01"] = {
        "set_number": 1,
        "serving_team": "Team A",
        "split": "development",
        "outcome": "ace",
        "tracking_status": "complete",
        "serve": {
            "status": "confirmed",
            "strike_frame": 1,
            "interval_start_frame": 0,
            "position": [0.2, 0.7],
            "confidence": None,
        },
        "interactions": [
            {
                "frame": 2,
                "time_seconds": 0.2,
                "type": "player",
                "phase": "rally",
                "position": [0.5, 0.5],
                "evidence": "manual",
                "confidence": None,
                "ends_rally": False,
                "note": "Reception",
            },
        ],
    }
    target = tmp_path / "annotations.json"
    save_annotations(target, data, identity)
    assert load_annotations(target, identity) == data
    validate_rally_annotations(data["rally_annotations"], identity)

    invalid = json.loads(json.dumps(data))
    invalid["rally_annotations"]["1-01"]["outcome"] = "attack_winner"
    with pytest.raises(ValueError, match="Invalid rally outcome"):
        validate_rally_annotations(invalid["rally_annotations"], identity)

    invalid = json.loads(json.dumps(data))
    invalid["rally_annotations"]["1-01"]["serve"]["interval"] = [2, 0]
    with pytest.raises(ValueError, match="Invalid rally serve interval"):
        validate_rally_annotations(invalid["rally_annotations"], identity)

    invalid = json.loads(json.dumps(data))
    invalid["rally_annotations"]["1-01"]["interactions"][0]["ends_rally"] = "yes"
    with pytest.raises(ValueError, match="Invalid rally interaction end flag"):
        validate_rally_annotations(invalid["rally_annotations"], identity)


def test_normalize_rally_assignments_uses_csv_windows_and_merges_stale_rally_labels(
    video: Path,
) -> None:
    identity = video_identity(video)
    identity = {**identity, "fps": 10.0, "frame_count": 100}
    data = new_annotations(identity)
    data["frames"] = {
        "12": {
            "visibility": "visible",
            "box": [0.4, 0.4, 0.6, 0.6],
            "rally": "1-04",
            "split": "development",
        },
        "35": {
            "visibility": "visible",
            "box": None,
            "point": [0.5, 0.5],
            "rally": "1-07",
            "split": "development",
        },
        "55": {
            "visibility": "visible",
            "box": [0.3, 0.3, 0.7, 0.7],
            "rally": "1-02",
            "split": "development",
        },
    }
    data["rally_annotations"] = {
        "1-00": {
            "set_number": 1,
            "serving_team": "Team A",
            "start_frame": None,
            "split": "development",
            "outcome": "",
            "tracking_status": "unknown",
            "serve": {
                "status": "confirmed",
                "interval_start_frame": 10,
                "strike_frame": 12,
                "position": [0.5, 0.5],
                "confidence": None,
            },
            "interactions": [],
        },
        "1-01": {
            "set_number": 1,
            "serving_team": "Team B",
            "start_frame": None,
            "split": "development",
            "outcome": "",
            "tracking_status": "unknown",
            "serve": {
                "status": "unknown",
                "interval_start_frame": None,
                "strike_frame": None,
                "position": None,
                "confidence": None,
            },
            "interactions": [{
                "index": 1,
                "frame": 35,
                "time_seconds": 3.5,
                "type": "player",
                "phase": "rally",
                "ends_rally": False,
                "position": [0.5, 0.5],
                "evidence": "manual",
                "confidence": None,
                "note": "",
            }],
        },
        "1-04": {
            "set_number": 1,
            "serving_team": "Team A",
            "start_frame": None,
            "split": "development",
            "outcome": "neither_ace_nor_service_error",
            "tracking_status": "unknown",
            "serve": {
                "status": "unknown",
                "interval_start_frame": None,
                "strike_frame": None,
                "position": None,
                "confidence": None,
            },
            "interactions": [{
                "index": 1,
                "frame": 12,
                "time_seconds": 1.2,
                "type": "floor",
                "phase": "rally",
                "ends_rally": True,
                "position": [0.5, 0.5],
                "evidence": "manual",
                "confidence": None,
                "note": "",
            }],
        },
    }
    windows = [
        {"label": "1-00", "start_frame": 10, "end_frame": 30},
        {"label": "1-01", "start_frame": 30, "end_frame": 50},
        {"label": "1-02", "start_frame": 50, "end_frame": 70},
    ]

    normalized = normalize_rally_assignments(
        data,
        identity,
        windows,
        {"1-00": "Team A", "1-01": "Team B", "1-02": "Team C"},
    )

    assert normalized["frames"]["12"]["rally"] == "1-00"
    assert normalized["frames"]["35"]["rally"] == "1-01"
    assert normalized["frames"]["55"]["rally"] == "1-02"
    assert set(normalized["rally_annotations"]) == {"1-00", "1-01", "1-02"}
    assert normalized["rally_annotations"]["1-00"]["outcome"] == "neither_ace_nor_service_error"
    assert normalized["rally_annotations"]["1-00"]["serve"]["strike_frame"] == 12
    assert {
        (item["frame"], item["type"])
        for item in normalized["rally_annotations"]["1-00"]["interactions"]
    } >= {(12, "floor")}


def test_normalize_rally_assignments_honors_explicit_start_frame(
    video: Path,
) -> None:
    identity = {**video_identity(video), "fps": 10.0, "frame_count": 100}
    data = new_annotations(identity)
    data["frames"] = {
        "5": {
            "visibility": "visible",
            "box": [0.4, 0.4, 0.6, 0.6],
            "rally": "1-07",
            "split": "development",
        },
        "12": {
            "visibility": "visible",
            "box": [0.4, 0.4, 0.6, 0.6],
            "rally": "1-01",
            "split": "development",
        },
        "22": {
            "visibility": "visible",
            "box": [0.4, 0.4, 0.6, 0.6],
            "rally": "1-02",
            "split": "development",
        },
    }
    data["rally_annotations"] = {
        "1-01": {
            "set_number": 1,
            "serving_team": "Team A",
            "start_frame": 5,
            "split": "development",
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
        },
    }
    windows = [
        {"label": "1-00", "start_frame": 0, "end_frame": 10},
        {"label": "1-01", "start_frame": 10, "end_frame": 20},
        {"label": "1-02", "start_frame": 20, "end_frame": 30},
    ]

    normalized = normalize_rally_assignments(data, identity, windows, {})

    assert normalized["frames"]["5"]["rally"] == "1-01"
    assert normalized["frames"]["12"]["rally"] == "1-01"
    assert normalized["frames"]["22"]["rally"] == "1-02"
    assert normalized["rally_annotations"]["1-01"]["start_frame"] == 5


def test_ball_point_exports_as_approximate_yolo_box(
    video: Path, tmp_path: Path
) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    data["frames"] = {
        "0": {
            "visibility": "visible",
            "box": None,
            "point": [0.5, 0.5],
            "rally": "1-01",
            "split": "development",
        },
    }
    annotations = tmp_path / "match.json"
    save_annotations(annotations, data, identity)
    output = tmp_path / "point-dataset"
    result = export_ball_dataset([("match-a", video, annotations)], output)
    assert result["counts"] == {"train": 1, "test": 0}
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["samples"][0]["point_normalized"] == [0.5, 0.5]
    label = (output / "labels" / "train" / "match-a-000000000.txt").read_text()
    values = [float(value) for value in label.strip().split()]
    assert values[0] == 0
    assert values[1:3] == [pytest.approx(0.5), pytest.approx(0.5)]
    assert values[3] > 0
    assert values[4] > 0


def test_rally_ball_dataset_exports_yolo_visible_and_negative_samples(
    video: Path, tmp_path: Path
) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    data["frames"] = {
        "0": {"visibility": "visible", "box": [0.4, 0.4, 0.6, 0.6],
              "rally": "1-01", "split": "development"},
        "1": {"visibility": "absent", "box": None,
              "rally": "1-02", "split": "test"},
        "2": {"visibility": "occluded", "box": None,
              "rally": "1-03", "split": "test"},
    }
    annotations = tmp_path / "match.json"
    save_annotations(annotations, data, identity)
    output = tmp_path / "ball-dataset"
    result = export_ball_dataset([("match-a", video, annotations)], output)
    assert result["counts"] == {"train": 1, "test": 1}
    assert (output / "labels" / "train" / "match-a-000000000.txt").read_text() == (
        "0 0.500000000 0.500000000 0.200000000 0.200000000\n"
    )
    assert (output / "labels" / "test" / "match-a-000000001.txt").read_text() == ""
    assert not (output / "labels" / "test" / "match-a-000000002.txt").exists()
    assert "0: ball" in (output / "dataset.yaml").read_text()
    manifest = json.loads((output / "manifest.json").read_text())
    assert len(manifest["samples"]) == 2
    with pytest.raises(ValueError, match="already exists"):
        export_ball_dataset([("match-a", video, annotations)], output)


def test_invalid_annotations_do_not_replace_saved_data(video: Path, tmp_path: Path) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    target = tmp_path / "annotations.json"
    save_annotations(target, data, identity)
    saved = target.read_bytes()
    data["frames"]["0"] = {"visibility": "visible", "box": [0, 0, 0, 1],
                            "rally": "1-01", "split": "test"}
    with pytest.raises(ValueError, match="Invalid ball box"):
        save_annotations(target, data, identity)
    assert target.read_bytes() == saved


def test_service_regions_roundtrip_validate_and_accept_older_documents(video: Path, tmp_path: Path) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    data["service_regions"] = {
        "near": {"box": [0.0, 0.3, 0.2, 0.9], "frame": 1, "uncertain": True},
        "far": {"box": [0.4, 0.1, 0.8, 0.3], "frame": 0, "uncertain": False},
    }
    target = tmp_path / "annotations.json"
    save_annotations(target, data, identity)
    assert load_annotations(target, identity)["service_regions"] == data["service_regions"]
    saved = target.read_bytes()
    data["service_regions"]["near"]["box"] = [0.2, 0.3, 0.2, 0.9]
    with pytest.raises(ValueError, match="Invalid service region"):
        save_annotations(target, data, identity)
    assert target.read_bytes() == saved
    data.pop("service_regions")
    save_annotations(target, data, identity)
    assert "service_regions" not in load_annotations(target, identity)


def test_polygon_regions_validate_and_preserve_legacy_boxes(video: Path, tmp_path: Path) -> None:
    identity = video_identity(video)
    data = new_annotations(identity)
    polygon = [[0.1, 0.1], [0.8, 0.1], [0.8, 0.8], [0.45, 0.45], [0.1, 0.8]]
    data["service_regions"] = {
        "near": {"polygon": polygon, "frame": 1, "uncertain": False},
        "far": {"box": [0.1, 0.1, 0.2, 0.2], "frame": 0, "uncertain": True},
    }
    target = tmp_path / "annotations.json"
    save_annotations(target, data, identity)
    assert load_annotations(target, identity)["service_regions"] == data["service_regions"]
    assert region_distance((0.2, 0.2), polygon) == 0
    assert region_distance((0.45, 0.7), polygon) > 0
    saved = target.read_bytes()
    for invalid in ([[0.1, 0.1], [0.8, 0.8], [0.1, 0.8], [0.8, 0.1]],
                    [[0.1, 0.1], [0.2, 0.2], [0.3, 0.3]],
                    [[0.1, 0.1], [0.8, 0.1], [0.8, 0.1]]):
        data["service_regions"]["near"]["polygon"] = invalid
        with pytest.raises(ValueError, match="Invalid service region"):
            save_annotations(target, data, identity)
        assert target.read_bytes() == saved


def test_color_baseline_counts_matches_false_candidates_and_occlusion(
    video: Path
) -> None:
    data = new_annotations(video_identity(video))
    data["frames"] = {
        "0": {"visibility": "visible", "box": [0.4, 0.4, 0.6, 0.6],
              "rally": "1-01", "split": "test"},
        "1": {"visibility": "absent", "box": None, "rally": "1-02", "split": "test"},
        "2": {"visibility": "occluded", "box": None, "rally": "1-03", "split": "test"}
    }
    result = evaluate(video, data, "test", "yellow")
    assert result["visible_frame_recall"] == 1
    assert result["candidate_precision"] == 1
    assert result["occluded_frames_excluded"] == 1
    assert result["absent_frames"] == 1
    data["frames"]["2"]["split"] = "development"
    data["frames"]["2"]["rally"] = "1-01"
    with pytest.raises(ValueError, match="multiple splits"):
        evaluate(video, data, "test", "yellow")


def test_color_baseline_counts_false_candidates_and_misses(
    video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = new_annotations(video_identity(video))
    data["frames"] = {
        "0": {"visibility": "visible", "box": [0.4, 0.4, 0.6, 0.6],
              "rally": "1-01", "split": "test"},
        "1": {"visibility": "visible", "box": [0.4, 0.4, 0.6, 0.6],
              "rally": "1-02", "split": "test"},
        "2": {"visibility": "absent", "box": None, "rally": "1-03", "split": "test"}
    }
    candidates = iter([[(0.5, 0.5), (0.1, 0.1)], [(0.1, 0.1)], [(0.1, 0.1)]])
    monkeypatch.setattr("evaluate_ball_baseline.color_candidates", lambda frame, color: next(candidates))
    result = evaluate(video, data, "test", "yellow")
    assert result["true_positive_frames"] == 1
    assert result["false_negative_frames"] == 1
    assert result["false_candidates"] == 3
    assert result["candidate_precision"] == 0.25
    assert result["visible_frame_recall"] == 0.5


def test_seeded_track_matches_moving_patch_and_stops_at_missing_ball(tmp_path: Path) -> None:
    path = tmp_path / "moving.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (80, 60))
    assert writer.isOpened()
    rng = np.random.default_rng(42)
    patch = rng.integers(30, 250, size=(12, 12, 3), dtype=np.uint8)
    for x in (20, 24, None):
        frame = np.zeros((60, 80, 3), dtype=np.uint8)
        if x is not None:
            frame[20:32, x:x + 12] = patch
        writer.write(frame)
    writer.release()
    data = new_annotations(video_identity(path))
    data["frames"] = {
        "0": {"visibility": "visible", "box": [20/80, 20/60, 32/80, 32/60],
              "rally": "1-01", "split": "development"},
        "1": {"visibility": "visible", "box": [24/80, 20/60, 36/80, 32/60],
              "rally": "1-01", "split": "development"}
    }
    result, images = track(path, data, 0, 2, 10, 0.5, True)
    assert len(images) == 2
    assert result["stop_reason"] == "low_similarity_at_frame_2"
    assert result["frames"][1]["reference_center_inside"] is True
    assert result["frames"][1]["reference_center_error_pixels"] <= 2
    with pytest.raises(ValueError, match="visible-ball"):
        track(path, data, 2, 1, 10, 0.5)


def test_motion_candidates_distinguish_moving_and_static_yellow() -> None:
    previous = np.zeros((80, 120, 3), dtype=np.uint8)
    current = previous.copy()
    cv2.circle(previous, (20, 30), 4, (0, 255, 255), -1)
    cv2.circle(current, (20, 30), 4, (0, 255, 255), -1)
    cv2.circle(current, (80, 40), 4, (0, 255, 255), -1)
    candidates = rank_candidates(current, previous)
    assert len(candidates) == 1
    assert candidates[0]["center"] == pytest.approx([80 / 120, 40 / 80])
    visible = {"visibility": "visible", "box": [0.6, 0.4, 0.7, 0.6]}
    assert summarize_candidates(visible, candidates)["first_match_rank"] == 1
    assert summarize_candidates({"visibility": "absent", "box": None}, candidates)["false_candidates"] == 1
    with pytest.raises(ValueError, match="matching"):
        rank_candidates(current, previous[:40])


def test_automatic_seed_does_not_change_manual_annotations(
    video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = new_annotations(video_identity(video))
    data["frames"]["1"] = {"visibility": "absent", "box": None,
                            "rally": "1-01", "split": "development"}
    with pytest.raises(ValueError, match="three frames"):
        automatic_seed(video, data, 1, 1, 12)
    data["video"]["frame_count"] = 4
    monkeypatch.setattr("experiment_ball_track.read_frame", lambda *args: np.zeros((60, 80, 3), dtype=np.uint8))
    monkeypatch.setattr(
        "experiment_ball_candidates.rank_candidates",
        lambda current, previous: [{"center": [0.5, 0.5], "changed_pixels": 40}]
    )
    seeded, candidate = automatic_seed(video, data, 3, 1, 12)
    assert seeded["frames"]["3"]["box"] == [34/80, 24/60, 46/80, 36/60]
    assert "3" not in data["frames"]
    assert candidate["changed_pixels"] == 40
    with pytest.raises(ValueError, match="Only 1 candidates"):
        automatic_seed(video, data, 3, 2, 12)


def test_motion_evaluation_excludes_missing_context_and_occlusion(
    video: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = new_annotations(video_identity(video))
    data["frames"] = {
        "0": {"visibility": "visible", "box": [0.4, 0.4, 0.6, 0.6],
              "rally": "1-01", "split": "test"},
        "1": {"visibility": "occluded", "box": None, "rally": "1-01", "split": "test"},
        "2": {"visibility": "absent", "box": None, "rally": "1-02", "split": "test"}
    }
    monkeypatch.setattr(
        "experiment_ball_candidates.rank_candidates",
        lambda current, previous: [{"center": [0.5, 0.5], "changed_pixels": 30}]
    )
    result = evaluate_motion_candidates(video, data, "test", 1)
    assert result["no_previous_frame_excluded"] == 1
    assert result["occluded_excluded"] == 1
    assert result["absent_frames"] == 1
    assert result["false_candidates"] == 1
    assert result["visible_frame_recall"] is None


def test_local_server_requires_origin_and_detects_external_edit(video: Path, tmp_path: Path) -> None:
    destination = tmp_path / "annotations.json"
    handler, token, identity = make_handler(video, destination, 0)
    server = HTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        origin = f"http://127.0.0.1:{server.server_port}"
        base = f"{origin}/{token}/"
        with urllib.request.urlopen(base + "state") as response:
            assert json.load(response)["data"]["video"] == identity
        with urllib.request.urlopen(base + "app.js") as response:
            script = response.read().decode("utf-8")
        app_path = Path(__file__).resolve().parents[1] / "video_annotation_web" / "app.js"
        syntax = subprocess.run(
            ["node", "--check", str(app_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert syntax.returncode == 0, syntax.stderr
        assert "interaction_" in script
        assert "rally_annotations" in script
        assert "startPlayback" in script
        assert "pausePlayback" in script
        assert "markServeStart" in script
        assert "saveInteraction" in script
        assert "interactionPending" in script
        assert "ArrowUp" in script
        assert "ArrowLeft" in script
        assert "ArrowRight" in script
        assert "jumpBySeconds" in script
        assert "stepByFrame" in script
        assert 'event.altKey' in script
        assert 'event.ctrlKey' in script
        assert "event.altKey" in script
        assert "event.ctrlKey" in script
        assert 'key.toLowerCase() === "s"' in script
        assert 'key.toLowerCase() === "i"' in script
        assert "Interaction cancelled" in script
        assert '"Saving..."' in script
        assert "playbackOperationId" in script
        assert "waitForNativeVideoReady" in script
        assert "customSlowPlayback" in script
        assert "customSlowFrameLoop" in script
        assert 'key === " " || key === "Spacebar"' in script
        assert "event.repeat" in script
        assert "playbackOperationId" in script
        assert "startBallMark" in script
        assert "nextRally" in script
        assert "ends_rally" in script
        assert "rallyLabelForFrame" in script
        assert "applyRallyAssignmentForFrame" in script
        assert "rally_windows" in script
        assert "saveInProgress" in script
        assert "saveQueued" in script
        assert "backupUnsavedAnnotations" in script
        assert "restoreUnsavedBackup" in script
        assert "localStorage" in script
        assert "async function saveAnnotations" in script
        assert "flushed to disk" in script
        assert "allow_external_edit" in script
        assert "validLandmarks" in script
        assert script.index('mode === "ball_point"') < script.index('mode !== "ball"')
        assert '$("save").disabled = true' not in script
        assert '$("video").style.display = "block"' in script
        with urllib.request.urlopen(base + "index.html") as response:
            page = response.read().decode("utf-8")
        assert "interaction_player" in page
        assert 'id="serve-strike"' in page
        assert 'id="play"' in page
        assert 'id="pause"' in page
        assert 'id="playback-speed"' in page
        assert 'min="0.01"' in page
        assert 'id="rally-number"' in page
        assert "Ball point (one click)" in page
        assert "<code>B</code>" in page
        assert 'id="serving-team"' not in page
        assert "interaction_wall" in page
        assert "interaction_ceiling" in page
        assert "<code>S</code> then <code>a/m/n</code>" in page
        assert "<code>Space</code>" in page
        assert "<code>N</code>" in page
        assert 'id="serve-end"' not in page
        with urllib.request.urlopen(base + "style.css") as response:
            style = response.read().decode("utf-8")
        assert "#video" in style
        assert "object-fit: contain" in style
        assert "z-index: 2" in style
        range_request = urllib.request.Request(
            base + "video",
            headers={"Range": "bytes=0-9"},
        )
        with urllib.request.urlopen(range_request) as response:
            assert response.status == 206
            assert len(response.read()) == 10
            assert response.headers["Content-Range"].startswith("bytes 0-9/")
        head_request = urllib.request.Request(base + "video", method="HEAD")
        with urllib.request.urlopen(head_request) as response:
            assert response.status == 200
            assert int(response.headers["Content-Length"]) > 0
        def save(origin_header: str, revision: int, allow_external_edit: bool = False):
            body = json.dumps({
                "revision": revision,
                "allow_external_edit": allow_external_edit,
                "data": new_annotations(identity),
            }).encode()
            request = urllib.request.Request(
                base + "save", data=body, method="POST",
                headers={"Content-Type": "application/json", "Origin": origin_header}
            )
            return urllib.request.urlopen(request)
        with pytest.raises(urllib.error.HTTPError) as forbidden:
            save("https://example.com", 0)
        assert forbidden.value.code == 403
        with save(origin, 0) as response:
            assert response.status == 200
            payload = json.load(response)
            assert payload["revision"] == 1
            assert payload["flushed"] is True
        with save(origin, 1) as response:
            payload = json.load(response)
            assert response.status == 200
            assert payload["revision"] == 2
            assert payload["flushed"] is True
            assert payload["data"]["rally_annotations"] == {}
        with pytest.raises(urllib.error.HTTPError) as stale:
            save(origin, 0)
        assert stale.value.code == 409
        stale_payload = json.loads(stale.value.read().decode("utf-8"))
        assert stale_payload["revision"] == 2
        assert stale_payload["external_edit"] is False
        destination.write_text("external edit", encoding="utf-8")
        with pytest.raises(urllib.error.HTTPError) as conflict:
            save(origin, 2)
        assert conflict.value.code == 409
        conflict_payload = json.loads(conflict.value.read().decode("utf-8"))
        assert conflict_payload["revision"] == 2
        assert conflict_payload["external_edit"] is True
        assert destination.read_text(encoding="utf-8") == "external edit"
        with save(origin, 2, allow_external_edit=True) as recovered:
            recovered_payload = json.load(recovered)
            assert recovered.status == 200
            assert recovered_payload["revision"] == 3
            assert recovered_payload["flushed"] is True
        assert json.loads(destination.read_text(encoding="utf-8"))["rally_annotations"] == {}
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
