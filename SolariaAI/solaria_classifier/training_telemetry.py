"""Dataset inspection, thumbnail generation, and training telemetry helpers.

This module deliberately avoids importing PyTorch or torchvision so the HTTP
service and status endpoints stay fast and lightweight.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import io
import json
import math
import os
import random
import re
import secrets
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from .classes import CLASS_IDS, display_name, is_valid_class
from .config import SPLIT_RATIOS, TrainConfig
from .writer_eval import wilson_ci

RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SUPPORTED_BACKBONES: tuple[str, ...] = (
    "mobilenet_v3_small",
    "mobilenet_v3_large",
    "resnet18",
    "efficientnet_b0",
)
BACKBONE_WEIGHT_PREFIXES: dict[str, tuple[str, ...]] = {
    "mobilenet_v3_small": ("mobilenet_v3_small-",),
    "mobilenet_v3_large": ("mobilenet_v3_large-",),
    "resnet18": ("resnet18-",),
    "efficientnet_b0": ("efficientnet_b0_", "efficientnet_b0-"),
}
CLASS_FOLDER_ALIASES: dict[str, str] = {"the_sun": "sun"}
SUPPORTED_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
)

PHASE_EXPLANATIONS: dict[str, str] = {
    "preparing": (
        "Checking the drawing dataset, splitting practice and quiz images, "
        "and building sample previews."
    ),
    "warmup": (
        "Warm-up stage: teaching the final decision layer while keeping the "
        "visual feature extractor steady."
    ),
    "fine_tuning": (
        "Fine-tuning stage: gently adjusting the whole visual network to "
        "recognize planet drawing details."
    ),
    "evaluating": (
        "Evaluating on held-out validation drawings and updating accuracy charts."
    ),
    "completed": (
        "Training finished! Review how predictions improved across epochs below."
    ),
    "failed": "Training stopped because an error occurred before completion.",
    "cancelled": (
        "Training was stopped early by the teacher; partial progress was saved."
    ),
}

PREPROCESSING_STEPS: list[dict[str, object]] = [
    {
        "step": 1,
        "title": "Normalize Orientation",
        "description": (
            "Fix camera rotation and convert drawings into consistent RGB color channels."
        ),
    },
    {
        "step": 2,
        "title": "Resize to 224x224",
        "description": (
            "Scale every sketch to a uniform 224 by 224 pixel square so the "
            "network sees consistent proportions."
        ),
    },
    {
        "step": 3,
        "title": "Practice Variations",
        "description": (
            "During training, gently tilt, zoom, and add light texture so the AI "
            "learns shapes rather than memorizing paper position."
        ),
    },
    {
        "step": 4,
        "title": "Scale Brightness",
        "description": (
            "Adjust pixel values using standard ImageNet color averages so "
            "training stays numerically stable."
        ),
    },
    {
        "step": 5,
        "title": "Predict Planet",
        "description": (
            "Score all 10 celestial bodies and pick the planet with the highest confidence."
        ),
    },
]


class TrainingCancelled(Exception):
    """Raised when an active training run is cancelled."""


@dataclass(frozen=True)
class DatasetRecord:
    sample_id: str
    label: str
    split: str
    path: Path | None = None
    synthetic_variant: int | None = None


@dataclass
class DatasetInspection:
    available: bool
    dataset_source: str
    classes: list[str]
    records_by_split: dict[str, list[DatasetRecord]]
    warnings: list[str]
    summary: dict[str, object] | None


def is_torch_available() -> bool:
    """Return True if PyTorch and torchvision are discoverable without importing them."""
    return (
        importlib.util.find_spec("torch") is not None
        and importlib.util.find_spec("torchvision") is not None
    )


def resolve_torch_checkpoints_dir(cache_dir: str | Path | None = None) -> Path:
    """Resolve the local torchvision checkpoint cache directory without importing torch."""
    if cache_dir is not None:
        return Path(cache_dir)
    torch_home = os.environ.get("TORCH_HOME", "").strip()
    if torch_home:
        return Path(torch_home) / "hub" / "checkpoints"
    xdg_cache = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg_cache:
        return Path(xdg_cache) / "torch" / "hub" / "checkpoints"
    return Path.home() / ".cache" / "torch" / "hub" / "checkpoints"


def check_cached_backbones(cache_dir: str | Path | None = None) -> dict[str, bool]:
    """Return whether each supported backbone has cached ImageNet weights locally."""
    checkpoints_dir = resolve_torch_checkpoints_dir(cache_dir)
    cached_files: list[str] = []
    if checkpoints_dir.is_dir():
        try:
            cached_files = [
                p.name
                for p in checkpoints_dir.iterdir()
                if p.is_file() and p.suffix == ".pth" and p.stat().st_size > 0
            ]
        except OSError:
            cached_files = []
    return {
        backbone: any(
            name.startswith(prefixes) for name in cached_files
        )
        for backbone, prefixes in BACKBONE_WEIGHT_PREFIXES.items()
    }


def uncached_backbone_warning(backbone: str, cached_backbones: dict[str, bool]) -> str | None:
    """Return a plain warning if a backbone's pretrained weights are not cached locally."""
    if cached_backbones.get(backbone, False):
        return None
    return (
        f"Pretrained weights for {backbone} are not cached on this PC. "
        "Offline training will start from random weights unless cached first with "
        "'solaria-classifier cache-weights'."
    )


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def generate_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}_{secrets.token_hex(3)}"


def validate_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError("Invalid run_id; expected 1-64 letters, digits, _ or -.")
    return run_id


def clip_summary(text: str | None, limit: int = 128) -> str | None:
    if text is None:
        return None
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def sanitize_error_message(exc: Exception) -> str:
    """Return a concise, path-free error message safe for telemetry and HTTP responses."""
    name = type(exc).__name__
    if isinstance(exc, OSError):
        return f"Training failed due to a filesystem error ({name})."
    raw = " ".join(str(exc).split())
    # Strip Windows drive paths or Unix absolute paths so local filesystem layout never leaks.
    cleaned = re.sub(r"(?:[A-Za-z]:\\|/)[^\s'\"]+", "<path>", raw)
    if not cleaned:
        return f"Training failed ({name})."
    return clip_summary(f"{name}: {cleaned}", limit=160) or f"Training failed ({name})."


