from __future__ import annotations

import argparse

from .config import TrainConfig


def main() -> None:
    parser = argparse.ArgumentParser(prog="solaria-classifier")
    sub = parser.add_subparsers(dest="command", required=True)
    t = sub.add_parser("train")
    t.add_argument("data_dir")
    t.add_argument("--output-dir", default="runs")
    t.add_argument("--epochs", type=int, default=20)
    t.add_argument("--batch-size", type=int, default=8)
    t.add_argument("--backbone", default="mobilenet_v3_small")
    t.add_argument("--learning-rate", type=float, default=1e-3)
    t.add_argument("--fine-tune-learning-rate", type=float, default=1e-4)
    t.add_argument("--warmup-epochs", type=int, default=2)
    t.add_argument("--seed", type=int, default=42)
    t.add_argument("--grayscale", action="store_true", default=False)
    t.add_argument(
        "--pretrained",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Use pretrained ImageNet weights for transfer learning (default: enabled).",
    )
    e = sub.add_parser("export")
    e.add_argument(
        "checkpoint",
        help="Path to best.pt, a run folder, or a runs directory (picks the newest best.pt).",
    )
    e.add_argument("output")
    e.add_argument(
        "--run-id",
        default=None,
        help="Explicit run_id inside a runs directory to export instead of picking newest best.pt.",
    )
    p = sub.add_parser("parity")
    p.add_argument(
        "checkpoint",
        help="Path to best.pt, a run folder, or a runs directory (picks the newest best.pt).",
    )
    p.add_argument("onnx")
    p.add_argument(
        "--run-id",
        default=None,
        help="Explicit run_id inside a runs directory to check parity against.",
    )
    cw = sub.add_parser(
        "cache-weights",
        help="Download and cache pretrained torchvision weights for offline training.",
    )
    cw.add_argument(
        "--backbone",
        default="mobilenet_v3_small",
        choices=["mobilenet_v3_small", "mobilenet_v3_large", "resnet18", "efficientnet_b0", "all"],
    )
    ad = sub.add_parser(
        "audit-dataset",
        help="Run read-only per-class image shape, lighting, EXIF, and cleaning audit.",
    )
    ad.add_argument("data_dir")
    ad.add_argument("--json", action="store_true", dest="as_json")
    ew = sub.add_parser(
        "eval-writers",
        help="Run offline writer-held-out cross-validation from a writer manifest CSV.",
    )
    ew.add_argument("manifest")
    ew.add_argument("--holdout-manifest", default=None)
    ew.add_argument("--folds", type=int, default=None)
    ew.add_argument("--seed", type=int, default=42)
    cg = sub.add_parser(
        "compare-gap",
        help="Compare paired phone vs webcam drawing accuracy keeping writers in the same split.",
    )
    cg.add_argument("manifest")
    cg.add_argument("--folds", type=int, default=None)
    cg.add_argument("--seed", type=int, default=42)
    s = sub.add_parser("serve", help="Run the teacher's authenticated HTTP service")
    mode = s.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--model")
    s.add_argument("--metadata")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument(
        "--host",
        choices=["127.0.0.1", "0.0.0.0"],
        default="127.0.0.1",
        help="Use 0.0.0.0 only inside Docker with a loopback-published host port and startup token.",
    )
    s.add_argument("--threshold", type=float, default=0.6)
    s.add_argument("--workers", type=int, default=2)
    s.add_argument("--queue-size", type=int, default=30)
    s.add_argument("--timeout", type=float, default=15.0)
    s.add_argument("--max-upload-bytes", type=int, default=2 * 1024 * 1024)
    s.add_argument("--max-image-pixels", type=int, default=4_000_000)
    s.add_argument("--runs-dir", default=None)
    s.add_argument("--data-dir", default=None)
    s.add_argument(
        "--scenario",
        choices=[
            "success",
            "low_confidence",
            "quality_blur",
            "quality_no_page",
            "model_unavailable",
            "slow",
        ],
        default="success",
    )
    args = parser.parse_args()
    if args.command == "serve":
        from .http_service import serve

        serve(args)
    elif args.command == "train":
        from .train import train

        train(
            TrainConfig(
                data_dir=args.data_dir,
                output_dir=args.output_dir,
                epochs=args.epochs,
                batch_size=args.batch_size,
                backbone=args.backbone,
                learning_rate=args.learning_rate,
                fine_tune_learning_rate=args.fine_tune_learning_rate,
                warmup_epochs=args.warmup_epochs,
                seed=args.seed,
                grayscale=args.grayscale,
                pretrained=args.pretrained,
            )
        )
    elif args.command == "export":
        from .export import export_onnx, resolve_checkpoint_path

        try:
            checkpoint = resolve_checkpoint_path(args.checkpoint, run_id=args.run_id)
            export_onnx(checkpoint, args.output, run_id=args.run_id)
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Exported {checkpoint} -> {args.output}")
    elif args.command == "parity":
        from .export import check_onnx_parity, resolve_checkpoint_path

        try:
            checkpoint = resolve_checkpoint_path(args.checkpoint, run_id=args.run_id)
            print(check_onnx_parity(checkpoint, args.onnx, run_id=args.run_id))
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))
    elif args.command == "cache-weights":
        from .model import create_backbone
        from .training_telemetry import SUPPORTED_BACKBONES, check_cached_backbones

        targets = list(SUPPORTED_BACKBONES) if args.backbone == "all" else [args.backbone]
        for backbone in targets:
            create_backbone(backbone, 10, pretrained=True)
        status = check_cached_backbones()
        for backbone in targets:
            print(f"{backbone}: {'cached' if status.get(backbone) else 'not cached'}")
    elif args.command == "audit-dataset":
        import json

        from .dataset_audit import audit_dataset, format_audit_summary

        report = audit_dataset(args.data_dir)
        print(json.dumps(report, indent=2) if args.as_json else format_audit_summary(report))
    elif args.command == "eval-writers":
        import json

        from .writer_eval import evaluate_writer_cv

        result = evaluate_writer_cv(
            args.manifest,
            holdout_manifest=args.holdout_manifest,
            n_folds=args.folds,
            seed=args.seed,
        )
        print(json.dumps(result, indent=2))
    else:
        import json

        from .writer_eval import compare_phone_vs_webcam

        result = compare_phone_vs_webcam(
            args.manifest,
            n_folds=args.folds,
            seed=args.seed,
        )
        print(json.dumps(result, indent=2))
