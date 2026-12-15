from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .quality import QualityConfig, QualityResult, evaluate_quality


@dataclass(frozen=True)
class CleaningConfig:
    output_size: int = 512
    quality: QualityConfig = field(default_factory=QualityConfig)
    debug_dir: str | None = None


@dataclass(frozen=True)
class CleaningResult:
    version: str
    image: np.ndarray | None
    page_corners: tuple[tuple[int, int], ...] | None
    quality: QualityResult


def _page_corners(image: np.ndarray) -> np.ndarray | None:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    height, width = gray.shape
    image_area = float(height * width)
    candidates = []
    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        polygon = cv2.approxPolyDP(contour, 0.03 * perimeter, True)
        area = cv2.contourArea(polygon)
        if len(polygon) == 4 and area >= image_area * 0.35:
            candidates.append((area, polygon.reshape(4, 2)))
    if not candidates:
        return None
    return max(candidates, key=lambda item: item[0])[1].astype(np.float32)


def _normalize_lighting(image: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    height, width = gray.shape
    scale = min(1.0, 256.0 / max(min(height, width), 1))
    small = (
        cv2.resize(
            gray,
            (max(1, round(width * scale)), max(1, round(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
        if scale < 1.0
        else gray
    )
    small_min = min(small.shape)
    kernel_size = max(15, round(small_min * 0.14) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
    closed = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)
    bg_local = cv2.GaussianBlur(closed.astype(np.float32), (0, 0), max(5.0, small_min * 0.10))
    # Paper illumination is an upper envelope of luminance; guarding against large dark
    # regions with an edge-preserving median prevents bright halos on adjacent paper.
    bg_local = np.maximum(bg_local, cv2.medianBlur(small, 3).astype(np.float32))
    paper_ref = float(np.percentile(bg_local, 95))
    bg_safe = np.maximum(bg_local, max(paper_ref * 0.65, 1.0))
    if scale < 1.0:
        bg_safe = cv2.resize(bg_safe, (width, height), interpolation=cv2.INTER_LINEAR)
    bg_eff = 0.75 * bg_safe + 0.25 * max(paper_ref, 1.0)
    target = 222.0 if paper_ref <= 222.0 else min(paper_ref, 230.0)
    gain = np.clip(target / np.maximum(bg_eff, 1.0), 0.88, 2.1)
    max_channel = np.maximum(image.max(axis=2).astype(np.float32), 1.0)
    pixel_gain = np.minimum(gain, 255.0 / max_channel)
    return np.clip(np.round(image.astype(np.float32) * pixel_gain[..., None]), 0, 255).astype(
        np.uint8
    )


def _pad_to_square(image: np.ndarray, size: int) -> np.ndarray:
    """Resize preserving aspect ratio and pad symmetrically with neutral paper fill."""
    height, width = image.shape[:2]
    scale = float(size) / float(max(height, width, 1))
    new_w = max(1, min(size, round(width * scale)))
    new_h = max(1, min(size, round(height * scale)))
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    resized = cv2.resize(image, (new_w, new_h), interpolation=interpolation)
    if new_w == size and new_h == size:
        return resized

    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    fill_val = round(float(np.clip(np.percentile(gray, 90), 200.0, 240.0)))
    pad_top = (size - new_h) // 2
    pad_bottom = size - new_h - pad_top
    pad_left = (size - new_w) // 2
    pad_right = size - new_w - pad_left
    return cv2.copyMakeBorder(
        resized,
        pad_top,
        pad_bottom,
        pad_left,
        pad_right,
        cv2.BORDER_CONSTANT,
        value=(fill_val, fill_val, fill_val),
    )


def clean_image(image: np.ndarray, config: CleaningConfig | None = None) -> CleaningResult:
    config = config or CleaningConfig()
    corners = _page_corners(image)
    ordered = None
    corrected = image
    page_area_ratio = 1.0
    size = config.output_size
    if corners is not None:
        ordered = np.zeros((4, 2), dtype=np.float32)
        sums = corners.sum(axis=1)
        differences = np.diff(corners, axis=1).ravel()
        ordered[0] = corners[np.argmin(sums)]
        ordered[2] = corners[np.argmax(sums)]
        ordered[1] = corners[np.argmin(differences)]
        ordered[3] = corners[np.argmax(differences)]
        tl, tr, br, bl = ordered
        nat_w = max(float(np.linalg.norm(tr - tl)), float(np.linalg.norm(br - bl)))
        nat_h = max(float(np.linalg.norm(bl - tl)), float(np.linalg.norm(br - tr)))
        nat_max = max(nat_w, nat_h, 1.0)
        warp_scale = min(1.0, float(size) / nat_max) if size > 0 else 1.0
        dst_w = max(4, round(nat_w * warp_scale))
        dst_h = max(4, round(nat_h * warp_scale))
        destination = np.array(
            [[0, 0], [dst_w - 1, 0], [dst_w - 1, dst_h - 1], [0, dst_h - 1]],
            dtype=np.float32,
        )
        corrected = cv2.warpPerspective(
            image, cv2.getPerspectiveTransform(ordered, destination), (dst_w, dst_h)
        )
        # Remove the detected page edge before looking for drawing ink.
        margin_x = max(1, dst_w // 40)
        margin_y = max(1, dst_h // 40)
        if dst_w > 2 * margin_x and dst_h > 2 * margin_y:
            corrected = corrected[margin_y:-margin_y, margin_x:-margin_x]
        page_area_ratio = cv2.contourArea(ordered) / float(image.shape[0] * image.shape[1])
    quality = evaluate_quality(corrected, page_area_ratio, config.quality)
    if quality.passed:
        normalized = _normalize_lighting(corrected)
        corrected = _pad_to_square(normalized, size)
    if config.debug_dir:
        debug = Path(config.debug_dir)
        debug.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(
            str(debug / "edges.png"), cv2.Canny(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), 50, 150)
        )
        cv2.imwrite(str(debug / "cleaned.png"), corrected)
    return CleaningResult(
        "cleaning_v1",
        corrected if quality.passed else None,
        tuple(tuple(int(value) for value in point) for point in ordered)
        if ordered is not None
        else None,
        quality,
    )
