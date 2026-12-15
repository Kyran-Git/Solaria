"""Fast unit tests for Stage 1 Part B: T10 dataset_audit, T12 writer_eval, and T27 webcam capture."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from solaria_classifier.classes import CLASS_IDS
from solaria_classifier.dataset_audit import audit_dataset, format_audit_summary
from solaria_classifier.writer_eval import (
    build_writer_folds,
    compare_phone_vs_webcam,
    evaluate_writer_cv,
    load_writer_manifest,
    wilson_ci,
)
from solaria_vision import capture as capture_module
from solaria_vision.cli import main as vision_cli_main


def _synthetic_drawing_bgr(width: int = 320, height: int = 240) -> np.ndarray:
    image = np.full((height, width, 3), 245, dtype=np.uint8)
    cx, cy = width // 2, height // 2
    radius = max(20, min(width, height) // 4)
    cv2.circle(image, (cx, cy), radius, (20, 20, 20), 4)
    return image


def _save_jpeg(
    path: Path,
    width: int,
    height: int,
    *,
    with_gps: bool = False,
    copyright_text: str | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    bgr = _synthetic_drawing_bgr(width, height)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    img = Image.fromarray(rgb)
    exif = img.getexif()
    if with_gps:
        exif[34853] = {1: "N", 2: (3.0, 0.0, 0.0)}
    if copyright_text is not None:
        exif[33432] = copyright_text
    if exif:
        img.save(path, format="JPEG", exif=exif)
    else:
        img.save(path, format="JPEG")


def test_audit_dataset_flags_orientation_shortcut_gps_and_copyright(tmp_path: Path) -> None:
    for idx in range(6):
        _save_jpeg(
            tmp_path / "mars" / f"m{idx}.jpg",
            width=240,
            height=360,
            with_gps=(idx == 0),
        )
        _save_jpeg(
            tmp_path / "saturn" / f"s{idx}.jpg",
            width=360,
            height=240,
            copyright_text=("StockVector1977" if idx == 1 else None),
        )

    report = audit_dataset(tmp_path)
    assert report["total_images"] == 12
    assert report["classes"] == ["mars", "saturn"]
    per_class = report["per_class"]
    assert per_class["mars"]["portrait"] == 6
    assert per_class["mars"]["portrait_ratio"] == 1.0
    assert per_class["saturn"]["landscape"] == 6
    assert per_class["saturn"]["portrait_ratio"] == 0.0
    assert report["orientation_shortcuts"]
    assert report["exif_gps_files"] == ["mars/m0.jpg"]
    assert report["exif_copyright_files"] == [
        {"file": "saturn/s1.jpg", "copyright": "StockVector1977"}
    ]
    assert report["clean_summary"]["total"] == 12
    assert report["clean_summary"]["passed"] == 12

    summary = format_audit_summary(report)
    assert "mars/m0.jpg" in summary
    assert "3.0" not in summary  # Never prints GPS coordinates.


def test_audit_dataset_normalizes_the_sun_alias(tmp_path: Path) -> None:
    _save_jpeg(tmp_path / "the_sun" / "sun-1.jpg", width=300, height=300)
    report = audit_dataset(tmp_path)
    assert report["classes"] == ["sun"]
    assert report["per_class"]["sun"]["count"] == 1


def test_wilson_ci_bounds_and_validation() -> None:
    assert wilson_ci(0, 0) == (0.0, 0.0)
    lo, hi = wilson_ci(9, 20)
    assert 0.20 <= lo < 0.45 < hi <= 0.70
    lo0, hi0 = wilson_ci(0, 20)
    assert lo0 == 0.0 and 0.0 < hi0 < 0.25
    lo1, hi1 = wilson_ci(20, 20)
    assert 0.75 < lo1 < 1.0 and hi1 == 1.0
    with pytest.raises(ValueError):
        wilson_ci(21, 20)


def _write_manifest(
    root: Path,
    manifest_name: str,
    writers: list[str],
    classes: list[str],
    *,
    sources: list[str] | None = None,
) -> Path:
    rows: list[dict[str, str]] = []
    source_list = sources or ["phone"]
    for w in writers:
        for cls in classes:
            for src in source_list:
                rel = f"imgs/{cls}/{w}_{cls}_{src}.png"
                img_path = root / rel
                if not img_path.exists():
                    img_path.parent.mkdir(parents=True, exist_ok=True)
                    Image.new("RGB", (16, 16), (200, 200, 200)).save(img_path)
                rows.append(
                    {
                        "file": rel,
                        "class": cls,
                        "writer_code": w,
                        "source": src,
                        "pair_id": f"{w}_{cls}",
                    }
                )
    manifest = root / manifest_name
    with manifest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["file", "class", "writer_code", "source", "pair_id"]
        )
        writer.writeheader()
        writer.writerows(rows)
    return manifest


def test_writer_cv_loo_and_grouped_kfold_strict_disjointness(tmp_path: Path) -> None:
    classes = list(CLASS_IDS[:4])
    manifest_10 = _write_manifest(
        tmp_path / "loo", "manifest.csv", [f"W{i:02d}" for i in range(1, 11)], classes
    )

    seen_disjoint: list[bool] = []

    def stub_eval(train_s, val_s, test_s, cls_list, seed):
        tr_w = {s.writer_code for s in train_s}
        va_w = {s.writer_code for s in val_s}
        te_w = {s.writer_code for s in test_s}
        assert not (tr_w & va_w)
        assert not (tr_w & te_w)
        assert not (va_w & te_w)
        seen_disjoint.append(True)
        return [(s.label if idx % 2 == 0 else cls_list[0], 0.8) for idx, s in enumerate(test_s)]

    loo_report = evaluate_writer_cv(manifest_10, train_and_predict=stub_eval, seed=42)
    assert loo_report["strategy"] == "leave_one_writer_out"
    assert loo_report["n_folds"] == 10
    assert len(seen_disjoint) == 10
    assert loo_report["pooled"]["total"] == 40
    lo, hi = loo_report["pooled"]["wilson_95_ci"]
    assert 0.0 <= lo <= loo_report["pooled"]["accuracy"] <= hi <= 1.0
    assert len(loo_report["per_writer"]) == 10

    # 20 writers -> grouped K-fold (~5 writers per fold -> 4 folds).
    manifest_20 = _write_manifest(
        tmp_path / "kfold", "manifest.csv", [f"W{i:02d}" for i in range(1, 21)], classes
    )
    folds_20 = build_writer_folds(load_writer_manifest(manifest_20), seed=42)
    assert len(folds_20) == 4
    for fold in folds_20:
        assert len(fold.test_writers) == 5
        assert not (set(fold.train_writers) & set(fold.val_writers))
        assert not (set(fold.train_writers) & set(fold.test_writers))
        assert not (set(fold.val_writers) & set(fold.test_writers))


def test_writer_cv_holdout_manifest_and_overlap_rejection(tmp_path: Path) -> None:
    classes = list(CLASS_IDS[:3])
    main_m = _write_manifest(tmp_path, "main.csv", ["W01", "W02", "W03", "W04"], classes)
    hold_m = _write_manifest(tmp_path, "holdout.csv", ["W05", "W06"], classes)
    bad_hold_m = _write_manifest(tmp_path, "bad_holdout.csv", ["W04", "W05"], classes)

    def perfect_stub(train_s, val_s, test_s, cls_list, seed):
        return [(s.label, 0.9) for s in test_s]

    report = evaluate_writer_cv(main_m, train_and_predict=perfect_stub, holdout_manifest=hold_m)
    assert report["holdout"] is not None
    assert report["holdout"]["accuracy"] == 1.0
    assert report["holdout"]["n_writers"] == 2
    assert report["holdout"]["total"] == 6

    with pytest.raises(ValueError, match="shares writer"):
        evaluate_writer_cv(main_m, train_and_predict=perfect_stub, holdout_manifest=bad_hold_m)


def test_writer_manifest_rejects_student_names_and_bad_codes(tmp_path: Path) -> None:
    img = tmp_path / "a.png"
    Image.new("RGB", (16, 16), (255, 255, 255)).save(img)

    bad_header = tmp_path / "names.csv"
    bad_header.write_text(
        "file,class,writer_code,student_name\na.png,earth,W01,Alice\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="forbidden name column"):
        load_writer_manifest(bad_header)

    bad_code = tmp_path / "space.csv"
    bad_code.write_text("file,class,writer_code\na.png,earth,Alice Tan\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid writer_code"):
        load_writer_manifest(bad_code)


def test_new_modules_do_not_eagerly_import_torch() -> None:
    code = (
        "import sys; "
        "import solaria_classifier.dataset_audit; "
        "import solaria_classifier.writer_eval; "
        "assert 'torch' not in sys.modules"
    )
    proc = subprocess.run([sys.executable, "-c", code], check=False, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_capture_camera_sets_640x480_and_discards_warmup_frames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_calls: list[tuple[int, float]] = []
    read_count = 0
    released = False

    class _FakeCamera:
        def isOpened(self) -> bool:
            return True

        def set(self, prop: int, value: float) -> bool:
            set_calls.append((prop, value))
            return True

        def read(self) -> tuple[bool, np.ndarray]:
            nonlocal read_count
            read_count += 1
            return True, np.full((480, 640, 3), read_count * 10, dtype=np.uint8)

        def release(self) -> None:
            nonlocal released
            released = True

    monkeypatch.setattr(capture_module.cv2, "VideoCapture", lambda idx: _FakeCamera())
    frame = capture_module.capture_camera(0, width=640, height=480, warmup_frames=5)

    assert (cv2.CAP_PROP_FRAME_WIDTH, 640.0) in set_calls
    assert (cv2.CAP_PROP_FRAME_HEIGHT, 480.0) in set_calls
    assert read_count == 6
    assert int(frame[0, 0, 0]) == 60
    assert released is True


def test_solaria_clean_cli_writer_coded_exif_free_save(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawing = _synthetic_drawing_bgr(640, 480)
    monkeypatch.setattr(
        "solaria_vision.cli.capture_camera",
        lambda idx, width=640, height=480, warmup_frames=5: drawing,
    )

    out1 = vision_cli_main(
        [
            "--camera",
            "0",
            "--output",
            str(tmp_path),
            "--width",
            "640",
            "--height",
            "480",
            "--warmup-frames",
            "2",
            "--writer-code",
            "W01",
            "--class-label",
            "mars",
        ]
    )
    assert out1 == tmp_path / "mars" / "mars_W01_webcam.png"
    assert out1.is_file()
    with Image.open(out1) as saved:
        assert len(saved.getexif()) == 0

    out2 = vision_cli_main(
        [
            "--camera",
            "0",
            "--output",
            str(tmp_path),
            "--writer-code",
            "W01",
            "--class-label",
            "mars",
        ]
    )
    assert out2 == tmp_path / "mars" / "mars_W01_webcam_2.png"
    assert out2.is_file()


def test_compare_phone_vs_webcam_keeps_pairs_disjoint_and_computes_gap(tmp_path: Path) -> None:
    classes = list(CLASS_IDS[:4])
    manifest = _write_manifest(
        tmp_path,
        "paired.csv",
        ["W01", "W02", "W03", "W04", "W05"],
        classes,
        sources=["phone", "webcam"],
    )

    def domain_gap_stub(train_s, val_s, test_s, cls_list, seed):
        # Train/val must contain phone only and share zero writers with test.
        assert all(s.source == "phone" for s in train_s)
        assert all(s.source == "phone" for s in val_s)
        tr_w = {s.writer_code for s in train_s}
        va_w = {s.writer_code for s in val_s}
        te_w = {s.writer_code for s in test_s}
        assert not (tr_w & te_w)
        assert not (va_w & te_w)
        # Simulate 100% phone accuracy vs 50% webcam accuracy.
        out = []
        webcam_idx = 0
        for s in test_s:
            if s.source == "phone":
                out.append((s.label, 0.9))
            else:
                wrong = cls_list[(cls_list.index(s.label) + 1) % len(cls_list)]
                out.append((s.label if webcam_idx % 2 == 0 else wrong, 0.7))
                webcam_idx += 1
        return out

    result = compare_phone_vs_webcam(manifest, train_and_predict=domain_gap_stub, seed=42)
    assert result["disjoint_verified"] is True
    assert result["phone"]["total"] == 20
    assert result["webcam"]["total"] == 20
    assert result["phone"]["accuracy"] == 1.0
    assert result["webcam"]["accuracy"] == 0.5
    assert result["accuracy_gap"] == 0.5
    assert result["paired_count"] == 20
    assert result["paired_agreement"] == 0.5
