from __future__ import annotations

import csv
import json
import math
import random
import shutil
import warnings
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageEnhance

torch = pytest.importorskip("torch")
from torchvision import transforms

from solaria_classifier import train as train_module
from solaria_classifier.config import SPLIT_RATIOS, AugmentationConfig, TrainConfig
from solaria_classifier.data import (
    IMAGENET_MEAN,
    IMAGENET_STD,
    DatasetBundle,
    PadToSquareResize,
    _prepare_split_assignment,
    _transform,
    build_datasets,
    prepare_dataset_from_manifest,
    test_loader,
)
from solaria_classifier.evaluate import evaluate_test
from solaria_classifier.model import create_backbone


def _patterned_image(seed: int, size: int = 32) -> Image.Image:
    """Create a deterministic high-entropy 8x8-block pattern with a distinct perceptual hash."""
    rng = random.Random(seed)
    grid = np.zeros((size, size, 3), dtype=np.uint8)
    step = size // 8
    for gy in range(8):
        for gx in range(8):
            val = 240 if rng.random() > 0.5 else 15
            grid[gy * step : (gy + 1) * step, gx * step : (gx + 1) * step] = (
                val,
                (val + (seed * 17)) % 256,
                (val + (seed * 31)) % 256,
            )
    return Image.fromarray(grid, mode="RGB")


def _write_clean_three_split_dataset(
    root: Path,
    *,
    splits: tuple[str, ...] = ("train", "val", "test"),
    classes: tuple[str, ...] = ("earth", "mars"),
    per_class: int = 1,
) -> dict[str, list[Path]]:
    created: dict[str, list[Path]] = {split: [] for split in splits}
    seed = 100
    for split in splits:
        for label in classes:
            directory = root / split / label
            directory.mkdir(parents=True, exist_ok=True)
            for idx in range(per_class):
                seed += 1
                path = directory / f"{split}_{label}_{idx}.png"
                _patterned_image(seed).save(path)
                created[split].append(path)
    return created


def _write_manifest(
    raw_dir: Path,
    rows: list[tuple[str, str, str]],
) -> Path:
    manifest = raw_dir / "manifest.csv"
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["file", "class", "participant_code"])
        writer.writerows(rows)
    return manifest


def test_split_ratios_constant() -> None:
    assert SPLIT_RATIOS == {"train": 0.7, "val": 0.2, "test": 0.1}


