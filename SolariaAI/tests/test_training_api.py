from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path

import jsonschema
import pytest
from PIL import Image, ImageDraw

from solaria_classifier.classes import CLASS_IDS
from solaria_classifier.http_service import ScanRuntime, SolariaHTTPServer
from solaria_classifier.inference import MockClassifier
from solaria_classifier.training_telemetry import (
    discover_default_data_dir,
    inspect_dataset,
    materialize_split_dir,
)

SCHEMA_DIR = Path(__file__).parents[1] / "docs" / "schemas"


def _training_validator() -> jsonschema.Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / "training_v1.schema.json").read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema)


def _runtime_validator() -> jsonschema.Draft202012Validator:
    schema = json.loads((SCHEMA_DIR / "runtime_v1.schema.json").read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema)


@contextmanager
def running_training_service(**kwargs):
    runtime = ScanRuntime(MockClassifier(), "test-private-token", **kwargs)
    server = SolariaHTTPServer(runtime, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        runtime.close()
        thread.join(timeout=5)


def api_request(
    server: SolariaHTTPServer,
    method: str,
    path: str,
    body: bytes | dict | None = None,
    *,
    token: str | None = "test-private-token",
    validate_schema: bool = True,
    headers: dict[str, str] | None = None,
):
    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=15)
    req_headers: dict[str, str] = {}
    if token is not None:
        req_headers["Authorization"] = f"Bearer {token}"
    raw_body: bytes | None
    if isinstance(body, dict):
        raw_body = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    else:
        raw_body = body
    if raw_body is not None:
        req_headers["Content-Length"] = str(len(raw_body))
    if headers:
        req_headers.update(headers)
    try:
        conn.request(method, path, body=raw_body, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        payload = json.loads(raw)
        if validate_schema:
            if resp.status >= 400:
                _runtime_validator().validate(payload)
            else:
                _training_validator().validate(payload)
        return resp.status, resp_headers, payload
    finally:
        conn.close()


def _make_flat_dataset(root: Path, per_class: int = 6, *, use_the_sun: bool = True) -> None:
    for c_idx, label in enumerate(CLASS_IDS):
        folder_name = "the_sun" if (use_the_sun and label == "sun") else label
        folder = root / folder_name
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(per_class):
            img = Image.new("RGB", (64, 64), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            color = ((c_idx * 43 + i * 17) % 200, (c_idx * 71 + 40) % 200, (i * 53 + 60) % 200)
            draw.ellipse((12, 12, 52, 52), fill=color, outline=(20, 20, 20), width=2)
            img.save(folder / f"sample_{i}.jpg", format="JPEG")


def _make_prepared_dataset(root: Path, per_split: dict[str, int]) -> None:
    for split, count in per_split.items():
        for c_idx, label in enumerate(CLASS_IDS):
            folder = root / split / label
            folder.mkdir(parents=True, exist_ok=True)
            for i in range(count):
                img = Image.new("RGB", (48, 48), (255, 255, 255))
                draw = ImageDraw.Draw(img)
                draw.ellipse(
                    (8, 8, 40, 40),
                    fill=((c_idx * 25) % 255, (i * 45) % 255, 120),
                    outline=(0, 0, 0),
                )
                img.save(folder / f"{split}_{label}_{i}.png", format="PNG")


def _wait_until_terminal(server: SolariaHTTPServer, timeout_s: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        status, _, payload = api_request(server, "GET", "/v1/training/status")
        assert status == 200
        if payload["state"] in {"completed", "failed", "cancelled"}:
            return payload
        time.sleep(0.05)
    raise AssertionError("Training run did not finish within timeout")


def test_training_modules_do_not_eagerly_import_torch() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import solaria_classifier.http_service; "
                "import solaria_classifier.training_manager; "
                "import solaria_classifier.training_telemetry; "
                "import sys; "
                "assert 'torch' not in sys.modules; "
                "assert 'torchvision' not in sys.modules"
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_t8_t9_t26_dataset_how_it_works_honest_coverage_and_100_epoch_limit(
    tmp_path: Path,
) -> None:
    flat_dir = tmp_path / "flat"
    runs_dir = tmp_path / "runs"
    _make_flat_dataset(flat_dir, per_class=6, use_the_sun=True)

    with running_training_service(data_dir=flat_dir, runs_dir=runs_dir) as server:
        st, _, ds = api_request(server, "GET", "/v1/training/dataset")
        assert st == 200
        assert ds["defaults"]["early_stopping"] is True
        assert ds["defaults"]["early_stopping_patience"] == 6

        hiw = ds["dataset_summary"]["how_it_works_samples"]
        assert len(hiw) == 10
        assert {item["label"] for item in hiw} == set(CLASS_IDS)
        first = hiw[0]
        for key in ("original_thumb", "cleaned_thumb", "input_224_thumb"):
            assert first[key]["content_type"] == "image/png"
            assert first[key]["base64"]
        assert len(first["augmented_thumbs"]) == 2

        # T26: 50 and 100 epochs accepted (demo mode with step_delay_ms=0 runs quickly).
        st50, _, payload50 = api_request(
            server,
            "POST",
            "/v1/training/start",
            {
                "mode": "demo",
                "epochs": 50,
                "warmup_epochs": 2,
                "early_stopping": True,
                "early_stopping_patience": 6,
                "step_delay_ms": 0,
            },
        )
        assert st50 == 200
        run_id = payload50["run"]["run_id"]
        assert _wait_until_terminal(server, timeout_s=15.0)["state"] == "completed"

        _, _, detail = api_request(server, "GET", f"/v1/training/runs/{run_id}")
        _training_validator().validate(detail["run"])
        eval_doc = detail["run"]["latest_evaluation"]
        assert isinstance(eval_doc["total_misclassified"], int)
        for row in eval_doc["coverage_vs_accuracy"]:
            assert isinstance(row["accepted_count"], int)
            assert row["total_count"] == 10
            if row["accepted_count"] == 0:
                assert row["accepted_accuracy"] is None


def test_startup_status_and_zero_disk_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    missing_data = tmp_path / "no_dataset_here"
    runs_dir = tmp_path / "runs"
    with running_training_service(data_dir=missing_data, runs_dir=runs_dir) as server:
        status, headers, payload = api_request(server, "GET", "/v1/training/status")
        assert status == 200
        assert headers["cache-control"] == "no-store"
        assert payload == {
            "api_version": "api_v1",
            "state": "idle",
            "run_id": None,
            "phase": None,
            "epoch": 0,
            "total_epochs": 0,
            "progress": 0.0,
            "val_accuracy": None,
            "model_ready": False,
            "summary": None,
        }

        ds_status, ds_headers, ds_payload = api_request(server, "GET", "/v1/training/dataset")
        assert ds_status == 200
        assert ds_headers["cache-control"] == "no-store"
        assert ds_payload["available"] is False
        assert ds_payload["dataset_source"] == "unavailable"
        assert ds_payload["dataset_summary"] is None
        assert ds_payload["defaults"]["pretrained"] is True
        assert ds_payload["defaults"]["batch_size"] == 8
        assert ds_payload["defaults"]["learning_rate"] == pytest.approx(1e-3)
        assert ds_payload["defaults"]["fine_tune_learning_rate"] == pytest.approx(1e-4)
        assert ds_payload["defaults"]["grayscale"] is False

        runs_status, _, runs_payload = api_request(server, "GET", "/v1/training/runs")
        assert runs_status == 200
        assert runs_payload == {"api_version": "api_v1", "active_run_id": None, "runs": []}

    assert list(tmp_path.iterdir()) == []


def test_flat_folder_inspection_normalizes_the_sun_without_mutation(tmp_path: Path) -> None:
    flat_dir = tmp_path / "flat"
    _make_flat_dataset(flat_dir, per_class=6, use_the_sun=True)
    before_dirs = sorted(p.name for p in flat_dir.iterdir())
    assert "the_sun" in before_dirs and "sun" not in before_dirs

    inspection = inspect_dataset(flat_dir, seed=42, allow_synthetic_fallback=False)
    assert inspection.available is True
    assert inspection.dataset_source == "flat_folder"
    assert inspection.classes == list(CLASS_IDS)
    assert inspection.summary is not None
    assert inspection.summary["total_images"] == 60
    assert inspection.summary["splits"] == {"train": 40, "val": 10, "test": 10}
    assert inspection.summary["balance_status"] == "balanced"
    assert len(inspection.summary["preprocessing_steps"]) == 5
    examples = inspection.summary["augmentation_examples"]
    assert 1 <= len(examples) <= 4
    first_thumb = examples[0]["original"]
    img = Image.open(io.BytesIO(base64.b64decode(first_thumb["base64"])))
    assert img.format == "PNG" and img.size == (96, 96)

    # Confirm source dataset was never modified.
    assert sorted(p.name for p in flat_dir.iterdir()) == before_dirs
    assert not (flat_dir / "train").exists()


def test_default_repo_dataset_discovery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOLARIA_DATA_DIR", raising=False)
    discovered = discover_default_data_dir()
    repo_dataset = Path(__file__).parents[1] / "TrainingDataset"
    if repo_dataset.is_dir():
        assert discovered == repo_dataset
    else:
        assert discovered is None


def test_training_routes_require_auth_and_validate_inputs(tmp_path: Path) -> None:
    with running_training_service(data_dir=tmp_path / "none", runs_dir=tmp_path / "runs") as server:
        for method, path in (
            ("GET", "/v1/training/status"),
            ("GET", "/v1/training/dataset"),
            ("GET", "/v1/training/runs"),
            ("GET", "/v1/training/runs/abc"),
            ("POST", "/v1/training/start"),
            ("POST", "/v1/training/cancel"),
        ):
            status, headers, payload = api_request(
                server, method, path, token="wrong-token"
            )
            assert status == 401
            assert headers["cache-control"] == "no-store"
            assert payload["reason_code"] == "UNAUTHORIZED"

        # Invalid run_id formats rejected with 400
        for bad_id in ("bad.id", "bad$id", "a" * 65, "../secret"):
            status, _, payload = api_request(server, "GET", f"/v1/training/runs/{bad_id}")
            assert status == 400 and payload["reason_code"] == "INPUT_INVALID"

        # Missing valid run_id returns 404
        status, _, payload = api_request(server, "GET", "/v1/training/runs/missing_run_1")
        assert status == 404 and payload["reason_code"] == "NOT_FOUND"

        # Reject unknown keys (e.g. filesystem paths) and invalid field types
        for bad_body in (
            {"data_dir": "/etc"},
            {"runs_dir": "/tmp"},
            {"epochs": True},
            {"epochs": 0},
            {"epochs": 101},
            {"early_stopping": "yes"},
            {"early_stopping_patience": 0},
            {"early_stopping_patience": 51},
            {"warmup_epochs": 5, "epochs": 3},
            {"backbone": "vgg16"},
            {"mode": "invalid"},
            {"pretrained": "yes"},
            {"pretrained": 1},
        ):
            status, _, payload = api_request(server, "POST", "/v1/training/start", bad_body)
            assert status == 400 and payload["reason_code"] == "INPUT_INVALID"

        # Reject oversized POST body (>4096 bytes)
        oversized = b'{"mode":"demo","pad":"' + (b"x" * 4100) + b'"}'
        status, _, payload = api_request(
            server,
            "POST",
            "/v1/training/start",
            oversized,
            headers={"Content-Type": "application/json"},
        )
        assert status == 413 and payload["reason_code"] == "INPUT_TOO_LARGE"

        # Cancel when idle returns 409 TRAINING_NOT_ACTIVE
        status, _, payload = api_request(server, "POST", "/v1/training/cancel", {})
        assert status == 409 and payload["reason_code"] == "TRAINING_NOT_ACTIVE"


def test_demo_training_end_to_end_with_flat_dataset(tmp_path: Path) -> None:
    flat_dir = tmp_path / "flat"
    runs_dir = tmp_path / "runs"
    _make_flat_dataset(flat_dir, per_class=6, use_the_sun=True)

    with running_training_service(data_dir=flat_dir, runs_dir=runs_dir) as server:
        ds_status, _, ds = api_request(server, "GET", "/v1/training/dataset")
        assert ds_status == 200
        assert ds["available"] is True
        assert ds["dataset_source"] == "flat_folder"

        start_status, start_headers, start_payload = api_request(
            server,
            "POST",
            "/v1/training/start",
            {"mode": "demo", "epochs": 3, "warmup_epochs": 1, "step_delay_ms": 0},
        )
        assert start_status == 200
        assert start_headers["cache-control"] == "no-store"
        run_id = start_payload["run"]["run_id"]
        assert start_payload["status"]["run_id"] == run_id

        final_status = _wait_until_terminal(server)
        assert final_status["state"] == "completed"
        assert final_status["phase"] == "completed"
        assert final_status["epoch"] == 3
        assert final_status["total_epochs"] == 3
        assert final_status["progress"] == 1.0
        assert final_status["model_ready"] is False
        assert final_status["val_accuracy"] is not None

        detail_status, _, detail = api_request(server, "GET", f"/v1/training/runs/{run_id}")
        assert detail_status == 200
        run_doc = detail["run"]
        _training_validator().validate(run_doc)
        assert len(run_doc["tracked_samples"]) == 10
        assert len(run_doc["epochs"]) == 3
        assert all(len(ep["sample_predictions"]) == 10 for ep in run_doc["epochs"])
        eval_doc = run_doc["latest_evaluation"]
        assert eval_doc is not None
        assert len(eval_doc["confusion_matrix"]) == 10
        assert all(len(row) == 10 for row in eval_doc["confusion_matrix"])
        assert len(eval_doc["per_class"]) == 10

        runs_status, _, runs_list = api_request(server, "GET", "/v1/training/runs")
        assert runs_status == 200
        assert len(runs_list["runs"]) == 1
        assert runs_list["runs"][0]["run_id"] == run_id
        assert (runs_dir / run_id / "training_run.json").is_file()


def test_demo_synthetic_fallback_active_lock_cancel_and_nonblocking_classify(
    tmp_path: Path,
) -> None:
    with running_training_service(
        data_dir=tmp_path / "missing", runs_dir=tmp_path / "runs"
    ) as server:
        start_status, _, start_payload = api_request(
            server,
            "POST",
            "/v1/training/start",
            {"mode": "demo", "epochs": 6, "warmup_epochs": 1, "step_delay_ms": 250},
        )
        assert start_status == 200
        assert start_payload["run"]["environment"]["dataset_source"] == "synthetic_demo"

        # Starting a second run while active must fail with 409 TRAINING_ACTIVE
        dup_status, _, dup_payload = api_request(
            server,
            "POST",
            "/v1/training/start",
            {"mode": "demo", "epochs": 2, "step_delay_ms": 0},
        )
        assert dup_status == 409 and dup_payload["reason_code"] == "TRAINING_ACTIVE"

        # Inference endpoint remains responsive during active training
        img_buf = io.BytesIO()
        img = Image.new("RGB", (320, 240), "white")
        ImageDraw.Draw(img).ellipse((80, 40, 240, 200), outline="black", width=6)
        img.save(img_buf, format="PNG")
        cls_status, _, cls_payload = api_request(
            server,
            "POST",
            "/v1/classify",
            img_buf.getvalue(),
            validate_schema=False,
            headers={"X-Request-ID": "concurrent-scan-1", "Content-Type": "image/png"},
        )
        assert cls_status == 200 and cls_payload["accepted"] is True

        # Cancel with empty body
        cancel_status, _, cancel_payload = api_request(
            server, "POST", "/v1/training/cancel", b""
        )
        assert cancel_status == 200
        assert cancel_payload["api_version"] == "api_v1"

        final_status = _wait_until_terminal(server)
        assert final_status["state"] == "cancelled"


def test_real_mode_unavailable_when_torch_or_dataset_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import solaria_classifier.training_manager as tm

    monkeypatch.setattr(tm, "is_torch_available", lambda: False)
    with running_training_service(data_dir=tmp_path / "none", runs_dir=tmp_path / "runs") as server:
        status, _, payload = api_request(
            server, "POST", "/v1/training/start", {"mode": "real", "epochs": 2}
        )
        assert status == 409 and payload["reason_code"] == "TRAINING_UNAVAILABLE"


def test_real_pytorch_training_over_http(tmp_path: Path) -> None:
    pytest.importorskip("torch")
    data_dir = tmp_path / "prepared"
    runs_dir = tmp_path / "runs"
    _make_prepared_dataset(data_dir, {"train": 2, "val": 1, "test": 1})

    with running_training_service(data_dir=data_dir, runs_dir=runs_dir) as server:
        status, _, payload = api_request(
            server,
            "POST",
            "/v1/training/start",
            {
                "mode": "real",
                "epochs": 2,
                "warmup_epochs": 1,
                "batch_size": 4,
                "backbone": "mobilenet_v3_small",
                "pretrained": False,
                "seed": 7,
            },
        )
        assert status == 200
        run_id = payload["run"]["run_id"]
        final_status = _wait_until_terminal(server, timeout_s=60.0)
        assert final_status["state"] == "completed"
        assert final_status["model_ready"] is False
        run_dir = runs_dir / run_id
        assert (run_dir / "best.pt").is_file()
        assert (run_dir / "resolved_config.json").is_file()
        assert (run_dir / "metrics.json").is_file()
        assert (run_dir / "training_run.json").is_file()

        metrics_json = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
        assert "val_loss" in metrics_json

        _, _, detail = api_request(server, "GET", f"/v1/training/runs/{run_id}")
        _training_validator().validate(detail["run"])
        assert detail["run"]["model_ready"] is False
        assert detail["run"]["config"]["pretrained"] is False
        assert len(detail["run"]["epochs"]) == 2


def test_real_pytorch_training_pretrained_offline_fallback_over_http(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("torch")
    from solaria_classifier import model as model_module
    from solaria_classifier import train as train_module

    real_create_backbone = model_module.create_backbone
    calls: list[bool] = []

    def _offline_backbone(name: str, num_classes: int, pretrained: bool = True):
        calls.append(pretrained)
        if pretrained:
            raise OSError("Simulated offline weights download failure")
        return real_create_backbone(name, num_classes, pretrained=False)

    monkeypatch.setattr(train_module, "create_backbone", _offline_backbone)

    data_dir = tmp_path / "prepared"
    runs_dir = tmp_path / "runs"
    _make_prepared_dataset(data_dir, {"train": 2, "val": 1, "test": 1})

    with running_training_service(data_dir=data_dir, runs_dir=runs_dir) as server:
        status, _, payload = api_request(
            server,
            "POST",
            "/v1/training/start",
            {
                "mode": "real",
                "epochs": 1,
                "warmup_epochs": 0,
                "batch_size": 4,
                "backbone": "mobilenet_v3_small",
                "pretrained": True,
                "seed": 7,
            },
        )
        assert status == 200
        assert payload["run"]["config"]["pretrained"] is True
        run_id = payload["run"]["run_id"]
        final_status = _wait_until_terminal(server, timeout_s=60.0)
        assert final_status["state"] == "completed"
        assert final_status["model_ready"] is False

        _, _, detail = api_request(server, "GET", f"/v1/training/runs/{run_id}")
        _training_validator().validate(detail["run"])
        assert calls == [True, False]
        assert detail["run"]["config"]["pretrained"] is False
        warnings_list = detail["run"]["environment"]["dataset_warnings"]
        assert any("pretrained" in msg.lower() for msg in warnings_list), warnings_list


def test_materialize_split_dir_caps_large_images_preserving_aspect_ratio(tmp_path: Path) -> None:
    flat_dir = tmp_path / "flat"
    out_dir = tmp_path / "materialized"
    for label in ("earth", "mars"):
        folder = flat_dir / label
        folder.mkdir(parents=True)
        for idx in range(4):
            # Large landscape photo (1600x800) and one small image (64x48)
            dims = (1600, 800) if idx < 3 else (64, 48)
            Image.new("RGB", dims, (240, 240, 240)).save(folder / f"img_{idx}.jpg", format="JPEG")

    inspection = inspect_dataset(flat_dir, seed=42, allow_synthetic_fallback=False, include_examples=False)
    materialize_split_dir(inspection, out_dir, max_dim=512)

    saved_sizes = []
    for png in out_dir.rglob("*.png"):
        with Image.open(png) as img:
            saved_sizes.append(img.size)
    assert len(saved_sizes) == 8
    assert all(max(w, h) <= 512 for w, h in saved_sizes)
    assert (512, 256) in saved_sizes
    assert (64, 48) in saved_sizes


def test_t1_frozen_split_manifest_keeps_existing_files_stable_when_pool_grows(
    tmp_path: Path,
) -> None:
    flat_dir = tmp_path / "flat"
    manifest_path = tmp_path / "runs" / "split_manifest.json"
    _make_flat_dataset(flat_dir, per_class=10, use_the_sun=True)

    first = inspect_dataset(
        flat_dir,
        seed=42,
        allow_synthetic_fallback=False,
        include_examples=False,
        split_manifest_path=manifest_path,
        persist_split_manifest=True,
    )
    assert manifest_path.is_file()
    initial_map = {
        rec.path.resolve(): split
        for split, recs in first.records_by_split.items()
        for rec in recs
        if rec.path is not None
    }
    assert len(initial_map) == 100

    # Add 5 new distinct drawings to every class (100 -> 150 total).
    for c_idx, label in enumerate(CLASS_IDS):
        folder = flat_dir / ("the_sun" if label == "sun" else label)
        for extra in range(10, 15):
            img = Image.new("RGB", (64, 64), (255, 255, 255))
            draw = ImageDraw.Draw(img)
            color = ((c_idx * 31 + extra * 23) % 210, (extra * 41) % 210, 80)
            draw.rectangle((10, 10, 54, 54), fill=color, outline=(10, 10, 10), width=2)
            img.save(folder / f"extra_{extra}.jpg", format="JPEG")

    second = inspect_dataset(
        flat_dir,
        seed=42,
        allow_synthetic_fallback=False,
        include_examples=False,
        split_manifest_path=manifest_path,
        persist_split_manifest=True,
    )
    second_map = {
        rec.path.resolve(): split
        for split, recs in second.records_by_split.items()
        for rec in recs
        if rec.path is not None
    }
    assert len(second_map) == 150
    for orig_path, orig_split in initial_map.items():
        assert second_map[orig_path] == orig_split


def test_t3_materialize_normalizes_lighting_and_scan_processor_handles_exif(
    tmp_path: Path,
) -> None:
    pytest.importorskip("cv2")
    import numpy as np

    from solaria_classifier.scan_processor import process_scan

    flat_dir = tmp_path / "flat"
    out_dir = tmp_path / "mat"
    folder = flat_dir / "earth"
    folder.mkdir(parents=True)
    # Dim hand-drawn circle (paper luma ~150) should be lifted toward live clean_image target (~200-225).
    for idx in range(4):
        img = Image.new("RGB", (1280, 960), (150, 150, 150))
        draw = ImageDraw.Draw(img)
        draw.ellipse((420, 260, 860, 700), outline=(25, 25, 25), width=10)
        img.save(folder / f"dim_{idx}.jpg", format="JPEG")
    mars_dir = flat_dir / "mars"
    mars_dir.mkdir(parents=True)
    for idx in range(4):
        img = Image.new("RGB", (1280, 960), (150, 150, 150))
        draw = ImageDraw.Draw(img)
        draw.rectangle((420, 260, 860, 700), outline=(25, 25, 25), width=10)
        img.save(mars_dir / f"dim_{idx}.jpg", format="JPEG")

    insp = inspect_dataset(flat_dir, seed=42, allow_synthetic_fallback=False, include_examples=False)
    materialize_split_dir(insp, out_dir, max_dim=512)
    lumas = []
    for png in out_dir.rglob("*.png"):
        with Image.open(png) as saved:
            lumas.append(float(np.asarray(saved.convert("L"), dtype=np.float32).mean()))
    assert lumas and min(lumas) >= 185.0

    # Verify process_scan applies EXIF orientation (Orientation=6 rotates 320x240 -> 240x320 portrait).
    raw = Image.new("RGB", (320, 240), (240, 240, 240))
    ImageDraw.Draw(raw).ellipse((80, 40, 240, 200), outline=(20, 20, 20), width=6)
    exif = raw.getexif()
    exif[274] = 6
    buf = io.BytesIO()
    raw.save(buf, format="JPEG", exif=exif)
    resp = process_scan(
        MockClassifier(), buf.getvalue(), "exif-scan-1", 0.6, "success", "earth", time.monotonic() + 10.0
    )
    assert resp["quality"]["status"] == "pass" and resp["accepted"] is True


def test_t4_http_export_route_and_health_run_id(tmp_path: Path) -> None:
    pytest.importorskip("torch")
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")

    from solaria_classifier.inference import OnnxClassifier

    data_dir = tmp_path / "prepared"
    runs_dir = tmp_path / "runs"
    _make_prepared_dataset(data_dir, {"train": 2, "val": 1, "test": 1})

    with running_training_service(data_dir=data_dir, runs_dir=runs_dir) as server:
        start_st, _, start_payload = api_request(
            server,
            "POST",
            "/v1/training/start",
            {
                "mode": "real",
                "epochs": 1,
                "warmup_epochs": 0,
                "batch_size": 4,
                "backbone": "mobilenet_v3_small",
                "pretrained": False,
                "seed": 11,
            },
        )
        assert start_st == 200
        run_id = start_payload["run"]["run_id"]
        assert _wait_until_terminal(server, timeout_s=60.0)["state"] == "completed"

        exp_st, _, exp_payload = api_request(
            server, "POST", f"/v1/training/runs/{run_id}/export", {}
        )
        assert exp_st == 200
        assert exp_payload["run_id"] == run_id
        assert exp_payload["onnx_filename"] == "model.onnx"
        assert exp_payload["parity_max_abs_error"] <= 1e-4
        assert exp_payload["metadata"]["run_id"] == run_id
        assert exp_payload["restart_required"] is True
        assert exp_payload["readiness"]["tier"] in {"not_ready", "experimental"}
        assert exp_payload["readiness"]["ready"] is False
        assert exp_payload["active_lesson_warning"] is None
        assert "threshold" not in exp_payload["metadata"]

        # Export warns when recent reviews are present in memory (T14).
        server.runtime.reviews.add(
            {
                "api_version": "api_v1",
                "request_id": "lesson-warn-1",
                "mock": False,
                "quality": {"status": "pass", "reason_code": None, "hint": "Ready"},
                "label": "earth",
                "confidence": 0.9,
                "accepted": True,
                "threshold": 0.6,
                "reason_code": None,
                "top3": [{"label": "earth", "confidence": 0.9}],
                "thumbnail": None,
                "elapsed_ms": 1.0,
            }
        )
        exp2_st, _, exp2_payload = api_request(
            server, "POST", f"/v1/training/runs/{run_id}/export", {}
        )
        assert exp2_st == 200
        assert exp2_payload["restart_required"] is True
        assert exp2_payload["active_lesson_warning"] is not None

        # Reject invalid run_id and missing run_id
        bad_st, _, bad_payload = api_request(
            server, "POST", "/v1/training/runs/bad.id/export", {}
        )
        assert bad_st == 400 and bad_payload["reason_code"] == "INPUT_INVALID"
        miss_st, _, miss_payload = api_request(
            server, "POST", "/v1/training/runs/missing_run_99/export", {}
        )
        assert miss_st == 404 and miss_payload["reason_code"] == "NOT_FOUND"

    # Load exported ONNX model and verify /v1/health echoes run_id
    clf = OnnxClassifier(runs_dir / "classroom" / "model.onnx")
    runtime = ScanRuntime(clf, "test-private-token", data_dir=data_dir, runs_dir=runs_dir)
    try:
        health = runtime.health()
        assert health["run_id"] == run_id
        _runtime_validator().validate(health)
    finally:
        runtime.close()


def test_t5_dataset_info_reports_cached_backbones_and_warns_without_importing_torch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    torch_home = tmp_path / "torch_home"
    ckpts = torch_home / "hub" / "checkpoints"
    ckpts.mkdir(parents=True)
    (ckpts / "mobilenet_v3_small-047dcff4.pth").write_bytes(b"stub-weights")
    monkeypatch.setenv("TORCH_HOME", str(torch_home))

    with running_training_service(data_dir=tmp_path / "none", runs_dir=tmp_path / "runs") as server:
        st, _, ds = api_request(server, "GET", "/v1/training/dataset")
        assert st == 200
        assert ds["cached_backbones"] == {
            "mobilenet_v3_small": True,
            "mobilenet_v3_large": False,
            "resnet18": False,
            "efficientnet_b0": False,
        }
        assert len(ds["cache_warnings"]) == 3
        assert any("resnet18" in msg for msg in ds["cache_warnings"])

    # Also verify check_cached_backbones never imports torch in a fresh interpreter
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from solaria_classifier.training_telemetry import check_cached_backbones; "
                "res = check_cached_backbones(); "
                "assert isinstance(res, dict) and 'mobilenet_v3_small' in res; "
                "assert 'torch' not in sys.modules"
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_t8_t9_t26_dataset_how_it_works_honest_coverage_and_100_epoch_limit(
    tmp_path: Path,
) -> None:
    flat_dir = tmp_path / "flat"
    runs_dir = tmp_path / "runs"
    _make_flat_dataset(flat_dir, per_class=6, use_the_sun=True)

    with running_training_service(data_dir=flat_dir, runs_dir=runs_dir) as server:
        st, _, ds = api_request(server, "GET", "/v1/training/dataset")
        assert st == 200
        assert ds["defaults"]["early_stopping"] is True
        assert ds["defaults"]["early_stopping_patience"] == 6

        hiw = ds["dataset_summary"]["how_it_works_samples"]
        assert len(hiw) == 10
        assert {item["label"] for item in hiw} == set(CLASS_IDS)
        first = hiw[0]
        for key in ("original_thumb", "cleaned_thumb", "input_224_thumb"):
            assert first[key]["content_type"] == "image/png"
            assert first[key]["base64"]
        assert len(first["augmented_thumbs"]) == 2

        # T26: 50 and 100 epochs accepted (demo mode with step_delay_ms=0 runs quickly).
        st50, _, payload50 = api_request(
            server,
            "POST",
            "/v1/training/start",
            {
                "mode": "demo",
                "epochs": 50,
                "warmup_epochs": 2,
                "early_stopping": True,
                "early_stopping_patience": 6,
                "step_delay_ms": 0,
            },
        )
        assert st50 == 200
        run_id = payload50["run"]["run_id"]
        assert _wait_until_terminal(server, timeout_s=15.0)["state"] == "completed"

        _, _, detail = api_request(server, "GET", f"/v1/training/runs/{run_id}")
        _training_validator().validate(detail["run"])
        eval_doc = detail["run"]["latest_evaluation"]
        assert isinstance(eval_doc["total_misclassified"], int)
        for row in eval_doc["coverage_vs_accuracy"]:
            assert isinstance(row["accepted_count"], int)
            assert row["total_count"] == 10
            if row["accepted_count"] == 0:
                assert row["accepted_accuracy"] is None


def test_t17_decision8_readiness_tier_boundaries() -> None:
    from solaria_classifier.training_telemetry import compute_readiness_tier

    mock_r = compute_readiness_tier(
        mock=True, run_id="r1", train_images=350, test_accuracy=0.95, test_count=100
    )
    assert mock_r["tier"] == "not_ready" and mock_r["ready"] is False
    assert mock_r["teacher_guidance"] == "Use Demo mode or review every scan yourself."

    no_test = compute_readiness_tier(
        mock=False, run_id="r2", train_images=70, test_accuracy=None, test_count=None
    )
    assert no_test["tier"] == "not_ready" and no_test["ready"] is False
    assert no_test["ci_low"] is None and no_test["ci_high"] is None

    below_20 = compute_readiness_tier(
        mock=False, run_id="r3", train_images=70, test_accuracy=0.19, test_count=100
    )
    assert below_20["tier"] == "not_ready" and below_20["ready"] is False

    low_acc = compute_readiness_tier(
        mock=False, run_id="r4", train_images=350, test_accuracy=0.59, test_count=60
    )
    assert low_acc["tier"] == "experimental" and low_acc["ready"] is False
    assert low_acc["teacher_guidance"] == "Expect to correct many scans."

    small_n = compute_readiness_tier(
        mock=False, run_id="r5", train_images=70, test_accuracy=0.80, test_count=49
    )
    assert small_n["tier"] == "experimental" and small_n["ready"] is False

    ready_r = compute_readiness_tier(
        mock=False, run_id="r6", train_images=350, test_accuracy=0.60, test_count=50
    )
    assert ready_r["tier"] == "ready" and ready_r["ready"] is True
    assert ready_r["label"] == "Ready"
    assert ready_r["test_correct"] == 30
    assert ready_r["min_unseen_for_ready"] == 50
    assert ready_r["ci_low"] is not None and ready_r["ci_high"] is not None
    assert (
        ready_r["teacher_guidance"]
        == "Suggestions are usually right, and you still review every scan."
    )


def test_t6_lesson_time_lock_blocks_real_training_during_active_scans(tmp_path: Path) -> None:
    flat_dir = tmp_path / "flat"
    runs_dir = tmp_path / "runs"
    _make_flat_dataset(flat_dir, per_class=4)

    with running_training_service(data_dir=flat_dir, runs_dir=runs_dir) as server:
        # In-flight scan locks real training with 409 TRAINING_UNAVAILABLE.
        with server.runtime.lock:
            server.runtime.active = 1
        try:
            st, _, payload = api_request(
                server, "POST", "/v1/training/start", {"mode": "real", "epochs": 1}
            )
            assert st == 409 and payload["reason_code"] == "TRAINING_UNAVAILABLE"
        finally:
            with server.runtime.lock:
                server.runtime.active = 0

        # Recent non-mock review in ReviewStore also locks real training.
        server.runtime.reviews.add(
            {
                "api_version": "api_v1",
                "request_id": "real-scan-1",
                "mock": False,
                "quality": {"status": "pass", "reason_code": None, "hint": "Ready"},
                "label": "mars",
                "confidence": 0.85,
                "accepted": True,
                "threshold": 0.6,
                "reason_code": None,
                "top3": [{"label": "mars", "confidence": 0.85}],
                "thumbnail": None,
                "elapsed_ms": 1.0,
            }
        )
        st2, _, payload2 = api_request(
            server, "POST", "/v1/training/start", {"mode": "real", "epochs": 1}
        )
        assert st2 == 409 and payload2["reason_code"] == "TRAINING_UNAVAILABLE"

        # Demo mode remains allowed.
        demo_st, _, _ = api_request(
            server,
            "POST",
            "/v1/training/start",
            {"mode": "demo", "epochs": 1, "warmup_epochs": 0, "step_delay_ms": 0},
        )
        assert demo_st == 200
        _wait_until_terminal(server)


def test_t19_orphaned_running_run_marked_failed_on_startup(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    orphan_id = "20261213T010203Z_dead01"
    orphan_dir = runs_dir / orphan_id
    orphan_dir.mkdir(parents=True)
    orphan_doc = {
        "schema_version": "training_run_v1",
        "run_id": orphan_id,
        "mode": "real",
        "state": "running",
        "phase": "fine_tuning",
        "phase_explanation": "Fine-tuning in progress.",
        "created_at": "2026-12-13T01:02:03+00:00",
        "started_at": "2026-12-13T01:02:03+00:00",
        "finished_at": None,
        "duration_seconds": 12.5,
        "model_ready": True,
        "error": None,
        "config": {
            "backbone": "mobilenet_v3_small",
            "epochs": 10,
            "warmup_epochs": 2,
            "batch_size": 8,
            "learning_rate": 0.001,
            "fine_tune_learning_rate": 0.0001,
            "image_size": 224,
            "grayscale": False,
            "seed": 42,
            "pretrained": True,
            "augmentation": {},
        },
        "environment": {
            "device": "cpu",
            "torch_available": True,
            "dataset_source": "flat_folder",
            "dataset_warnings": [],
        },
        "dataset_summary": {
            "classes": list(CLASS_IDS),
            "total_images": 100,
            "splits": {"train": 70, "val": 20, "test": 10},
            "per_class": [
                {"label": c, "display_name": c.title(), "train": 7, "val": 2, "test": 1, "total": 10}
                for c in CLASS_IDS
            ],
            "balance_status": "balanced",
            "balance_note": "Balanced.",
            "preprocessing_steps": [{"step": 1, "title": "Resize", "description": "Resize."}],
            "augmentation_examples": [],
        },
        "tracked_samples": [],
        "epochs": [],
        "best_epoch": None,
        "best_evaluation": None,
        "test_evaluation": None,
        "latest_evaluation": None,
    }
    (orphan_dir / "training_run.json").write_text(json.dumps(orphan_doc), encoding="utf-8")

    with running_training_service(data_dir=tmp_path / "none", runs_dir=runs_dir) as server:
        # /v1/training/status stays idle on startup (SolariaMC-safe).
        st, _, status_payload = api_request(server, "GET", "/v1/training/status")
        assert st == 200 and status_payload["state"] == "idle"

        # Orphaned run on disk and via API is reconciled to failed.
        run_st, _, detail = api_request(server, "GET", f"/v1/training/runs/{orphan_id}")
        assert run_st == 200
        run_doc = detail["run"]
        assert run_doc["state"] == "failed"
        assert run_doc["phase"] == "failed"
        assert run_doc["model_ready"] is False
        assert run_doc["finished_at"] is not None
        assert run_doc["error"] == "Interrupted by service restart before completion."

        disk_doc = json.loads((orphan_dir / "training_run.json").read_text(encoding="utf-8"))
        assert disk_doc["state"] == "failed" and disk_doc["model_ready"] is False
