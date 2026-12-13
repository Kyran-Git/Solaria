import json
import sys
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

import solaria_classifier
from solaria_classifier import cli
from solaria_classifier.config import TrainConfig
from solaria_classifier.training_manager import TrainingManager, _validate_start_payload

Draft202012Validator = pytest.importorskip("jsonschema").Draft202012Validator

SCHEMA_DIR = Path(__file__).parents[1] / "docs" / "schemas"


def _validator(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
    return Draft202012Validator(schema)


def test_valid_prediction_review_and_api_examples() -> None:
    prediction = {
        "version": "prediction_v1",
        "label": "earth",
        "confidence": 0.91,
        "accepted": True,
        "reason": None,
        "threshold": 0.6,
        "model_artifact": "runs/demo/model.onnx",
        "metadata_artifact": "runs/demo/model.onnx.metadata.json",
    }
    review = {
        "version": "review_v1",
        "predicted_label": "earth",
        "final_label": "earth",
        "action": "confirm",
        "override": False,
        "reviewer": "mock_service",
        "notes": None,
    }
    build = {
        "version": "build_result_v1",
        "status": "completed",
        "message": "Build completed successfully.",
        "artifact": "runs/demo/build-report.json",
    }
    payload = {
        "version": "api_v1",
        "request_id": "req-001",
        "status": "ok",
        "prediction": prediction,
        "review": review,
        "build_result": build,
    }
    _validator("prediction_v1.schema.json").validate(prediction)
    _validator("review_v1.schema.json").validate(review)
    _validator("build_result_v1.schema.json").validate(build)
    _validator("api_v1.schema.json").validate(payload)


@pytest.mark.parametrize(
    ("schema", "invalid"),
    [
        (
            "prediction_v1.schema.json",
            {"version": "prediction_v1", "label": "earth", "confidence": 1.2},
        ),
        (
            "review_v1.schema.json",
            {
                "version": "review_v1",
                "predicted_label": "earth",
                "final_label": "earth",
                "action": "confirm",
                "override": "no",
                "reviewer": "mock_service",
                "notes": None,
            },
        ),
        (
            "build_result_v1.schema.json",
            {
                "version": "build_result_v1",
                "status": "queued",
                "message": "Build completed successfully.",
            },
        ),
    ],
)
def test_invalid_examples_are_rejected(schema: str, invalid: dict) -> None:
    errors = list(_validator(schema).iter_errors(invalid))
    assert errors


def test_training_hyperparameter_defaults_match_across_code_and_ui(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = TrainConfig(data_dir="data")

    captured: list[TrainConfig] = []
    fake_train_mod = SimpleNamespace(train=captured.append)
    monkeypatch.setitem(sys.modules, "solaria_classifier.train", fake_train_mod)
    monkeypatch.setattr(solaria_classifier, "train", fake_train_mod, raising=False)
    monkeypatch.setattr(sys, "argv", ["solaria-classifier", "train", "data"])
    cli.main()
    assert len(captured) == 1
    cli_cfg = captured[0]

    validated = _validate_start_payload({})
    api_defaults = TrainingManager(data_dir="", runs_dir="").dataset_info()["defaults"]

    shared_keys = (
        "backbone",
        "epochs",
        "warmup_epochs",
        "batch_size",
        "learning_rate",
        "fine_tune_learning_rate",
        "seed",
        "grayscale",
        "pretrained",
    )
    for key in shared_keys:
        expected = getattr(cfg, key)
        assert getattr(cli_cfg, key) == expected, f"cli.py default mismatch for {key}"
        assert validated[key] == expected, f"_validate_start_payload mismatch for {key}"
        assert api_defaults[key] == expected, f"dataset_info defaults mismatch for {key}"

    class _FormDefaultsParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.attrs_by_id: dict[str, dict[str, str | None]] = {}
            self.in_backbone_select = False
            self.backbone_options: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            attr_map = dict(attrs)
            elem_id = attr_map.get("id")
            if elem_id:
                self.attrs_by_id[elem_id] = attr_map
            if tag == "select" and elem_id == "train-backbone":
                self.in_backbone_select = True
            elif tag == "option" and self.in_backbone_select and attr_map.get("value"):
                self.backbone_options.append(str(attr_map["value"]))

        def handle_endtag(self, tag: str) -> None:
            if tag == "select" and self.in_backbone_select:
                self.in_backbone_select = False

    html_path = Path(__file__).parents[1] / "solaria_classifier" / "web" / "index.html"
    parser = _FormDefaultsParser()
    parser.feed(html_path.read_text(encoding="utf-8"))

    assert parser.backbone_options and parser.backbone_options[0] == cfg.backbone
    assert int(str(parser.attrs_by_id["train-epochs"]["value"])) == cfg.epochs
    assert int(str(parser.attrs_by_id["train-warmup"]["value"])) == cfg.warmup_epochs
    assert int(str(parser.attrs_by_id["train-batch-size"]["value"])) == cfg.batch_size
    assert int(str(parser.attrs_by_id["train-seed"]["value"])) == cfg.seed
    assert ("checked" in parser.attrs_by_id["train-pretrained"]) is cfg.pretrained
