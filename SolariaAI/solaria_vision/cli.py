from __future__ import annotations

import argparse
from pathlib import Path

from .capture import build_capture_path, capture_camera, capture_file, save_exif_free
from .clean import CleaningConfig, clean_image


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(prog="solaria-clean")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path)
    source.add_argument("--camera", type=int)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--debug-dir", type=Path)
    parser.add_argument("--width", type=int, default=640)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--warmup-frames", type=int, default=5)
    parser.add_argument("--writer-code", type=str, default=None)
    parser.add_argument("--class-label", type=str, default=None)
    args = parser.parse_args(argv)

    if bool(args.writer_code) != bool(args.class_label):
        parser.error("--writer-code and --class-label must be provided together.")

    image = (
        capture_file(args.input)
        if args.input
        else capture_camera(
            args.camera,
            width=args.width,
            height=args.height,
            warmup_frames=args.warmup_frames,
        )
    )
    result = clean_image(
        image, CleaningConfig(debug_dir=str(args.debug_dir) if args.debug_dir else None)
    )
    if not result.quality.passed or result.image is None:
        raise SystemExit(f"{result.quality.reason_code}: {result.quality.message}")

    dest = (
        build_capture_path(args.output, args.writer_code, args.class_label)
        if args.writer_code and args.class_label
        else args.output
    )
    return save_exif_free(result.image, dest)