def test_prepare_dataset_70_20_10_participant_disjoint_and_manifest(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    classes = ("earth", "mars", "moon", "sun")
    rows: list[tuple[str, str, str]] = []
    img_seed = 1000
    expected_by_participant: dict[str, list[str]] = {}
    for p_idx in range(20):
        participant = f"P{p_idx:02d}"
        drawing_count = 2 + (p_idx % 4)
        expected_by_participant[participant] = []
        for d_idx in range(drawing_count):
            img_seed += 1
            cls = classes[(p_idx + d_idx) % len(classes)]
            filename = f"{participant}_{d_idx}_{cls}.png"
            _patterned_image(img_seed).save(raw_dir / filename)
            rows.append((filename, cls, participant))
            expected_by_participant[participant].append(filename)

    manifest = _write_manifest(raw_dir, rows)
    out_dir = tmp_path / "prepared"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        payload = prepare_dataset_from_manifest(manifest, out_dir, seed=42)

    leakage_warnings = [str(w.message) for w in caught if "leakage" in str(w.message).lower()]
    assert leakage_warnings == []

    assert payload["split_ratios"] == {"train": 0.7, "val": 0.2, "test": 0.1}
    manifest_json = json.loads((out_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
    assert manifest_json["split_ratios"] == {"train": 0.7, "val": 0.2, "test": 0.1}

    split_by_participant: dict[str, str] = payload["split_by_participant"]  # type: ignore[assignment]
    train_p = {p for p, s in split_by_participant.items() if s == "train"}
    val_p = {p for p, s in split_by_participant.items() if s == "val"}
    test_p = {p for p, s in split_by_participant.items() if s == "test"}

    assert (len(train_p), len(val_p), len(test_p)) == (14, 4, 2)
    assert train_p.isdisjoint(val_p)
    assert train_p.isdisjoint(test_p)
    assert val_p.isdisjoint(test_p)

    # Every file for a participant must land strictly in that participant's split.
    for participant, filenames in expected_by_participant.items():
        assigned = split_by_participant[participant]
        for filename in filenames:
            matches = list((out_dir / assigned).rglob(filename))
            assert len(matches) == 1
            for other in ("train", "val", "test"):
                if other != assigned:
                    assert list((out_dir / other).rglob(filename)) == []


@pytest.mark.parametrize("participant_count", [1, 2])
def test_prepare_dataset_rejects_fewer_than_three_participants(
    tmp_path: Path, participant_count: int
) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    rows: list[tuple[str, str, str]] = []
    for idx in range(participant_count):
        filename = f"p{idx}.png"
        _patterned_image(500 + idx).save(raw_dir / filename)
        rows.append((filename, "earth", f"P{idx}"))
    manifest = _write_manifest(raw_dir, rows)

    with pytest.raises(ValueError, match="at least 3 distinct participants"):
        prepare_dataset_from_manifest(manifest, tmp_path / "out", seed=42)


@pytest.mark.parametrize("total", [3, 4, 5, 6, 10, 20])
def test_split_assignment_guarantees_all_three_splits_non_empty(total: int) -> None:
    participants = [f"P{i:02d}" for i in range(total)]
    assignment = _prepare_split_assignment(participants, seed=7)
    assert set(assignment.keys()) == set(participants)
    split_counts = {split: sum(v == split for v in assignment.values()) for split in ("train", "val", "test")}
    assert all(count >= 1 for count in split_counts.values())
    assert sum(split_counts.values()) == total


def test_missing_test_split_fails_require_test_and_final_evaluation(tmp_path: Path) -> None:
    _write_clean_three_split_dataset(tmp_path, splits=("train", "val"))
    aug = AugmentationConfig(image_size=16)

    with pytest.raises(FileNotFoundError, match="Required test split directory not found"):
        build_datasets(tmp_path, aug)

    bundle = build_datasets(tmp_path, aug, require_test=False)
    assert bundle.test is None

    with pytest.raises(ValueError, match="Test split is required"):
        test_loader(bundle, batch_size=2, workers=0)

    model = create_backbone("mobilenet_v3_small", len(bundle.classes), pretrained=False)
    with pytest.raises(ValueError, match="Test split is required"):
        evaluate_test(model, bundle, batch_size=2, workers=0, device=torch.device("cpu"))


def test_evaluate_test_runs_on_held_out_test_split(tmp_path: Path) -> None:
    _write_clean_three_split_dataset(tmp_path, splits=("train", "val", "test"), per_class=2)
    bundle = build_datasets(tmp_path, AugmentationConfig(image_size=32))
    assert bundle.test is not None
    loader = test_loader(bundle, batch_size=2, workers=0)
    assert len(loader.dataset) == 4

    model = create_backbone("mobilenet_v3_small", len(bundle.classes), pretrained=False)
    metrics = evaluate_test(model, bundle, batch_size=2, workers=0, device=torch.device("cpu"))
    assert 0.0 <= float(metrics["accuracy"]) <= 1.0
    assert sum(sum(row) for row in metrics["confusion_matrix"]) == 4


def test_train_never_accesses_test_split(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "runs"
    _write_clean_three_split_dataset(data_dir, splits=("train", "val", "test"), per_class=2)

    class _ForbiddenTestSplit:
        def __len__(self) -> int:
            raise AssertionError("train() must not inspect bundle.test length")

        def __getitem__(self, index: int):
            raise AssertionError("train() must not read samples from bundle.test")

    real_build = train_module.build_datasets

    def _guarded_build(*args, **kwargs) -> DatasetBundle:
        bundle = real_build(*args, **kwargs)
        assert bundle.test is not None
        bundle.test = _ForbiddenTestSplit()  # type: ignore[assignment]
        return bundle

    monkeypatch.setattr(train_module, "build_datasets", _guarded_build)
    monkeypatch.setattr(
        train_module,
        "create_backbone",
        lambda name, num_classes: create_backbone(name, num_classes, pretrained=False),
    )

    config = TrainConfig(
        data_dir=str(data_dir),
        output_dir=str(out_dir),
        backbone="mobilenet_v3_small",
        epochs=1,
        warmup_epochs=0,
        batch_size=2,
        augmentation=AugmentationConfig(image_size=32),
    )
    checkpoint = train_module.train(config)
    assert checkpoint.is_file()


@pytest.mark.parametrize(("left", "right"), [("train", "val"), ("train", "test"), ("val", "test")])
def test_exact_duplicate_leakage_warns_for_each_split_pair(
    tmp_path: Path, left: str, right: str
) -> None:
    created = _write_clean_three_split_dataset(tmp_path, splits=("train", "val", "test"), per_class=2)
    src = created[left][0]
    dst = tmp_path / right / src.parent.name / "leaked_exact.png"
    shutil.copyfile(src, dst)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        build_datasets(tmp_path, AugmentationConfig(image_size=16))

    messages = [str(w.message) for w in caught]
    assert any(
        "exact duplicate leakage" in msg and f"between {left} and {right} splits" in msg
        for msg in messages
    ), messages
    for other_left, other_right in (("train", "val"), ("train", "test"), ("val", "test")):
        if (other_left, other_right) != (left, right):
            assert not any(
                f"between {other_left} and {other_right} splits" in msg for msg in messages
            ), messages


@pytest.mark.parametrize(("left", "right"), [("train", "val"), ("train", "test"), ("val", "test")])
def test_near_duplicate_leakage_warns_for_each_split_pair(
    tmp_path: Path, left: str, right: str
) -> None:
    created = _write_clean_three_split_dataset(tmp_path, splits=("train", "val", "test"), per_class=2)
    src = created[left][0]
    # Re-save with a tiny single-pixel tweak so SHA-256 differs while the 8x8 perceptual hash matches.
    with Image.open(src) as image:
        arr = np.array(image)
    arr[0, 0, 0] = (int(arr[0, 0, 0]) + 1) % 256
    dst = tmp_path / right / src.parent.name / "leaked_near.png"
    Image.fromarray(arr, mode="RGB").save(dst)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        build_datasets(tmp_path, AugmentationConfig(image_size=16))

    messages = [str(w.message) for w in caught]
    assert any(
        "near-duplicate leakage" in msg and f"between {left} and {right} splits" in msg
        for msg in messages
    ), messages
    assert not any(
        "exact duplicate leakage" in msg and f"between {left} and {right} splits" in msg
        for msg in messages
    ), messages
    for other_left, other_right in (("train", "val"), ("train", "test"), ("val", "test")):
        if (other_left, other_right) != (left, right):
            assert not any(
                f"between {other_left} and {other_right} splits" in msg for msg in messages
            ), messages


def test_within_split_duplicate_and_class_imbalance_warnings_preserved(tmp_path: Path) -> None:
    created = _write_clean_three_split_dataset(tmp_path, splits=("train", "val", "test"), per_class=1)
    # Create an exact duplicate and severe class imbalance (5 vs 1) strictly inside train.
    train_earth = created["train"][0]
    shutil.copyfile(train_earth, tmp_path / "train" / "earth" / "dup_exact.png")
    for idx in range(3):
        _patterned_image(900 + idx).save(tmp_path / "train" / "earth" / f"extra_{idx}.png")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        build_datasets(tmp_path, AugmentationConfig(image_size=16))

    messages = [str(w.message) for w in caught]
    assert any("Training split contains exact duplicate images." in msg for msg in messages), messages
    assert any("Training split contains near-duplicate images." in msg for msg in messages), messages
    assert any("Severe class imbalance detected in Training split" in msg for msg in messages), messages
    assert not any("Cross-split" in msg for msg in messages), messages


def test_prepare_dataset_warns_on_cross_split_duplicate_images(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    participants = ["P00", "P01", "P02"]
    assignment = _prepare_split_assignment(participants, seed=42)
    by_split = {split: participant for participant, split in assignment.items()}

    shared = _patterned_image(777)
    shared.save(raw_dir / "p_train.png")
    shared.save(raw_dir / "p_test.png")
    _patterned_image(888).save(raw_dir / "p_val.png")
    manifest = _write_manifest(
        raw_dir,
        [
            ("p_train.png", "earth", by_split["train"]),
            ("p_val.png", "earth", by_split["val"]),
            ("p_test.png", "earth", by_split["test"]),
        ],
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        prepare_dataset_from_manifest(manifest, tmp_path / "out", seed=42)

    messages = [str(w.message) for w in caught]
    assert any(
        "exact duplicate leakage" in msg and "between train and test splits" in msg
        for msg in messages
    ), messages


def _pencil_sketch_with_desk_border(variant: str, size: tuple[int, int] = (240, 320)) -> Image.Image:
    """Render distinct thin pencil sketches on white paper with a shared dark desk margin."""
    width, height = size
    img = Image.new("RGB", (width, height), (238, 238, 238))
    draw = ImageDraw.Draw(img)
    # Shared dark desk margin at top/left, which previously caused 8x8 aHash collisions.
    draw.rectangle((0, 0, width, int(height * 0.14)), fill=(35, 35, 35))
    draw.rectangle((0, 0, int(width * 0.08), height), fill=(35, 35, 35))

    cx, cy = int(width * 0.54), int(height * 0.56)
    r = int(min(width, height) * 0.25)
    ink = (55, 55, 55)
    if variant == "circle_continents":
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=ink, width=2)
        draw.line([(cx - 35, cy - 10), (cx - 5, cy - 25), (cx + 15, cy), (cx - 10, cy + 25)], fill=ink, width=2)
    elif variant == "ringed":
        draw.ellipse((cx - r + 10, cy - r + 10, cx + r - 10, cy + r - 10), outline=ink, width=2)
        draw.arc((cx - r - 28, cy - 16, cx + r + 28, cy + 16), start=0, end=360, fill=ink, width=2)
    elif variant == "rays":
        draw.ellipse((cx - r + 12, cy - r + 12, cx + r - 12, cy + r - 12), outline=ink, width=2)
        for angle_deg in range(0, 360, 45):
            rad = math.radians(angle_deg)
            draw.line(
                [
                    (cx + (r - 6) * math.cos(rad), cy + (r - 6) * math.sin(rad)),
                    (cx + (r + 22) * math.cos(rad), cy + (r + 22) * math.sin(rad)),
                ],
                fill=ink,
                width=2,
            )
    elif variant == "craters":
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=ink, width=2)
        for dx, dy, cr in ((-24, -18, 9), (18, -22, 7), (-10, 22, 11), (24, 14, 8)):
            draw.ellipse((cx + dx - cr, cy + dy - cr, cx + dx + cr, cy + dy + cr), outline=ink, width=2)
    else:
        raise ValueError(f"Unknown sketch variant: {variant}")
    return img


def test_sketch_perceptual_signature_no_false_positives_on_similar_paper_borders(
    tmp_path: Path,
) -> None:
    _pencil_sketch_with_desk_border("circle_continents").save(
        _ensure_dir(tmp_path / "train" / "earth") / "tr_earth.jpg", quality=92
    )
    _pencil_sketch_with_desk_border("ringed").save(
        _ensure_dir(tmp_path / "train" / "saturn") / "tr_saturn.jpg", quality=92
    )
    _pencil_sketch_with_desk_border("rays").save(
        _ensure_dir(tmp_path / "val" / "earth") / "va_earth.jpg", quality=92
    )
    _pencil_sketch_with_desk_border("craters").save(
        _ensure_dir(tmp_path / "val" / "saturn") / "va_saturn.jpg", quality=92
    )
    shifted = _pencil_sketch_with_desk_border("rays")
    ImageDraw.Draw(shifted).ellipse((110, 140, 150, 180), outline=(55, 55, 55), width=3)
    shifted.save(_ensure_dir(tmp_path / "test" / "earth") / "te_earth.jpg", quality=92)
    extra = _pencil_sketch_with_desk_border("ringed")
    ImageDraw.Draw(extra).line([(70, 90), (190, 240)], fill=(55, 55, 55), width=3)
    extra.save(_ensure_dir(tmp_path / "test" / "saturn") / "te_saturn.jpg", quality=92)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        build_datasets(tmp_path, AugmentationConfig(image_size=32))

    dup_warnings = [
        str(w.message)
        for w in caught
        if "duplicate" in str(w.message).lower() or "leakage" in str(w.message).lower()
    ]
    assert dup_warnings == []


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_perceptual_signature_catches_reencoded_near_duplicates_and_respects_exif(
    tmp_path: Path,
) -> None:
    _write_clean_three_split_dataset(tmp_path, splits=("train", "val", "test"), per_class=1)
    sketch = _pencil_sketch_with_desk_border("ringed")
    sketch.save(tmp_path / "train" / "earth" / "sketch_orig.png")
    # Brightness-jittered + JPEG-recompressed version in val should still be flagged.
    recompressed = ImageEnhance.Brightness(sketch).enhance(1.12)
    recompressed.save(tmp_path / "val" / "earth" / "sketch_reencoded.jpg", format="JPEG", quality=75)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        build_datasets(tmp_path, AugmentationConfig(image_size=32))

    messages = [str(w.message) for w in caught]
    assert any(
        "near-duplicate leakage" in msg and "between train and val splits" in msg
        for msg in messages
    ), messages

    # Now verify EXIF orientation tag 6 (90 deg CW) is respected: an upright copy matches.
    exif_dir = tmp_path / "exif_case"
    _write_clean_three_split_dataset(exif_dir, splits=("train", "val", "test"), per_class=1)
    upright = _pencil_sketch_with_desk_border("craters", size=(240, 320))
    upright.save(exif_dir / "train" / "mars" / "upright.png")
    rotated_raw = upright.rotate(90, expand=True)
    exif = rotated_raw.getexif()
    exif[274] = 6
    rotated_raw.save(exif_dir / "test" / "mars" / "exif_rotated.jpg", format="JPEG", exif=exif)

    with warnings.catch_warnings(record=True) as exif_caught:
        warnings.simplefilter("always")
        build_datasets(exif_dir, AugmentationConfig(image_size=32))

    exif_messages = [str(w.message) for w in exif_caught]
    assert any(
        "near-duplicate leakage" in msg and "between train and test splits" in msg
        for msg in exif_messages
    ), exif_messages


def test_sketch_friendly_training_transforms_and_eval_parity(tmp_path: Path) -> None:
    train_tf = _transform(
        train=True,
        size=64,
        grayscale=False,
        rotation=12.0,
        scale_jitter=(0.85, 1.15),
        noise_std=0.0,
        line_thickness=0.0,
        brightness_jitter=0.15,
        contrast_jitter=0.15,
        random_grayscale_prob=0.15,
        translate=(0.06, 0.06),
    )
    affine = next(op for op in train_tf.transforms if isinstance(op, transforms.RandomAffine))
    assert tuple(affine.fill) == (245, 245, 245)
    assert affine.translate == (0.06, 0.06)
    assert affine.interpolation == transforms.InterpolationMode.BILINEAR

    jitter = next(op for op in train_tf.transforms if isinstance(op, transforms.ColorJitter))
    assert jitter.brightness == (0.85, 1.15)
    assert jitter.contrast == (0.85, 1.15)

    rgray = next(op for op in train_tf.transforms if isinstance(op, transforms.RandomGrayscale))
    assert rgray.p == pytest.approx(0.15)

    # Rotating a pure-white paper image must not introduce black (0,0,0) border triangles.
    white_paper = Image.new("RGB", (64, 64), (255, 255, 255))
    mean = torch.tensor(IMAGENET_MEAN).view(3, 1, 1)
    std = torch.tensor(IMAGENET_STD).view(3, 1, 1)
    torch.manual_seed(0)
    for _ in range(5):
        out = (train_tf(white_paper) * std + mean).clamp(0.0, 1.0)
        assert float(out.min()) > 0.7

    # When grayscale=True, deterministic 3-channel Grayscale replaces RandomGrayscale.
    gray_tf = _transform(
        train=True,
        size=64,
        grayscale=True,
        rotation=12.0,
        scale_jitter=(0.85, 1.15),
        noise_std=0.0,
        line_thickness=0.0,
    )
    assert not any(isinstance(op, transforms.RandomGrayscale) for op in gray_tf.transforms)
    assert any(isinstance(op, transforms.Grayscale) for op in gray_tf.transforms)

    # Eval transform stays deterministic and aligned with inference.py / export.py bilinear resize.
    eval_tf = _transform(
        train=False,
        size=64,
        grayscale=False,
        rotation=12.0,
        scale_jitter=(0.85, 1.15),
        noise_std=0.02,
        line_thickness=0.2,
        brightness_jitter=0.15,
        contrast_jitter=0.15,
    )
    assert not any(
        isinstance(op, (transforms.RandomAffine, transforms.ColorJitter, transforms.RandomGrayscale))
        for op in eval_tf.transforms
    )
    resize = next(op for op in eval_tf.transforms if isinstance(op, PadToSquareResize))
    assert resize.size == 64
    assert resize.interpolation == Image.Resampling.BILINEAR
    assert resize.fill == (245, 245, 245)

    rect_dark = Image.new("RGB", (160, 80), (20, 20, 20))
    rect_tensor = eval_tf(rect_dark)
    assert rect_tensor.shape == (3, 64, 64)
    rect_rgb = (rect_tensor * std + mean).clamp(0.0, 1.0)
    assert float(rect_rgb[:, :10, :].mean()) > 0.9
    assert float(rect_rgb[:, -10:, :].mean()) > 0.9
    assert float(rect_rgb[:, 24:40, :].mean()) < 0.15

    # build_datasets safely uses getattr defaults on legacy AugmentationConfig-like objects.
    _write_clean_three_split_dataset(tmp_path, splits=("train", "val", "test"), per_class=1)
    minimal_aug = SimpleNamespace(
        image_size=32,
        rotation=10.0,
        scale_jitter=(0.9, 1.1),
        noise_std=0.0,
        line_thickness=0.0,
    )
    bundle = build_datasets(tmp_path, minimal_aug)
    sample_tensor, _ = bundle.train[0]
    assert sample_tensor.shape == (3, 32, 32)
