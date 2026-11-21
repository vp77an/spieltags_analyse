import pytest
import cv2
import numpy as np

from interaction_context import (
    classify_interaction_context,
    detect_person_boxes,
    net_distance,
    normalized_point,
    point_in_expanded_box,
)


def test_normalized_point_and_expanded_person_box() -> None:
    assert normalized_point([0.5, 0.5]) == (0.5, 0.5)
    assert normalized_point([1.1, 0.5]) is None
    assert point_in_expanded_box((0.51, 0.51), [0.5, 0.5, 0.6, 0.6])
    assert not point_in_expanded_box((0.1, 0.1), [0.5, 0.5, 0.6, 0.6])


def test_net_context_uses_annotated_net_band() -> None:
    landmarks = {
        "net_top_left": {"point": [0.2, 0.3], "uncertain": False},
        "net_top_right": {"point": [0.8, 0.3], "uncertain": False},
    }
    assert net_distance((0.5, 0.31), landmarks) == pytest.approx(0.01)
    result = classify_interaction_context(
        {"position": [0.5, 0.31]},
        identity={"width": 1920, "height": 1080},
        landmarks=landmarks,
        person_boxes=[[0.48, 0.28, 0.52, 0.34]],
    )
    assert result["type"] == "net"
    assert result["status"] == "review_required"
    assert result["confidence"] is None


def test_player_context_uses_nearby_person_box() -> None:
    result = classify_interaction_context(
        {"position": [0.51, 0.51]},
        identity={"width": 1920, "height": 1080},
        landmarks=None,
        person_boxes=[[0.48, 0.48, 0.58, 0.72]],
    )
    assert result["type"] == "player"
    assert result["person_distance_normalized"] == 0


def test_floor_and_unknown_context_are_explicit() -> None:
    floor = classify_interaction_context(
        {"position": [0.5, 0.8]},
        identity={"width": 1920, "height": 1080},
        person_boxes=[],
    )
    unknown = classify_interaction_context(
        {"position": [0.5, 0.4]},
        identity={"width": 1920, "height": 1080},
        person_boxes=[],
    )
    assert floor["type"] == "floor"
    assert unknown["type"] == "unknown"
    assert floor["confidence"] is None and unknown["confidence"] is None


def test_missing_interaction_position_is_unknown() -> None:
    result = classify_interaction_context(
        {},
        identity={"width": 1920, "height": 1080},
    )
    assert result["type"] == "unknown"
    assert result["reason"] == "No interaction position is available."


def test_person_box_detection_does_not_crash_on_missing_hog() -> None:
    frame = np.zeros((108, 192, 3), dtype=np.uint8)
    boxes = detect_person_boxes(frame)
    assert isinstance(boxes, list)
