from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from .training_telemetry import atomic_write_json, validate_run_id


def _reject_placeholder(path: str | Path, label: str) -> str:
    raw = str(path)
    if "<" in raw or ">" in raw:
        raise ValueError(
            f"{label} '{raw}' looks like an unreplaced placeholder. "
            "Pass the runs directory (to automatically pick the latest best.pt) "
            "or an actual run folder / file path."
        )
    return raw


def resolve_checkpoint_path(checkpoint: str | Path, *, run_id: str | None = None) -> Path:
    """Resolve a checkpoint file, run directory, or runs root to a ``best.pt`` path."""
    _reject_placeholder(checkpoint, "Checkpoint path")
    path = Path(checkpoint)
    if run_id is not None:
        validated = validate_run_id(run_id)
        if path.is_file():
            if path.parent.name != validated:
                raise FileNotFoundError(
                    f"Checkpoint '{path}' does not belong to run '{validated}'."
                )
            return path
        if not path.is_dir():
            raise FileNotFoundError(f"Runs directory not found: '{path}'")
        candidate = (path / "best.pt") if path.name == validated else (path / validated / "best.pt")
        if not candidate.is_file():
            raise FileNotFoundError(
                f"No best.pt checkpoint found for run '{validated}' in '{path}'."
            )
        return candidate
    if path.is_file():
        return path
    if path.is_dir():
        candidates: list[Path] = []
        direct = path / "best.pt"
        if direct.is_file():
            candidates.append(direct)
        for child in path.iterdir():
            if child.is_dir():
                nested = child / "best.pt"
                if nested.is_file():
                    candidates.append(nested)
        if not candidates:
            raise FileNotFoundError(
                f"No best.pt checkpoint found in '{path}'. "
                "Run a Real PyTorch training job first (Classroom Demo does not save best.pt)."
            )
        candidates.sort(
            key=lambda item: (item.stat().st_mtime_ns, item.parent.name),
            reverse=True,
        )
        return candidates[0]
    raise FileNotFoundError(f"Checkpoint not found: '{path}'")


def _validate_onnx_path(path: str | Path, *, must_exist: bool) -> Path:
    _reject_placeholder(path, "ONNX model path")
    onnx_file = Path(path)
    if must_exist:
        if not onnx_file.is_file():
            raise FileNotFoundError(f"ONNX model not found: '{onnx_file}'")
    else:
        if onnx_file.is_dir():
            raise ValueError(
                f"Output ONNX path '{onnx_file}' is a directory; "
                f"pass a file path such as '{onnx_file / 'model.onnx'}'."
            )
        onnx_file.parent.mkdir(parents=True, exist_ok=True)
    return onnx_file


