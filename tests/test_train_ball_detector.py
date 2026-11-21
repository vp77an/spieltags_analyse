import json
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from train_ball_detector import train_ball_detector, validate_dataset


def make_dataset(tmp_path: Path, train_ids: list[str], test_ids: list[str],
                 train_count: int, test_count: int) -> tuple[Path, Path]:
    output = tmp_path / "dataset"
    (output / "images" / "train").mkdir(parents=True, exist_ok=True)
    (output / "images" / "test").mkdir(parents=True, exist_ok=True)
    dataset_yaml = output / "dataset.yaml"
    dataset_yaml.write_text(
        "path: " + str(output) + "\n"
        "train: images/train\n"
        "val: images/test\n"
        "names:\n"
        "  0: ball\n",
        encoding="utf-8",
    )
    samples = []
    for index in range(train_count):
        samples.append({
            "match_id": train_ids[index % len(train_ids)],
            "image": f"images/train/sample-{index}.jpg",
        })
    for index in range(test_count):
        samples.append({
            "match_id": test_ids[index % len(test_ids)],
            "image": f"images/test/sample-{index}.jpg",
        })
    manifest = {
        "task": "volleyball_ball_detection",
        "counts": {"train": train_count, "test": test_count},
        "samples": samples,
    }
    (output / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return dataset_yaml, output


def test_validation_requires_disjoint_match_heldout_split(tmp_path: Path) -> None:
    dataset_yaml, _ = make_dataset(tmp_path, ["match-a"], ["match-a"], 20, 10)
    with pytest.raises(ValueError, match="disjoint"):
        validate_dataset(dataset_yaml)

    dataset_yaml, _ = make_dataset(
        tmp_path, ["match-a"], ["match-b"], 19, 10
    )
    with pytest.raises(ValueError, match="20 labeled"):
        validate_dataset(dataset_yaml)

    dataset_yaml, _ = make_dataset(
        tmp_path, ["match-a"], ["match-b"], 20, 10
    )
    result = validate_dataset(dataset_yaml)
    assert result["train_match_ids"] == ["match-a"]
    assert result["test_match_ids"] == ["match-b"]


def test_training_calls_ultralytics_only_for_valid_heldout_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_yaml, dataset_output = make_dataset(
        tmp_path, ["match-a"], ["match-b"], 20, 10
    )
    calls = {}

    class FakeModel:
        def __init__(self, base: str) -> None:
            calls["base"] = base

        def train(self, **kwargs: object) -> dict:
            calls["train"] = kwargs
            return {"metrics": "fake"}

    monkeypatch.setitem(
        sys.modules,
        "ultralytics",
        SimpleNamespace(YOLO=FakeModel),
    )
    output = tmp_path / "run"
    report = train_ball_detector(
        dataset_yaml,
        output,
        epochs=5,
        imgsz=640,
        batch=4,
        device="cpu",
        base_model="custom.pt",
    )
    assert calls["base"] == "custom.pt"
    assert calls["train"]["epochs"] == 5
    assert calls["train"]["imgsz"] == 640
    assert calls["train"]["batch"] == 4
    assert json.loads((output / "training.json").read_text())["dataset"]["test_match_ids"] == [
        "match-b"
    ]
    assert report["best_weights"] is None


def test_real_current_dataset_is_not_ready_for_training() -> None:
    from pathlib import Path

    dataset_yaml = Path(
        "/home/vpauli/.copilot/session-state/b4822bcd-bd91-4c95-a410-4c9971b3fb46/"
        "files/real-ball-dataset-v1/dataset.yaml"
    )
    if not dataset_yaml.is_file():
        pytest.skip("Real export not present")
    with pytest.raises(ValueError, match="held-out test matches"):
        validate_dataset(dataset_yaml)
