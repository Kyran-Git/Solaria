"""Read-only dataset hygiene, orientation, brightness, EXIF, and cleaning audit (T10)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from solaria_vision.clean import clean_image

from .classes import CLASS_IDS, is_valid_class

CLASS_FOLDER_ALIASES: dict[str, str] = {"the_sun": "sun"}
SUPPORTED_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
)
_EXIF_GPS_IFD = 0x8825  # 34853 (GPSInfo)
_EXIF_IMAGE_DESCRIPTION = 270
_EXIF_COPYRIGHT = 33432


def _collect_class_files(root: Path) -> dict[str, list[Path]]:
    """Collect image paths grouped by canonical class id from flat or split folders."""
    by_class: dict[str, list[Path]] = {}
    if not root.is_dir():
        raise FileNotFoundError(f"Dataset directory not found: {root}")

    split_dirs = [root / name for name in ("train", "val", "test") if (root / name).is_dir()]
    scan_roots = split_dirs if split_dirs else [root]
    for base in scan_roots:
        for class_dir in sorted(
            (d for d in base.iterdir() if d.is_dir() and not d.name.startswith(".")),
            key=lambda p: p.name.lower(),
        ):
            canonical = CLASS_FOLDER_ALIASES.get(class_dir.name, class_dir.name)
            if not is_valid_class(canonical):
                continue
            files = sorted(
                (
                    p
                    for p in class_dir.iterdir()
                    if p.is_file() and p.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
                ),
                key=lambda p: p.name.lower(),
            )
            if files:
                by_class.setdefault(canonical, []).extend(files)
    return by_class


def _has_gps_exif(image: Image.Image) -> bool:
    """Return True if EXIF GPSInfo tag is present without reading coordinate values."""
    exif = image.getexif()
    if not exif:
        return False
    if _EXIF_GPS_IFD in exif:
        return True
    try:
        return bool(exif.get_ifd(_EXIF_GPS_IFD))
    except KeyError:
        return False


def _copyright_metadata(image: Image.Image) -> dict[str, str]:
    """Return non-empty EXIF copyright or image-description strings if present."""
    exif = image.getexif()
    if not exif:
        return {}
    found: dict[str, str] = {}
    for tag, key in ((_EXIF_COPYRIGHT, "copyright"), (_EXIF_IMAGE_DESCRIPTION, "description")):
        raw = exif.get(tag)
        if raw is None:
            continue
        cleaned = " ".join(str(raw).strip().split())
        if cleaned:
            found[key] = cleaned[:160]
    return found


def audit_dataset(root: str | Path) -> dict[str, object]:
    """Audit per-class counts, orientations, brightness, EXIF flags, and clean_image pass rates."""
    dataset_root = Path(root)
    files_by_class = _collect_class_files(dataset_root)
    ordered_classes = [c for c in CLASS_IDS if c in files_by_class]

    per_class: dict[str, dict[str, object]] = {}
    exif_gps_files: list[str] = []
    exif_copyright_files: list[dict[str, str]] = []
    overall_clean_pass = 0
    overall_total = 0
    overall_fail_reasons: Counter[str] = Counter()

    for label in ordered_classes:
        files = files_by_class[label]
        formats: Counter[str] = Counter()
        modes: Counter[str] = Counter()
        portrait = 0
        landscape = 0
        square = 0
        lumas: list[float] = []
        sats: list[float] = []
        clean_pass = 0
        fail_reasons: Counter[str] = Counter()

        for path in files:
            rel_path = path.relative_to(dataset_root).as_posix()
            with Image.open(path) as raw_img:
                formats[str(raw_img.format or path.suffix.lstrip(".").upper())] += 1
                modes[str(raw_img.mode)] += 1
                if _has_gps_exif(raw_img):
                    exif_gps_files.append(rel_path)
                meta = _copyright_metadata(raw_img)
                if meta:
                    exif_copyright_files.append({"file": rel_path, **meta})
                rgb = ImageOps.exif_transpose(raw_img).convert("RGB")

            width, height = rgb.size
            if height > width:
                portrait += 1
            elif width > height:
                landscape += 1
            else:
                square += 1

            bgr = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
            lumas.append(float(gray.mean()))
            sats.append(float(hsv[:, :, 1].mean()))

            clean_res = clean_image(bgr)
            if clean_res.quality.passed:
                clean_pass += 1
                overall_clean_pass += 1
            else:
                code = str(clean_res.quality.reason_code or "unknown")
                fail_reasons[code] += 1
                overall_fail_reasons[code] += 1
            overall_total += 1

        count = len(files)
        per_class[label] = {
            "count": count,
            "formats": dict(sorted(formats.items())),
            "modes": dict(sorted(modes.items())),
            "portrait": portrait,
            "landscape": landscape,
            "square": square,
            "portrait_ratio": round(portrait / count, 4) if count else 0.0,
            "mean_luma": round(float(np.mean(lumas)), 2) if lumas else 0.0,
            "std_luma": round(float(np.std(lumas)), 2) if lumas else 0.0,
            "mean_saturation": round(float(np.mean(sats)), 2) if sats else 0.0,
            "std_saturation": round(float(np.std(sats)), 2) if sats else 0.0,
            "clean_pass_count": clean_pass,
            "clean_pass_rate": round(clean_pass / count, 4) if count else 0.0,
            "clean_fail_reasons": dict(sorted(fail_reasons.items())),
        }

    orientation_shortcuts: list[str] = []
    eligible = [
        (label, per_class[label])
        for label in ordered_classes
        if int(per_class[label]["count"]) >= 5  # type: ignore[arg-type]
    ]
    if len(eligible) >= 2:
        ratios = {label: float(stats["portrait_ratio"]) for label, stats in eligible}
        spread = max(ratios.values()) - min(ratios.values())
        if spread >= 0.4:
            high_cls = max(ratios, key=ratios.__getitem__)
            low_cls = min(ratios, key=ratios.__getitem__)
            orientation_shortcuts.append(
                f"Portrait ratio varies by {round(spread * 100)} percentage points across classes "
                f"({high_cls}: {round(ratios[high_cls] * 100)}% portrait vs "
                f"{low_cls}: {round(ratios[low_cls] * 100)}% portrait). "
                "Square-stretching may leak class via phone orientation."
            )

    warnings_list: list[str] = list(orientation_shortcuts)
    if exif_gps_files:
        warnings_list.append(
            f"EXIF GPSInfo metadata detected in {len(exif_gps_files)} file(s): "
            f"{', '.join(exif_gps_files)}."
        )
    if exif_copyright_files:
        flagged = ", ".join(item["file"] for item in exif_copyright_files)
        warnings_list.append(
            f"EXIF copyright/description metadata detected in {len(exif_copyright_files)} "
            f"file(s): {flagged}."
        )
    clean_pass_rate = round(overall_clean_pass / overall_total, 4) if overall_total else 0.0
    if overall_total > 0 and clean_pass_rate < 0.85:
        warnings_list.append(
            f"clean_image pass rate is low ({overall_clean_pass}/{overall_total}, "
            f"{round(clean_pass_rate * 100, 1)}%)."
        )

    return {
        "dataset_name": dataset_root.name,
        "total_images": overall_total,
        "classes": ordered_classes,
        "per_class": per_class,
        "orientation_shortcuts": orientation_shortcuts,
        "exif_gps_files": exif_gps_files,
        "exif_copyright_files": exif_copyright_files,
        "clean_summary": {
            "passed": overall_clean_pass,
            "total": overall_total,
            "pass_rate": clean_pass_rate,
            "fail_reasons": dict(sorted(overall_fail_reasons.items())),
        },
        "warnings": warnings_list,
    }


def format_audit_summary(report: dict[str, object]) -> str:
    """Format a compact plain-text summary of an audit_dataset report."""
    clean = report["clean_summary"]
    lines = [
        (
            f"Dataset audit: {report['dataset_name']} ({report['total_images']} images, "
            f"{len(report['classes'])} classes)"  # type: ignore[arg-type]
        ),
        (
            f"clean_image pass rate: {clean['passed']}/{clean['total']} "  # type: ignore[index]
            f"({round(float(clean['pass_rate']) * 100, 1)}%)"  # type: ignore[index]
        ),
    ]
    per_class: dict[str, dict[str, object]] = report["per_class"]  # type: ignore[assignment]
    for label, stats in per_class.items():
        lines.append(
            f"  {label:8s}: n={stats['count']:3d} "
            f"P/L/S={stats['portrait']}/{stats['landscape']}/{stats['square']} "
            f"luma={stats['mean_luma']:5.1f}+/-{stats['std_luma']:4.1f} "
            f"sat={stats['mean_saturation']:4.1f} "
            f"clean={stats['clean_pass_count']}/{stats['count']}"
        )
    warnings_list: list[str] = report["warnings"]  # type: ignore[assignment]
    if warnings_list:
        lines.append("Warnings:")
        for msg in warnings_list:
            lines.append(f"  - {msg}")
    return "\n".join(lines)