def _extract_run_provenance(
    checkpoint_path: Path, explicit_run_id: str | None = None
) -> dict[str, object]:
    run_file = checkpoint_path.parent / "training_run.json"
    if not run_file.is_file():
        if explicit_run_id is None:
            return {}
        return {
            "run_id": validate_run_id(explicit_run_id),
            "trained_at": None,
            "val_accuracy": None,
            "test_accuracy": None,
            "test_count": None,
            "train_images": None,
        }
    try:
        run_doc = json.loads(run_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        run_doc = {}
    if not isinstance(run_doc, dict):
        run_doc = {}

    run_id = explicit_run_id or run_doc.get("run_id") or checkpoint_path.parent.name
    trained_at = run_doc.get("finished_at") or run_doc.get("created_at")

    val_accuracy: float | None = None
    best_eval = run_doc.get("best_evaluation")
    if isinstance(best_eval, dict) and best_eval.get("accuracy") is not None:
        val_accuracy = round(float(best_eval["accuracy"]), 4)
    else:
        epochs = run_doc.get("epochs")
        if isinstance(epochs, list) and epochs:
            best_ep = run_doc.get("best_epoch")
            matched = next(
                (ep for ep in epochs if isinstance(ep, dict) and ep.get("epoch") == best_ep),
                None,
            )
            if isinstance(matched, dict) and matched.get("val_accuracy") is not None:
                val_accuracy = round(float(matched["val_accuracy"]), 4)
            else:
                vals = [
                    float(ep["val_accuracy"])
                    for ep in epochs
                    if isinstance(ep, dict) and ep.get("val_accuracy") is not None
                ]
                if vals:
                    val_accuracy = round(max(vals), 4)

    test_accuracy: float | None = None
    test_count: int | None = None
    test_eval = run_doc.get("test_evaluation")
    if isinstance(test_eval, dict):
        if test_eval.get("accuracy") is not None:
            test_accuracy = round(float(test_eval["accuracy"]), 4)
        if isinstance(test_eval.get("sample_count"), int):
            test_count = int(test_eval["sample_count"])

    train_images: int | None = None
    summary = run_doc.get("dataset_summary")
    if isinstance(summary, dict):
        splits = summary.get("splits")
        if isinstance(splits, dict):
            if isinstance(splits.get("train"), int):
                train_images = int(splits["train"])
            if test_count is None and isinstance(splits.get("test"), int):
                test_count = int(splits["test"])

    return {
        "run_id": str(run_id),
        "trained_at": str(trained_at) if trained_at is not None else None,
        "val_accuracy": val_accuracy,
        "test_accuracy": test_accuracy,
        "test_count": test_count,
        "train_images": train_images,
    }


def export_onnx(
    checkpoint: str | Path,
    output: str | Path,
    opset: int = 17,
    *,
    run_id: str | None = None,
) -> dict[str, object]:
    checkpoint_path = resolve_checkpoint_path(checkpoint, run_id=run_id)
    output_path = _validate_onnx_path(output, must_exist=False)

    import torch

    from .data import IMAGENET_MEAN, IMAGENET_STD
    from .model import create_backbone

    state = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    config = state["config"]
    model = create_backbone(config.backbone, len(state["classes"]), pretrained=False)
    model.load_state_dict(state["model"])
    model.eval()
    size = config.augmentation.image_size
    tmp_onnx = output_path.with_name(f".{output_path.name}.{secrets.token_hex(4)}.tmp")
    try:
        torch.onnx.export(
            model,
            torch.randn(1, 3, size, size),
            tmp_onnx,
            opset_version=opset,
            input_names=["images"],
            output_names=["logits"],
            dynamic_axes={"images": {0: "batch"}, "logits": {0: "batch"}},
            dynamo=False,
        )
        os.replace(tmp_onnx, output_path)
    except Exception:
        if tmp_onnx.exists():
            tmp_onnx.unlink(missing_ok=True)
        raise

    metadata: dict[str, object] = {
        "backbone": config.backbone,
        "resize": [size, size],
        "resize_method": "bilinear",
        "pad_to_square": True,
        "channels": "RGB (grayscale replicated to 3)",
        "mean": list(IMAGENET_MEAN),
        "std": list(IMAGENET_STD),
        "labels": state["classes"],
    }
    metadata.update(_extract_run_provenance(checkpoint_path, explicit_run_id=run_id))
    atomic_write_json(Path(str(output_path) + ".metadata.json"), metadata)
    return metadata


def export_run_to_classroom(
    runs_dir: str | Path,
    run_id: str,
    output: str | Path | None = None,
    *,
    opset: int = 17,
    tolerance: float = 1e-4,
) -> dict[str, object]:
    validated = validate_run_id(run_id)
    checkpoint_path = resolve_checkpoint_path(runs_dir, run_id=validated)
    target = (
        Path(output)
        if output is not None
        else Path(runs_dir) / "classroom" / "model.onnx"
    )
    metadata = export_onnx(checkpoint_path, target, opset=opset, run_id=validated)
    parity_error = check_onnx_parity(checkpoint_path, target, tolerance=tolerance)
    return {
        "run_id": validated,
        "onnx_path": str(target),
        "metadata_path": f"{target}.metadata.json",
        "parity_max_abs_error": parity_error,
        "metadata": metadata,
    }


def check_onnx_parity(
    checkpoint: str | Path,
    onnx_path: str | Path,
    tolerance: float = 1e-4,
    *,
    run_id: str | None = None,
) -> float:
    checkpoint_path = resolve_checkpoint_path(checkpoint, run_id=run_id)
    onnx_file = _validate_onnx_path(onnx_path, must_exist=True)

    import onnxruntime as ort
    import torch

    from .model import create_backbone

    state = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    config = state["config"]
    model = create_backbone(config.backbone, len(state["classes"]), pretrained=False)
    model.load_state_dict(state["model"])
    model.eval()
    x = torch.randn(2, 3, config.augmentation.image_size, config.augmentation.image_size)
    with torch.no_grad():
        expected = model(x).numpy()
    actual = ort.InferenceSession(str(onnx_file)).run(None, {"images": x.numpy()})[0]
    error = float(abs(expected - actual).max())
    if error > tolerance:
        raise AssertionError(f"ONNX parity error {error} > {tolerance}")
    return error