def discover_default_data_dir(explicit: str | Path | None = None) -> Path | None:
    """Resolve the training dataset directory without mutating disk state."""
    if explicit is not None:
        raw = str(explicit).strip()
        return Path(raw) if raw else None
    env_dir = os.environ.get("SOLARIA_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    repo_dataset = Path(__file__).resolve().parents[1] / "TrainingDataset"
    if repo_dataset.is_dir():
        return repo_dataset
    return None


def atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.{secrets.token_hex(4)}.tmp")
    data = json.dumps(payload, indent=2, allow_nan=False, default=str)
    tmp_path.write_text(data, encoding="utf-8")
    os.replace(tmp_path, path)


def encode_thumbnail(image: Image.Image, size: tuple[int, int] = (96, 96)) -> dict[str, str]:
    rgb = ImageOps.exif_transpose(image).convert("RGB")
    thumb = ImageOps.pad(rgb, size, color=(255, 255, 255))
    buffer = io.BytesIO()
    thumb.save(buffer, format="PNG", optimize=True)
    return {
        "content_type": "image/png",
        "base64": base64.b64encode(buffer.getvalue()).decode("ascii"),
    }


def render_synthetic_planet(label: str, variant_index: int = 0, size: int = 160) -> Image.Image:
    """Render a deterministic synthetic classroom planet sketch for demo fallback."""
    rng = random.Random(f"synthetic:{label}:{variant_index}")
    img = Image.new("RGB", (size, size), (248, 250, 252))
    draw = ImageDraw.Draw(img)
    cx = size // 2 + rng.randint(-6, 6)
    cy = size // 2 + rng.randint(-6, 6)
    radius = int(size * 0.28) + rng.randint(-4, 4)

    # Subtle notebook margin line for classroom sketch feel
    draw.line([(10, 18), (size - 10, 18)], fill=(224, 232, 240), width=1)

    if label == "sun":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(252, 211, 77),
            outline=(180, 83, 9),
            width=3,
        )
        for angle_idx in range(10):
            angle = angle_idx * (2 * math.pi / 10) + rng.uniform(-0.08, 0.08)
            x1 = cx + math.cos(angle) * (radius + 6)
            y1 = cy + math.sin(angle) * (radius + 6)
            x2 = cx + math.cos(angle) * (radius + 18)
            y2 = cy + math.sin(angle) * (radius + 18)
            draw.line([(x1, y1), (x2, y2)], fill=(217, 119, 6), width=3)
    elif label == "earth":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(59, 130, 246),
            outline=(30, 58, 138),
            width=3,
        )
        draw.polygon(
            [(cx - 18, cy - 12), (cx - 2, cy - 22), (cx + 8, cy - 6), (cx - 10, cy + 12)],
            fill=(34, 197, 94),
        )
        draw.ellipse((cx + 6, cy + 4, cx + 22, cy + 20), fill=(34, 197, 94))
    elif label == "moon":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(226, 232, 240),
            outline=(71, 85, 105),
            width=3,
        )
        for ox, oy, cr in ((-12, -10, 6), (10, -4, 5), (-4, 12, 7)):
            draw.ellipse(
                (cx + ox - cr, cy + oy - cr, cx + ox + cr, cy + oy + cr),
                outline=(100, 116, 139),
                width=2,
            )
    elif label == "mars":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(239, 68, 68),
            outline=(127, 29, 29),
            width=3,
        )
        draw.arc(
            (cx - radius + 8, cy - radius + 4, cx + radius - 8, cy - radius + 18),
            0,
            180,
            fill=(254, 242, 242),
            width=3,
        )
    elif label == "jupiter":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(251, 191, 36),
            outline=(146, 64, 14),
            width=3,
        )
        for dy in (-14, -4, 8):
            draw.line(
                [(cx - radius + 6, cy + dy), (cx + radius - 6, cy + dy)],
                fill=(180, 83, 9),
                width=4,
            )
        draw.ellipse((cx + 6, cy + 6, cx + 20, cy + 16), fill=(220, 38, 38))
    elif label == "saturn":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(253, 224, 71),
            outline=(161, 98, 7),
            width=3,
        )
        draw.arc(
            (cx - radius - 22, cy - 12, cx + radius + 22, cy + 14),
            -20,
            200,
            fill=(146, 64, 14),
            width=4,
        )
    elif label == "uranus":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(103, 232, 249),
            outline=(14, 116, 144),
            width=3,
        )
        draw.arc(
            (cx - 10, cy - radius - 16, cx + 10, cy + radius + 16),
            240,
            120,
            fill=(21, 94, 117),
            width=3,
        )
    elif label == "neptune":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(37, 99, 235),
            outline=(30, 58, 138),
            width=3,
        )
        draw.arc((cx - 18, cy - 6, cx + 18, cy + 10), 10, 170, fill=(147, 197, 253), width=3)
    elif label == "venus":
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(253, 186, 116),
            outline=(154, 52, 18),
            width=3,
        )
        draw.arc((cx - 22, cy - 18, cx + 22, cy + 2), 190, 350, fill=(255, 247, 237), width=3)
    else:  # mercury
        draw.ellipse(
            (cx - radius, cy - radius, cx + radius, cy + radius),
            fill=(148, 163, 184),
            outline=(51, 65, 85),
            width=3,
        )
        draw.ellipse((cx - 10, cy - 8, cx - 2, cy), outline=(71, 85, 105), width=2)
        draw.ellipse((cx + 6, cy + 4, cx + 15, cy + 13), outline=(71, 85, 105), width=2)
    return img


def load_record_image(record: DatasetRecord) -> Image.Image:
    if record.path is not None:
        with Image.open(record.path) as img:
            return ImageOps.exif_transpose(img).convert("RGB")
    return render_synthetic_planet(record.label, record.synthetic_variant or 0)


def _canonical_class_order(present_labels: set[str]) -> list[str]:
    ordered = [label for label in CLASS_IDS if label in present_labels]
    extras = sorted(label for label in present_labels if label not in CLASS_IDS)
    return ordered + extras


def _file_content_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_split_manifest(manifest_path: Path | None) -> dict[str, str]:
    if manifest_path is None or not manifest_path.is_file():
        return {}
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    assignments = raw.get("assignments")
    if not isinstance(assignments, dict):
        return {}
    valid = {"train", "val", "test"}
    return {
        str(digest): str(split)
        for digest, split in assignments.items()
        if isinstance(digest, str) and split in valid
    }


def _save_split_manifest(manifest_path: Path | None, assignments: dict[str, str]) -> bool:
    if manifest_path is None:
        return False
    payload = {
        "schema_version": "split_manifest_v1",
        "assignments": dict(sorted(assignments.items())),
    }
    try:
        atomic_write_json(manifest_path, payload)
        return True
    except OSError:
        return False


def _target_split_counts(total: int) -> tuple[int, int, int]:
    if total == 0:
        return 0, 0, 0
    if total == 1:
        return 1, 0, 0
    if total == 2:
        return 1, 1, 0
    test_n = max(1, round(total * SPLIT_RATIOS["test"]))
    val_n = max(1, round(total * SPLIT_RATIOS["val"]))
    if val_n + test_n >= total:
        val_n = max(1, total - 2)
        test_n = max(1, total - 1 - val_n)
    train_n = total - val_n - test_n
    return train_n, val_n, test_n


