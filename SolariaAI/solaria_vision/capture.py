from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

WRITER_CODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
VALID_CLASSES: frozenset[str] = frozenset(
    {
        "earth",
        "moon",
        "mercury",
        "venus",
        "mars",
        "jupiter",
        "saturn",
        "uranus",
        "neptune",
        "sun",
    }
)


def capture_file(path: str | Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"Could not read image file: {path}")
    return image


def capture_camera(
    camera_index: int = 0,
    width: int = 640,
    height: int = 480,
    warmup_frames: int = 5,
) -> np.ndarray:
    if width <= 0 or height <= 0:
        raise ValueError("Camera width and height must be positive integers.")
    if warmup_frames < 0:
        raise ValueError("warmup_frames must be a non-negative integer.")
    camera = cv2.VideoCapture(camera_index)
    try:
        if not camera.isOpened():
            raise RuntimeError(
                f"Could not open camera {camera_index}; connect a camera or use --input."
            )
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, float(width))
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, float(height))
        for _ in range(warmup_frames):
            camera.read()
        ok, frame = camera.read()
        if not ok or frame is None:
            raise RuntimeError("Camera returned no frame; hold still and try again.")
        return np.asarray(frame)
    finally:
        camera.release()


def build_capture_path(
    output_dir: str | Path,
    writer_code: str,
    class_label: str,
    *,
    suffix: str = ".png",
) -> Path:
    """Build a non-overwriting writer-coded dataset path without PII or EXIF."""
    code = writer_code.strip()
    if not WRITER_CODE_PATTERN.fullmatch(code):
        raise ValueError(
            "Invalid writer_code; use 1-64 ASCII letters, digits, _ or - (no spaces or names)."
        )
    normalized = "sun" if class_label.strip().lower() == "the_sun" else class_label.strip().lower()
    if normalized not in VALID_CLASSES:
        raise ValueError(f"Unsupported class label: {class_label!r}.")
    ext = suffix if suffix.startswith(".") else f".{suffix}"
    class_dir = Path(output_dir) / normalized
    candidate = class_dir / f"{normalized}_{code}_webcam{ext}"
    idx = 2
    while candidate.exists():
        candidate = class_dir / f"{normalized}_{code}_webcam_{idx}{ext}"
        idx += 1
    return candidate


def save_exif_free(image: np.ndarray, output_path: str | Path) -> Path:
    """Save BGR pixel array cleanly via OpenCV without writing EXIF metadata."""
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(dest), image):
        raise OSError(f"Failed to write image to {dest}")
    return dest
