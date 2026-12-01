from __future__ import annotations

import json
from pathlib import Path


def _reject_placeholder(path: str | Path, label: str) -> str:
    raw = str(path)
    if "<" in raw or ">" in raw:
        raise ValueError(
            f"{label} '{raw}' looks like an unreplaced placeholder. "
            "Pass the runs directory (to automatically pick the latest best.pt) "
            "or an actual run folder / file path."
        )
    return raw


def resolve_checkpoint_path(checkpoint: str | Path) -> Path:
    """Resolve a checkpoint file, run directory, or runs root to a ``best.pt`` path."""
    _reject_placeholder(checkpoint, "Checkpoint path")
    path = Path(checkpoint)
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


def export_onnx(checkpoint: str | Path, output: str | Path, opset: int = 17) -> None:
    checkpoint_path = resolve_checkpoint_path(checkpoint)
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
    torch.onnx.export(
        model,
        torch.randn(1, 3, size, size),
        output_path,
        opset_version=opset,
        input_names=["images"],
        output_names=["logits"],
        dynamic_axes={"images": {0: "batch"}, "logits": {0: "batch"}},
        dynamo=False,
    )
    metadata = {
        "backbone": config.backbone,
        "resize": [size, size],
        "resize_method": "bilinear",
        "channels": "RGB (grayscale replicated to 3)",
        "mean": IMAGENET_MEAN,
        "std": IMAGENET_STD,
        "labels": state["classes"],
    }
    Path(str(output_path) + ".metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )


def check_onnx_parity(
    checkpoint: str | Path, onnx_path: str | Path, tolerance: float = 1e-4
) -> float:
    checkpoint_path = resolve_checkpoint_path(checkpoint)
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