def _split_flat_class_files(
    files: list[Path],
    label: str,
    seed: int,
    *,
    manifest_assignments: dict[str, str] | None = None,
) -> tuple[list[Path], list[Path], list[Path]]:
    ordered = sorted(files, key=lambda p: p.name.lower())
    total = len(ordered)
    if total == 0:
        return [], [], []

    file_hashes: list[tuple[Path, str]] = [(p, _file_content_sha256(p)) for p in ordered]
    pinned: dict[str, list[Path]] = {"train": [], "val": [], "test": []}
    unassigned: list[tuple[Path, str]] = []

    if manifest_assignments is not None:
        for path, digest in file_hashes:
            existing = manifest_assignments.get(digest)
            if existing in pinned:
                pinned[existing].append(path)
            else:
                unassigned.append((path, digest))
    else:
        unassigned = file_hashes

    if unassigned:
        # Sort unassigned files deterministically by content hash + seed + class label.
        def _sort_key(item: tuple[Path, str]) -> tuple[str, str]:
            path, digest = item
            ranked = hashlib.sha256(f"{seed}:{label}:{digest}".encode()).hexdigest()
            return ranked, path.name.lower()

        unassigned_sorted = sorted(unassigned, key=_sort_key)
        target_train, target_val, target_test = _target_split_counts(total)
        needs = {
            "train": max(0, target_train - len(pinned["train"])),
            "val": max(0, target_val - len(pinned["val"])),
            "test": max(0, target_test - len(pinned["test"])),
        }
        for path, digest in unassigned_sorted:
            if needs["train"] > 0:
                chosen = "train"
                needs["train"] -= 1
            elif needs["val"] > 0:
                chosen = "val"
                needs["val"] -= 1
            elif needs["test"] > 0:
                chosen = "test"
                needs["test"] -= 1
            else:
                bucket_hex = hashlib.sha256(
                    f"{seed}:{label}:{digest}".encode()
                ).hexdigest()[:8]
                bucket = int(bucket_hex, 16) % 100
                chosen = "train" if bucket < 70 else ("val" if bucket < 90 else "test")
            pinned[chosen].append(path)
            if manifest_assignments is not None:
                manifest_assignments[digest] = chosen

    return pinned["train"], pinned["val"], pinned["test"]


def _sample_id_for(label: str, split: str, idx: int, source_key: str) -> str:
    digest = hashlib.sha1(f"{label}:{split}:{idx}:{source_key}".encode()).hexdigest()[:6]
    return f"{label}_{split}_{idx}_{digest}"


def _build_augmentation_examples(
    records_by_split: dict[str, list[DatasetRecord]],
    classes: list[str],
    *,
    rotation: float = 12.0,
    scale_jitter: tuple[float, float] = (0.85, 1.15),
    noise_std: float = 0.02,
    grayscale: bool = False,
    seed: int = 42,
) -> list[dict[str, object]]:
    train_by_class: dict[str, list[DatasetRecord]] = defaultdict(list)
    for rec in records_by_split.get("train", []):
        train_by_class[rec.label].append(rec)

    examples: list[dict[str, object]] = []
    rng = np.random.default_rng(seed)
    chosen_classes = [c for c in classes if train_by_class.get(c)][:4]
    for label in chosen_classes:
        record = train_by_class[label][0]
        base_img = load_record_image(record)
        base_padded = ImageOps.pad(base_img, (96, 96), color=(255, 255, 255))
        if grayscale:
            base_padded = base_padded.convert("L").convert("RGB")

        angle = max(6.0, min(18.0, float(rotation) or 12.0))
        tilted = base_padded.rotate(
            angle, resample=Image.Resampling.BILINEAR, fillcolor=(255, 255, 255)
        )

        scale_hi = float(scale_jitter[1]) if len(scale_jitter) == 2 else 1.15
        zoom_factor = max(1.08, min(1.25, scale_hi))
        zoom_dim = max(96, round(96 * zoom_factor))
        zoomed_full = base_padded.resize((zoom_dim, zoom_dim), Image.Resampling.BILINEAR)
        left = (zoom_dim - 96) // 2
        top = (zoom_dim - 96) // 2
        zoomed = zoomed_full.crop((left, top, left + 96, top + 96))

        arr = np.asarray(base_padded, dtype=np.float32) / 255.0
        sigma = max(0.02, min(0.06, float(noise_std) * 1.5 or 0.03))
        noisy_arr = np.clip(arr + rng.normal(0.0, sigma, size=arr.shape), 0.0, 1.0)
        noisy = Image.fromarray((noisy_arr * 255.0).astype(np.uint8), mode="RGB")

        examples.append(
            {
                "label": label,
                "display_name": display_name(label),
                "original": encode_thumbnail(base_padded),
                "variants": [
                    {
                        "name": "Tilted",
                        "caption": (
                            f"Rotated {round(angle)} deg so tilted drawings stay recognizable."
                        ),
                        "thumbnail": encode_thumbnail(tilted),
                    },
                    {
                        "name": "Zoomed",
                        "caption": "Scaled slightly closer to handle camera distance changes.",
                        "thumbnail": encode_thumbnail(zoomed),
                    },
                    {
                        "name": "Textured",
                        "caption": "Added subtle paper grain so pencil texture does not distract.",
                        "thumbnail": encode_thumbnail(noisy),
                    },
                ],
            }
        )
    return examples


def _build_how_it_works_samples(
    records_by_split: dict[str, list[DatasetRecord]],
    classes: list[str],
    *,
    rotation: float = 12.0,
    scale_jitter: tuple[float, float] = (0.85, 1.15),
    grayscale: bool = False,
    seed: int = 42,
) -> list[dict[str, object]]:
    """Build real per-step before/after thumbnails for one drawing per class (up to 10)."""
    val_by_class: dict[str, list[DatasetRecord]] = defaultdict(list)
    for rec in records_by_split.get("val", []):
        val_by_class[rec.label].append(rec)
    train_by_class: dict[str, list[DatasetRecord]] = defaultdict(list)
    for rec in records_by_split.get("train", []):
        train_by_class[rec.label].append(rec)

    rng = random.Random(f"tracked:{seed}")
    angle = max(6.0, min(18.0, float(rotation) or 12.0))
    scale_hi = float(scale_jitter[1]) if len(scale_jitter) == 2 else 1.15
    zoom_factor = max(1.08, min(1.25, scale_hi))
    samples: list[dict[str, object]] = []

    for label in classes[:10]:
        val_candidates = list(val_by_class.get(label, []))
        if val_candidates:
            rng.shuffle(val_candidates)
            chosen = val_candidates[0]
        else:
            train_candidates = list(train_by_class.get(label, []))
            if not train_candidates:
                continue
            chosen = train_candidates[0]

        original_img = load_record_image(chosen)
        cleaned_img = _clean_for_training(original_img, max_dim=512)
        input_224 = cleaned_img.resize((224, 224), Image.Resampling.BILINEAR)
        if grayscale:
            input_224 = input_224.convert("L").convert("RGB")

        tilted = input_224.rotate(
            angle, resample=Image.Resampling.BILINEAR, fillcolor=(245, 245, 245)
        )
        zoom_dim = max(224, round(224 * zoom_factor))
        zoomed_full = input_224.resize((zoom_dim, zoom_dim), Image.Resampling.BILINEAR)
        left = (zoom_dim - 224) // 2
        top = (zoom_dim - 224) // 2
        zoomed = zoomed_full.crop((left, top, left + 224, top + 224))

        samples.append(
            {
                "sample_id": chosen.sample_id,
                "label": label,
                "display_name": display_name(label),
                "original_thumb": encode_thumbnail(original_img),
                "cleaned_thumb": encode_thumbnail(cleaned_img),
                "input_224_thumb": encode_thumbnail(input_224),
                "augmented_thumbs": [
                    {
                        "name": "Tilted",
                        "caption": f"Tilted {round(angle)} deg so angled pages still match.",
                        "thumbnail": encode_thumbnail(tilted),
                    },
                    {
                        "name": "Zoomed",
                        "caption": "Zoomed in slightly to handle camera distance changes.",
                        "thumbnail": encode_thumbnail(zoomed),
                    },
                ],
            }
        )
    return samples


def _build_dataset_summary(
    records_by_split: dict[str, list[DatasetRecord]],
    classes: list[str],
    *,
    rotation: float = 12.0,
    scale_jitter: tuple[float, float] = (0.85, 1.15),
    noise_std: float = 0.02,
    grayscale: bool = False,
    seed: int = 42,
    include_examples: bool = True,
) -> dict[str, object]:
    split_counts = {
        split: len(records_by_split.get(split, [])) for split in ("train", "val", "test")
    }
    total_images = sum(split_counts.values())
    counts_by_class: dict[str, dict[str, int]] = {
        label: {"train": 0, "val": 0, "test": 0} for label in classes
    }
    for split in ("train", "val", "test"):
        for rec in records_by_split.get(split, []):
            counts_by_class.setdefault(rec.label, {"train": 0, "val": 0, "test": 0})
            counts_by_class[rec.label][split] += 1

    per_class: list[dict[str, object]] = []
    totals: list[int] = []
    for label in classes:
        c = counts_by_class[label]
        row_total = c["train"] + c["val"] + c["test"]
        totals.append(row_total)
        per_class.append(
            {
                "label": label,
                "display_name": display_name(label),
                "train": c["train"],
                "val": c["val"],
                "test": c["test"],
                "total": row_total,
            }
        )

    min_total = min(totals) if totals else 0
    max_total = max(totals) if totals else 0
    if min_total == 0 or (max_total > 0 and min_total * 3 < max_total):
        balance_status = "severe_imbalance"
        balance_note = (
            f"Class counts range from {min_total} to {max_total} drawings; "
            "adding drawings to smaller classes will help."
        )
    elif max_total - min_total > max(1, round(0.2 * max_total)):
        balance_status = "mild_imbalance"
        balance_note = (
            f"Class counts range from {min_total} to {max_total} drawings; "
            "balance is usable for classroom training."
        )
    else:
        balance_status = "balanced"
        balance_note = (
            f"All {len(classes)} celestial classes are evenly balanced "
            f"({min_total}-{max_total} drawings each)."
        )

    examples = (
        _build_augmentation_examples(
            records_by_split,
            classes,
            rotation=rotation,
            scale_jitter=scale_jitter,
            noise_std=noise_std,
            grayscale=grayscale,
            seed=seed,
        )
        if include_examples
        else []
    )
    how_it_works = (
        _build_how_it_works_samples(
            records_by_split,
            classes,
            rotation=rotation,
            scale_jitter=scale_jitter,
            grayscale=grayscale,
            seed=seed,
        )
        if include_examples
        else []
    )
    return {
        "classes": list(classes),
        "total_images": total_images,
        "splits": split_counts,
        "per_class": per_class,
        "balance_status": balance_status,
        "balance_note": balance_note,
        "preprocessing_steps": list(PREPROCESSING_STEPS),
        "augmentation_examples": examples,
        "how_it_works_samples": how_it_works,
    }


def _scan_image_files(folder: Path) -> list[Path]:
    return sorted(
        (
            p
            for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
        ),
        key=lambda p: p.name.lower(),
    )


def inspect_dataset(
    data_dir: str | Path | None,
    *,
    seed: int = 42,
    rotation: float = 12.0,
    scale_jitter: tuple[float, float] = (0.85, 1.15),
    noise_std: float = 0.02,
    grayscale: bool = False,
    allow_synthetic_fallback: bool = False,
    include_examples: bool = True,
    split_manifest_path: str | Path | None = None,
    persist_split_manifest: bool = False,
) -> DatasetInspection:
    """Inspect prepared or flat-folder datasets without mutating disk files."""
    warnings_list: list[str] = []
    root = Path(data_dir) if data_dir is not None else None

    if root is not None and root.is_dir():
        train_dir = root / "train"
        val_dir = root / "val"
        if train_dir.is_dir() and val_dir.is_dir():
            records_by_split: dict[str, list[DatasetRecord]] = {
                "train": [],
                "val": [],
                "test": [],
            }
            present: set[str] = set()
            aliased: set[str] = set()
            for split in ("train", "val", "test"):
                split_dir = root / split
                if not split_dir.is_dir():
                    continue
                for class_dir in sorted(
                    (d for d in split_dir.iterdir() if d.is_dir()),
                    key=lambda p: p.name.lower(),
                ):
                    raw_name = class_dir.name
                    canonical = CLASS_FOLDER_ALIASES.get(raw_name, raw_name)
                    if canonical != raw_name:
                        aliased.add(f"{raw_name} -> {canonical}")
                    if not is_valid_class(canonical):
                        warnings_list.append(
                            f"Ignored unsupported class folder '{raw_name}' in {split}/."
                        )
                        continue
                    files = _scan_image_files(class_dir)
                    if not files:
                        continue
                    present.add(canonical)
                    for idx, path in enumerate(files):
                        records_by_split[split].append(
                            DatasetRecord(
                                sample_id=_sample_id_for(canonical, split, idx, path.name),
                                label=canonical,
                                split=split,
                                path=path,
                            )
                        )
            for alias_msg in sorted(aliased):
                warnings_list.append(f"Normalized folder '{alias_msg}' in memory.")
            if records_by_split["train"] and records_by_split["val"]:
                classes = _canonical_class_order(present)
                summary = _build_dataset_summary(
                    records_by_split,
                    classes,
                    rotation=rotation,
                    scale_jitter=scale_jitter,
                    noise_std=noise_std,
                    grayscale=grayscale,
                    seed=seed,
                    include_examples=include_examples,
                )
                return DatasetInspection(
                    available=True,
                    dataset_source="prepared_split",
                    classes=classes,
                    records_by_split=records_by_split,
                    warnings=warnings_list,
                    summary=summary,
                )

        # Check flat per-class folder layout (e.g. TrainingDataset/)
        manifest_file = Path(split_manifest_path) if split_manifest_path is not None else None
        manifest_assignments: dict[str, str] | None = (
            _load_split_manifest(manifest_file) if manifest_file is not None else None
        )
        manifest_before = dict(manifest_assignments) if manifest_assignments is not None else None
        records_by_split = {"train": [], "val": [], "test": []}
        present = set()
        aliased = set()
        for class_dir in sorted(
            (d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")),
            key=lambda p: p.name.lower(),
        ):
            raw_name = class_dir.name
            canonical = CLASS_FOLDER_ALIASES.get(raw_name, raw_name)
            if canonical != raw_name:
                aliased.add(f"{raw_name} -> {canonical}")
            if not is_valid_class(canonical):
                warnings_list.append(f"Ignored unsupported folder '{raw_name}'.")
                continue
            files = _scan_image_files(class_dir)
            if not files:
                continue
            present.add(canonical)
            tr, va, te = _split_flat_class_files(
                files, canonical, seed, manifest_assignments=manifest_assignments
            )
            for split_name, split_files in (("train", tr), ("val", va), ("test", te)):
                for idx, path in enumerate(split_files):
                    records_by_split[split_name].append(
                        DatasetRecord(
                            sample_id=_sample_id_for(canonical, split_name, idx, path.name),
                            label=canonical,
                            split=split_name,
                            path=path,
                        )
                    )
        if (
            persist_split_manifest
            and manifest_file is not None
            and manifest_assignments is not None
            and manifest_assignments != manifest_before
        ):
            _save_split_manifest(manifest_file, manifest_assignments)
        for alias_msg in sorted(aliased):
            warnings_list.append(f"Normalized folder '{alias_msg}' in memory.")
        if records_by_split["train"] and records_by_split["val"]:
            classes = _canonical_class_order(present)
            if len(classes) == len(CLASS_IDS):
                warnings_list.append(
                    "Split flat class folders deterministically (70/20/10) "
                    "without modifying source files."
                )
            summary = _build_dataset_summary(
                records_by_split,
                classes,
                rotation=rotation,
                scale_jitter=scale_jitter,
                noise_std=noise_std,
                grayscale=grayscale,
                seed=seed,
                include_examples=include_examples,
            )
            return DatasetInspection(
                available=True,
                dataset_source="flat_folder",
                classes=classes,
                records_by_split=records_by_split,
                warnings=warnings_list,
                summary=summary,
            )

    if allow_synthetic_fallback:
        records_by_split = {"train": [], "val": [], "test": []}
        classes = list(CLASS_IDS)
        for label in classes:
            for idx in range(4):
                records_by_split["train"].append(
                    DatasetRecord(
                        sample_id=_sample_id_for(label, "train", idx, f"syn_{idx}"),
                        label=label,
                        split="train",
                        synthetic_variant=idx,
                    )
                )
            records_by_split["val"].append(
                DatasetRecord(
                    sample_id=_sample_id_for(label, "val", 0, "syn_val_0"),
                    label=label,
                    split="val",
                    synthetic_variant=10,
                )
            )
            records_by_split["test"].append(
                DatasetRecord(
                    sample_id=_sample_id_for(label, "test", 0, "syn_test_0"),
                    label=label,
                    split="test",
                    synthetic_variant=20,
                )
            )
        warnings_list.append(
            "Using synthetic classroom sketches because no drawing dataset directory was found."
        )
        summary = _build_dataset_summary(
            records_by_split,
            classes,
            rotation=rotation,
            scale_jitter=scale_jitter,
            noise_std=noise_std,
            grayscale=grayscale,
            seed=seed,
            include_examples=include_examples,
        )
        return DatasetInspection(
            available=True,
            dataset_source="synthetic_demo",
            classes=classes,
            records_by_split=records_by_split,
            warnings=warnings_list,
            summary=summary,
        )

    return DatasetInspection(
        available=False,
        dataset_source="unavailable",
        classes=list(CLASS_IDS),
        records_by_split={"train": [], "val": [], "test": []},
        warnings=warnings_list,
        summary=None,
    )


def _clean_for_training(img: Image.Image, *, max_dim: int = 512) -> Image.Image:
    """Match live 640x480 webcam + clean_image lighting before saving training PNGs."""
    try:
        import cv2

        from solaria_vision.clean import CleaningConfig, _normalize_lighting, clean_image
    except ImportError:
        out = img.copy()
        if max_dim > 0 and max(out.size) > max_dim:
            out.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        return out

    w, h = img.size
    scale = min(1.0, min(640.0 / max(w, 1), 480.0 / max(h, 1)))
    bgr = cv2.cvtColor(np.asarray(img, dtype=np.uint8), cv2.COLOR_RGB2BGR)
    if scale < 1.0:
        bgr = cv2.resize(
            bgr,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    output_size = min(512, max_dim) if max_dim > 0 else 512
    cleaned = clean_image(bgr, CleaningConfig(output_size=output_size))
    if cleaned.quality.passed and cleaned.image is not None:
        return Image.fromarray(cv2.cvtColor(cleaned.image, cv2.COLOR_BGR2RGB))

    # Non-fatal fallback for training samples that trip a live quality gate: keep aspect ratio
    # and apply the same lighting normalization so paper brightness still matches live scans.
    normalized = _normalize_lighting(bgr)
    out = Image.fromarray(cv2.cvtColor(normalized, cv2.COLOR_BGR2RGB))
    if max_dim > 0 and max(out.size) > max_dim:
        out.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    return out


def materialize_split_dir(
    inspection: DatasetInspection,
    target_dir: Path,
    *,
    max_dim: int = 512,
    apply_cleaning: bool = True,
) -> Path:
    """Write normalized train/val/test PNG copies into a temporary directory."""
    for split, records in inspection.records_by_split.items():
        for idx, rec in enumerate(records):
            dest_dir = target_dir / split / rec.label
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"{idx:04d}_{rec.sample_id}.png"
            img = load_record_image(rec)
            if apply_cleaning:
                img = _clean_for_training(img, max_dim=max_dim)
            elif max_dim > 0 and max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            img.save(dest, format="PNG")
    return target_dir


def select_tracked_samples(
    inspection: DatasetInspection,
    *,
    seed: int = 42,
    limit: int = 10,
) -> tuple[list[dict[str, object]], list[DatasetRecord]]:
    """Select up to 1 fixed validation drawing per class for epoch-by-epoch tracking."""
    by_class: dict[str, list[DatasetRecord]] = defaultdict(list)
    for rec in inspection.records_by_split.get("val", []):
        by_class[rec.label].append(rec)

    rng = random.Random(f"tracked:{seed}")
    selected_records: list[DatasetRecord] = []
    tracked_payload: list[dict[str, object]] = []
    for label in inspection.classes:
        candidates = list(by_class.get(label, []))
        if not candidates:
            continue
        rng.shuffle(candidates)
        chosen = candidates[0]
        selected_records.append(chosen)
        tracked_payload.append(
            {
                "sample_id": chosen.sample_id,
                "true_label": chosen.label,
                "display_name": display_name(chosen.label),
                "thumbnail": encode_thumbnail(load_record_image(chosen)),
            }
        )
        if len(selected_records) >= limit:
            break
    return tracked_payload, selected_records


def _confusion_matrix_list(targets: list[int], predictions: list[int], n: int) -> list[list[int]]:
    matrix = [[0] * n for _ in range(n)]
    for t, p in zip(targets, predictions):
        if 0 <= t < n and 0 <= p < n:
            matrix[t][p] += 1
    return matrix


def build_evaluation_payload(
    *,
    epoch: int,
    targets: list[int],
    predictions: list[int],
    confidences: list[float],
    top3_list: list[list[dict[str, object]]],
    val_loss: float,
    classes: list[str],
    val_records: list[DatasetRecord] | None = None,
    source_classes: list[str] | None = None,
) -> dict[str, object]:
    """Compute canonical evaluation metrics, confusion matrix, and misclassified samples."""
    src_classes = list(source_classes) if source_classes is not None else list(classes)
    target_idx_by_label = {label: idx for idx, label in enumerate(classes)}
    remap = {
        i: target_idx_by_label[label]
        for i, label in enumerate(src_classes)
        if label in target_idx_by_label
    }

    mapped_targets = [remap[t] for t in targets if t in remap]
    mapped_preds = [remap[p] for p in predictions if p in remap]
    n = len(classes)
    matrix = _confusion_matrix_list(mapped_targets, mapped_preds, n)

    per_class: list[dict[str, object]] = []
    f1_values: list[float] = []
    for i, label in enumerate(classes):
        support = int(sum(matrix[i]))
        tp = int(matrix[i][i])
        fp = int(sum(matrix[row][i] for row in range(n)) - tp)
        fn = int(support - tp)
        acc = (tp / support) if support else 0.0
        precision = (tp / (tp + fp)) if (tp + fp) else 0.0
        recall = (tp / (tp + fn)) if (tp + fn) else 0.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        f1_values.append(f1)
        per_class.append(
            {
                "label": label,
                "display_name": display_name(label),
                "support": support,
                "accuracy": round(acc, 4),
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "f1": round(f1, 4),
            }
        )

    total_samples = sum(sum(row) for row in matrix)
    total_correct = sum(matrix[i][i] for i in range(n))
    accuracy = float(total_correct / max(total_samples, 1))
    macro_f1 = float(sum(f1_values) / max(len(f1_values), 1))

    coverage_vs_accuracy: list[dict[str, float | int | None]] = []
    total_count = len(confidences)
    for threshold in (0.5, 0.6, 0.7, 0.8, 0.9):
        accepted_indices = [idx for idx, conf in enumerate(confidences) if float(conf) >= threshold]
        accepted_count = len(accepted_indices)
        if accepted_count == 0:
            coverage_vs_accuracy.append(
                {
                    "threshold": threshold,
                    "accepted_count": 0,
                    "total_count": total_count,
                    "accepted_fraction": 0.0,
                    "accepted_accuracy": None,
                }
            )
            continue
        accepted_correct = sum(
            1 for idx in accepted_indices if predictions[idx] == targets[idx]
        )
        coverage_vs_accuracy.append(
            {
                "threshold": threshold,
                "accepted_count": accepted_count,
                "total_count": total_count,
                "accepted_fraction": round(accepted_count / max(total_count, 1), 4),
                "accepted_accuracy": round(accepted_correct / accepted_count, 4),
            }
        )

    total_misclassified = sum(1 for t_idx, p_idx in zip(targets, predictions) if t_idx != p_idx)
    misclassified: list[dict[str, object]] = []
    if val_records is not None:
        for idx, (t_idx, p_idx) in enumerate(zip(targets, predictions)):
            if t_idx == p_idx or idx >= len(val_records):
                continue
            rec = val_records[idx]
            misclassified.append(
                {
                    "sample_id": rec.sample_id,
                    "true_label": src_classes[t_idx],
                    "predicted_label": src_classes[p_idx],
                    "confidence": round(min(1.0, max(0.0, float(confidences[idx]))), 4),
                    "top3": [
                        {
                            "label": str(item["label"]),
                            "confidence": round(
                                min(1.0, max(0.0, float(item["confidence"]))), 4
                            ),
                        }
                        for item in top3_list[idx][:3]
                    ],
                    "thumbnail": encode_thumbnail(load_record_image(rec)),
                }
            )
            if len(misclassified) >= 12:
                break

    return {
        "epoch": epoch,
        "accuracy": round(accuracy, 4),
        "macro_f1": round(macro_f1, 4),
        "val_loss": round(float(val_loss), 4),
        "classes": list(classes),
        "confusion_matrix": matrix,
        "per_class": per_class,
        "coverage_vs_accuracy": coverage_vs_accuracy,
        "total_misclassified": total_misclassified,
        "misclassified_samples": misclassified,
    }


def compute_readiness_tier(
    *,
    mock: bool,
    run_id: str | None,
    train_images: int | None,
    test_accuracy: float | None,
    test_count: int | None,
) -> dict[str, object]:
    """Compute server-side Decision 8 readiness tier from the unseen test score."""
    clean_run_id = run_id if isinstance(run_id, str) and run_id else None
    clean_train = (
        int(train_images)
        if type(train_images) is int and train_images >= 0
        else None
    )
    clean_count = (
        int(test_count)
        if type(test_count) is int and test_count > 0
        else None
    )
    clean_acc: float | None = None
    if (
        not isinstance(test_accuracy, bool)
        and isinstance(test_accuracy, (int, float))
        and math.isfinite(float(test_accuracy))
        and 0.0 <= float(test_accuracy) <= 1.0
    ):
        clean_acc = round(float(test_accuracy), 4)

    test_correct: int | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    if clean_acc is not None and clean_count is not None:
        test_correct = max(0, min(clean_count, round(clean_acc * clean_count)))
        ci_low, ci_high = wilson_ci(test_correct, clean_count)

    if mock or clean_acc is None or clean_count is None or clean_acc < 0.20:
        tier = "not_ready"
        label = "Not ready"
        guidance = "Use Demo mode or review every scan yourself."
    elif clean_count >= 50 and clean_acc >= 0.60:
        tier = "ready"
        label = "Ready"
        guidance = "Suggestions are usually right, and you still review every scan."
    else:
        tier = "experimental"
        label = "Experimental"
        guidance = "Expect to correct many scans."

    return {
        "mock": bool(mock),
        "run_id": clean_run_id,
        "train_images": clean_train,
        "test_correct": test_correct,
        "test_count": clean_count,
        "test_accuracy": clean_acc,
        "ci_low": ci_low,
        "ci_high": ci_high,
        "min_unseen_for_ready": 50,
        "tier": tier,
        "label": label,
        "ready": tier == "ready",
        "teacher_guidance": guidance,
    }


def readiness_from_run(run_doc: dict[str, object]) -> dict[str, object]:
    """Derive Decision 8 readiness tier from a training run document."""
    is_mock = run_doc.get("mode") != "real"
    run_id = run_doc.get("run_id")
    train_images: int | None = None
    summary = run_doc.get("dataset_summary")
    if isinstance(summary, dict):
        splits = summary.get("splits")
        if isinstance(splits, dict) and type(splits.get("train")) is int:
            train_images = int(splits["train"])

    test_accuracy: float | None = None
    test_count: int | None = None
    test_eval = run_doc.get("test_evaluation")
    if isinstance(test_eval, dict):
        raw_acc = test_eval.get("accuracy")
        if not isinstance(raw_acc, bool) and isinstance(raw_acc, (int, float)):
            test_accuracy = float(raw_acc)
        if type(test_eval.get("sample_count")) is int:
            test_count = int(test_eval["sample_count"])
        elif isinstance(test_eval.get("per_class"), list):
            support_sum = sum(
                int(row["support"])
                for row in test_eval["per_class"]
                if isinstance(row, dict) and type(row.get("support")) is int
            )
            if support_sum > 0:
                test_count = support_sum

    return compute_readiness_tier(
        mock=is_mock,
        run_id=str(run_id) if isinstance(run_id, str) else None,
        train_images=train_images,
        test_accuracy=test_accuracy,
        test_count=test_count,
    )


def build_initial_run_document(
    *,
    run_id: str,
    mode: str,
    config: TrainConfig,
    pretrained: bool,
    device: str,
    torch_available: bool,
    inspection: DatasetInspection,
    tracked_samples: list[dict[str, object]],
    created_at: str | None = None,
) -> dict[str, object]:
    now = created_at or utc_now_iso()
    return {
        "schema_version": "training_run_v1",
        "run_id": run_id,
        "mode": mode,
        "state": "running",
        "phase": "preparing",
        "phase_explanation": PHASE_EXPLANATIONS["preparing"],
        "created_at": now,
        "started_at": now,
        "finished_at": None,
        "duration_seconds": 0.0,
        "model_ready": False,
        "error": None,
        "config": {
            "backbone": config.backbone,
            "epochs": config.epochs,
            "warmup_epochs": config.warmup_epochs,
            "batch_size": config.batch_size,
            "learning_rate": float(config.learning_rate),
            "fine_tune_learning_rate": float(config.fine_tune_learning_rate),
            "image_size": config.augmentation.image_size,
            "grayscale": bool(config.grayscale),
            "seed": int(config.seed),
            "pretrained": bool(pretrained),
            "early_stopping": bool(getattr(config, "early_stopping", True)),
            "early_stopping_patience": int(getattr(config, "early_stopping_patience", 6)),
            "augmentation": {
                "image_size": config.augmentation.image_size,
                "rotation": config.augmentation.rotation,
                "scale_jitter": list(config.augmentation.scale_jitter),
                "translate": list(getattr(config.augmentation, "translate", (0.0, 0.0))),
                "brightness_jitter": getattr(config.augmentation, "brightness_jitter", 0.0),
                "contrast_jitter": getattr(config.augmentation, "contrast_jitter", 0.0),
                "random_grayscale_prob": getattr(config.augmentation, "random_grayscale_prob", 0.0),
                "noise_std": config.augmentation.noise_std,
            },
        },
        "environment": {
            "device": device,
            "torch_available": bool(torch_available),
            "dataset_source": inspection.dataset_source,
            "dataset_warnings": list(inspection.warnings),
        },
        "dataset_summary": inspection.summary
        or _build_dataset_summary(
            inspection.records_by_split,
            inspection.classes,
            include_examples=False,
        ),
        "tracked_samples": tracked_samples,
        "epochs": [],
        "best_epoch": None,
        "early_stopped": False,
        "stopped_epoch": None,
        "best_evaluation": None,
        "test_evaluation": None,
        "latest_evaluation": None,
    }


def build_status_from_run(run_doc: dict[str, object] | None) -> dict[str, object]:
    if run_doc is None:
        return {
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
    epochs: list[dict[str, object]] = run_doc.get("epochs", [])  # type: ignore[assignment]
    config: dict[str, object] = run_doc.get("config", {})  # type: ignore[assignment]
    total_epochs = int(config.get("epochs", 0))
    current_epoch = int(epochs[-1]["epoch"]) if epochs else 0
    state = str(run_doc.get("state", "idle"))
    phase = run_doc.get("phase")
    val_accuracy: float | None = (
        float(epochs[-1]["val_accuracy"]) if epochs else None
    )
    if state == "completed":
        progress = 1.0
    elif total_epochs > 0:
        progress = round(min(1.0, max(0.0, current_epoch / total_epochs)), 4)
    else:
        progress = 0.0

    best_acc = max((float(ep["val_accuracy"]) for ep in epochs), default=None)
    mode = run_doc.get("mode", "demo")
    if state == "running":
        if phase == "preparing":
            raw_summary = "Preparing classroom drawing dataset"
        elif phase == "warmup":
            raw_summary = (
                f"Warm-up classification layer (Epoch {current_epoch} of {total_epochs})"
            )
        elif phase == "evaluating":
            raw_summary = (
                f"Evaluating validation drawings (Epoch {current_epoch} of {total_epochs})"
            )
        else:
            raw_summary = (
                f"Fine-tuning planet details (Epoch {current_epoch} of {total_epochs})"
            )
    elif state == "completed":
        pct = f"{round(best_acc * 100)}%" if best_acc is not None else ""
        if mode == "demo":
            raw_summary = (
                f"Classroom demo finished ({pct} val accuracy)"
                if pct
                else "Classroom demo finished"
            )
        else:
            raw_summary = (
                f"Model training complete ({pct} val accuracy)"
                if pct
                else "Model training complete"
            )
    elif state == "cancelled":
        raw_summary = "Training stopped early"
    elif state == "failed":
        raw_summary = "Training stopped due to an error"
    else:
        raw_summary = None

    return {
        "api_version": "api_v1",
        "state": state,
        "run_id": run_doc.get("run_id"),
        "phase": phase,
        "epoch": current_epoch,
        "total_epochs": total_epochs,
        "progress": progress,
        "val_accuracy": round(val_accuracy, 4) if val_accuracy is not None else None,
        "model_ready": bool(run_doc.get("model_ready", False)),
        "summary": clip_summary(raw_summary),
    }


def summarize_run(run_doc: dict[str, object]) -> dict[str, object]:
    epochs: list[dict[str, object]] = run_doc.get("epochs", [])  # type: ignore[assignment]
    config: dict[str, object] = run_doc.get("config", {})  # type: ignore[assignment]
    env: dict[str, object] = run_doc.get("environment", {})  # type: ignore[assignment]
    best_acc = max((float(ep["val_accuracy"]) for ep in epochs), default=None)
    best_f1 = max((float(ep["val_macro_f1"]) for ep in epochs), default=None)
    test_eval = run_doc.get("test_evaluation")
    test_acc = (
        round(float(test_eval["accuracy"]), 4)
        if isinstance(test_eval, dict) and test_eval.get("accuracy") is not None
        else None
    )
    return {
        "run_id": run_doc["run_id"],
        "mode": run_doc["mode"],
        "state": run_doc["state"],
        "phase": run_doc.get("phase"),
        "backbone": config.get("backbone", "mobilenet_v3_small"),
        "dataset_source": env.get("dataset_source", "synthetic_demo"),
        "epoch": int(epochs[-1]["epoch"]) if epochs else 0,
        "total_epochs": int(config.get("epochs", 0)),
        "best_val_accuracy": round(best_acc, 4) if best_acc is not None else None,
        "best_val_macro_f1": round(best_f1, 4) if best_f1 is not None else None,
        "test_accuracy": test_acc,
        "created_at": run_doc["created_at"],
        "duration_seconds": round(float(run_doc.get("duration_seconds", 0.0)), 3),
        "model_ready": bool(run_doc.get("model_ready", False)),
    }


def _demo_confusion_pair(label: str) -> str:
    pairs = {
        "earth": "neptune",
        "moon": "mercury",
        "mercury": "moon",
        "venus": "jupiter",
        "mars": "sun",
        "jupiter": "saturn",
        "saturn": "jupiter",
        "uranus": "neptune",
        "neptune": "uranus",
        "sun": "venus",
    }
    return pairs.get(label, "earth")


def _simulate_sample_probs(
    classes: list[str],
    true_label: str,
    target_accuracy: float,
    rng: random.Random,
    *,
    force_correct: bool | None = None,
) -> tuple[int, float, list[dict[str, object]]]:
    true_idx = classes.index(true_label)
    rival_label = _demo_confusion_pair(true_label)
    rival_idx = (
        classes.index(rival_label) if rival_label in classes else (true_idx + 1) % len(classes)
    )
    other_indices = [i for i in range(len(classes)) if i not in {true_idx, rival_idx}]
    third_idx = rng.choice(other_indices) if other_indices else rival_idx

    is_correct = (
        force_correct if force_correct is not None else (rng.random() < target_accuracy)
    )
    if is_correct:
        p_true = min(0.97, max(0.38, target_accuracy * 0.85 + rng.uniform(-0.08, 0.14)))
        p_rival = min(1.0 - p_true - 0.02, max(0.02, (1.0 - p_true) * 0.55))
    else:
        p_rival = min(0.72, max(0.34, 0.42 + rng.uniform(-0.06, 0.18)))
        p_true = min(p_rival - 0.03, max(0.12, p_rival * rng.uniform(0.45, 0.85)))

    remaining = max(0.0, 1.0 - p_true - p_rival)
    weights = [rng.uniform(0.2, 1.0) for _ in range(len(classes))]
    probs = [0.0] * len(classes)
    probs[true_idx] = p_true
    probs[rival_idx] = p_rival
    rest_indices = [i for i in range(len(classes)) if i not in {true_idx, rival_idx}]
    if rest_indices:
        denom = sum(weights[i] for i in rest_indices) or 1.0
        for i in rest_indices:
            probs[i] = remaining * (weights[i] / denom)
    else:
        probs[third_idx] += remaining

    ranked = sorted(range(len(classes)), key=lambda i: (-probs[i], i))
    pred_idx = ranked[0]
    top3 = [
        {"label": classes[i], "confidence": round(float(probs[i]), 4)}
        for i in ranked[: min(3, len(classes))]
    ]
    return pred_idx, round(float(probs[pred_idx]), 4), top3


def run_demo_training(
    run_doc: dict[str, object],
    inspection: DatasetInspection,
    *,
    step_delay_ms: int = 650,
    cancel_event: threading.Event | None = None,
    on_update: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    """Execute a PyTorch-free classroom demo training run with realistic live telemetry."""
    started_mono = time.monotonic()
    config: dict[str, object] = run_doc["config"]  # type: ignore[assignment]
    total_epochs = int(config["epochs"])
    warmup_epochs = int(config["warmup_epochs"])
    seed = int(config["seed"])
    lr = float(config["learning_rate"])
    ft_lr = float(config["fine_tune_learning_rate"])
    classes = list(inspection.classes)
    val_records = list(inspection.records_by_split.get("val", []))
    tracked_samples: list[dict[str, object]] = run_doc[
        "tracked_samples"
    ]  # type: ignore[assignment]
    tracked_ids = {s["sample_id"] for s in tracked_samples}
    rng = random.Random(seed)

    def emit() -> None:
        run_doc["duration_seconds"] = round(time.monotonic() - started_mono, 3)
        if on_update is not None:
            on_update(run_doc)

    def wait_step() -> None:
        if step_delay_ms > 0:
            if cancel_event is not None:
                if cancel_event.wait(step_delay_ms / 1000.0):
                    raise TrainingCancelled("Training cancelled by user.")
            else:
                time.sleep(step_delay_ms / 1000.0)
        if cancel_event is not None and cancel_event.is_set():
            raise TrainingCancelled("Training cancelled by user.")

    try:
        emit()
        wait_step()
        best_acc = -1.0
        best_loss = float("inf")
        best_epoch: int | None = None

        for epoch_num in range(1, total_epochs + 1):
            if cancel_event is not None and cancel_event.is_set():
                raise TrainingCancelled("Training cancelled by user.")
            ep_started = time.monotonic()
            phase = "warmup" if epoch_num <= warmup_epochs else "fine_tuning"
            current_lr = lr if phase == "warmup" else ft_lr
            run_doc["phase"] = phase
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS[phase]
            emit()

            wait_step()

            progress_frac = epoch_num / max(total_epochs, 1)
            curve = 1.0 - math.exp(-2.6 * progress_frac)
            target_val_acc = min(0.94, max(0.22, 0.24 + 0.68 * curve + rng.uniform(-0.02, 0.02)))
            train_acc = min(
                0.98, max(target_val_acc, target_val_acc + 0.05 + rng.uniform(0.0, 0.03))
            )
            val_loss = max(0.18, 2.25 * math.exp(-1.75 * progress_frac) + rng.uniform(-0.04, 0.04))
            train_loss = max(0.12, val_loss * 0.86 + rng.uniform(-0.03, 0.03))

            targets: list[int] = []
            predictions: list[int] = []
            confidences: list[float] = []
            top3_all: list[list[dict[str, object]]] = []
            sample_preds_by_id: dict[str, dict[str, object]] = {}

            for rec in val_records:
                true_idx = classes.index(rec.label)
                pred_idx, conf, top3 = _simulate_sample_probs(
                    classes, rec.label, target_val_acc, rng
                )
                targets.append(true_idx)
                predictions.append(pred_idx)
                confidences.append(conf)
                top3_all.append(top3)
                if rec.sample_id in tracked_ids:
                    sample_preds_by_id[rec.sample_id] = {
                        "sample_id": rec.sample_id,
                        "predicted_label": classes[pred_idx],
                        "confidence": conf,
                        "correct": pred_idx == true_idx,
                        "top3": top3,
                    }

            # Ensure all tracked samples have a prediction even if not in val_records
            for sample in tracked_samples:
                sid = str(sample["sample_id"])
                if sid not in sample_preds_by_id:
                    t_label = str(sample["true_label"])
                    true_idx = classes.index(t_label)
                    pred_idx, conf, top3 = _simulate_sample_probs(
                        classes, t_label, target_val_acc, rng
                    )
                    sample_preds_by_id[sid] = {
                        "sample_id": sid,
                        "predicted_label": classes[pred_idx],
                        "confidence": conf,
                        "correct": pred_idx == true_idx,
                        "top3": top3,
                    }

            run_doc["phase"] = "evaluating"
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS["evaluating"]

            eval_payload = build_evaluation_payload(
                epoch=epoch_num,
                targets=targets,
                predictions=predictions,
                confidences=confidences,
                top3_list=top3_all,
                val_loss=val_loss,
                classes=classes,
                val_records=val_records,
            )
            actual_val_acc = float(eval_payload["accuracy"])
            actual_val_loss = float(eval_payload["val_loss"])
            is_best = actual_val_acc > best_acc or (
                actual_val_acc == best_acc and actual_val_loss < best_loss
            )
            if is_best:
                best_acc = actual_val_acc
                best_loss = actual_val_loss
                best_epoch = epoch_num
                run_doc["best_evaluation"] = eval_payload

            epoch_record = {
                "epoch": epoch_num,
                "phase": phase,
                "learning_rate": current_lr,
                "train_loss": round(train_loss, 4),
                "train_accuracy": round(train_acc, 4),
                "val_loss": float(eval_payload["val_loss"]),
                "val_accuracy": actual_val_acc,
                "val_macro_f1": float(eval_payload["macro_f1"]),
                "duration_seconds": round(max(0.001, time.monotonic() - ep_started), 3),
                "is_best": is_best,
                "sample_predictions": [
                    sample_preds_by_id[str(s["sample_id"])] for s in tracked_samples
                ],
            }
            epochs_list: list[dict[str, object]] = run_doc["epochs"]  # type: ignore[assignment]
            epochs_list.append(epoch_record)
            run_doc["best_epoch"] = best_epoch
            run_doc["latest_evaluation"] = eval_payload
            run_doc["phase"] = phase
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS[phase]
            emit()

        run_doc["state"] = "completed"
        run_doc["phase"] = "completed"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["completed"]
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = False
        emit()
        return run_doc
    except TrainingCancelled:
        run_doc["state"] = "cancelled"
        run_doc["phase"] = "cancelled"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["cancelled"]
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = False
        emit()
        return run_doc
    except Exception as exc:  # noqa: BLE001 -- record unexpected demo worker error in run telemetry
        run_doc["state"] = "failed"
        run_doc["phase"] = "failed"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["failed"]
        run_doc["error"] = sanitize_error_message(exc)
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = False
        emit()
        return run_doc
