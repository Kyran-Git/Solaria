"""Offline writer-held-out cross-validation and paired phone/webcam gap evaluation (T12, T27).

Keeps PyTorch imports strictly lazy so runtime startup never imports torch.
"""

from __future__ import annotations

import csv
import math
import random
import re
import tempfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from .classes import CLASS_IDS, is_valid_class

CLASS_FOLDER_ALIASES: dict[str, str] = {"the_sun": "sun"}
WRITER_CODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
FORBIDDEN_NAME_COLUMNS: frozenset[str] = frozenset(
    {"name", "student_name", "full_name", "username", "player_name"}
)
_Z_95 = 1.959963984540054


@dataclass(frozen=True)
class WriterSample:
    path: Path
    label: str
    writer_code: str
    source: str = "unknown"
    pair_id: str = ""


@dataclass(frozen=True)
class WriterFold:
    fold: int
    train_writers: tuple[str, ...]
    val_writers: tuple[str, ...]
    test_writers: tuple[str, ...]
    train: tuple[WriterSample, ...]
    val: tuple[WriterSample, ...]
    test: tuple[WriterSample, ...]


FoldEvaluator = Callable[
    [list[WriterSample], list[WriterSample], list[WriterSample], list[str], int],
    list[tuple[str, float]],
]


def wilson_ci(correct: int, total: int, z: float = _Z_95) -> tuple[float, float]:
    """Return the exact Wilson score confidence interval (lo, hi) clamped to [0, 1]."""
    if total <= 0:
        return (0.0, 0.0)
    if not 0 <= correct <= total:
        raise ValueError(f"Expected 0 <= correct <= total; got {correct}/{total}.")
    p_hat = correct / total
    z2 = z * z
    denom = 1.0 + z2 / total
    centre = (p_hat + z2 / (2.0 * total)) / denom
    half = (z / denom) * math.sqrt((p_hat * (1.0 - p_hat) + z2 / (4.0 * total)) / total)
    lo = max(0.0, min(1.0, centre - half))
    hi = max(0.0, min(1.0, centre + half))
    return (round(lo, 4), round(hi, 4))


def load_writer_manifest(manifest_path: str | Path) -> list[WriterSample]:
    """Load and validate a writer-coded CSV manifest (file,class,writer_code[,source,pair_id])."""
    manifest = Path(manifest_path)
    if not manifest.is_file():
        raise FileNotFoundError(f"Manifest CSV not found: {manifest}")
    rows = list(csv.DictReader(manifest.read_text(encoding="utf-8").splitlines()))
    if not rows:
        raise ValueError("Manifest CSV is empty.")

    headers = {h.strip().lower() for h in rows[0] if h is not None}
    bad_cols = sorted(headers & FORBIDDEN_NAME_COLUMNS)
    if bad_cols:
        raise ValueError(
            f"Manifest CSV contains forbidden name column(s) {bad_cols}; "
            "use pseudonymous writer_code values only."
        )
    writer_col = (
        "writer_code"
        if "writer_code" in rows[0]
        else ("participant_code" if "participant_code" in rows[0] else None)
    )
    if writer_col is None or "file" not in rows[0] or "class" not in rows[0]:
        raise ValueError("Manifest CSV must include file,class,writer_code columns.")

    root = manifest.parent
    samples: list[WriterSample] = []
    for row_idx, row in enumerate(rows, start=2):
        rel = (row.get("file") or "").strip()
        raw_cls = (row.get("class") or "").strip().lower()
        canonical = CLASS_FOLDER_ALIASES.get(raw_cls, raw_cls)
        writer = (row.get(writer_col) or "").strip()
        source = (row.get("source") or "unknown").strip().lower() or "unknown"
        pair_id = (row.get("pair_id") or "").strip()

        if not rel:
            raise ValueError(f"Row {row_idx}: empty file path.")
        if not is_valid_class(canonical):
            raise ValueError(f"Row {row_idx}: unsupported class '{raw_cls}'.")
        if not WRITER_CODE_PATTERN.fullmatch(writer):
            raise ValueError(
                f"Row {row_idx}: invalid writer_code '{writer}'; "
                "use 1-64 ASCII letters, digits, _ or - (no spaces or names)."
            )
        resolved = (root / rel).resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Row {row_idx}: image file not found: {rel}")
        samples.append(
            WriterSample(
                path=resolved,
                label=canonical,
                writer_code=writer,
                source=source,
                pair_id=pair_id,
            )
        )
    return samples


def build_writer_folds(
    samples: list[WriterSample],
    *,
    n_folds: int | None = None,
    seed: int = 42,
    val_writers_per_fold: int = 1,
) -> list[WriterFold]:
    """Build strictly writer-disjoint train/val/test folds (LOO <= 15 writers, grouped K-fold > 15)."""
    writers = sorted({s.writer_code for s in samples})
    n_writers = len(writers)
    if n_writers < 3:
        raise ValueError(
            f"Need at least 3 distinct writers for disjoint train/val/test folds; got {n_writers}."
        )

    if n_folds is None:
        resolved_folds = n_writers if n_writers <= 15 else max(2, round(n_writers / 5))
    else:
        if n_folds < 2 or n_folds > n_writers:
            raise ValueError(f"n_folds must be between 2 and {n_writers}; got {n_folds}.")
        resolved_folds = n_folds

    ordered = writers[:]
    random.Random(seed).shuffle(ordered)
    buckets: list[list[str]] = [[] for _ in range(resolved_folds)]
    for idx, writer in enumerate(ordered):
        buckets[idx % resolved_folds].append(writer)

    by_writer: dict[str, list[WriterSample]] = defaultdict(list)
    for sample in samples:
        by_writer[sample.writer_code].append(sample)

    folds: list[WriterFold] = []
    for fold_idx, test_group in enumerate(buckets):
        test_set = set(test_group)
        remaining = [w for w in ordered if w not in test_set]
        if len(remaining) < 2:
            raise ValueError("Not enough remaining writers for disjoint train and val splits.")
        val_n = max(1, min(val_writers_per_fold, len(remaining) - 1))
        val_rng = random.Random(f"{seed}:fold:{fold_idx}")
        rem_shuffled = remaining[:]
        val_rng.shuffle(rem_shuffled)
        val_group = sorted(rem_shuffled[:val_n])
        train_group = sorted(rem_shuffled[val_n:])
        test_sorted = sorted(test_group)

        if set(train_group) & set(val_group) or set(train_group) & test_set or set(val_group) & test_set:
            raise AssertionError("Writer overlap detected between train, val, and test splits.")

        folds.append(
            WriterFold(
                fold=fold_idx + 1,
                train_writers=tuple(train_group),
                val_writers=tuple(val_group),
                test_writers=tuple(test_sorted),
                train=tuple(s for w in train_group for s in by_writer[w]),
                val=tuple(s for w in val_group for s in by_writer[w]),
                test=tuple(s for w in test_sorted for s in by_writer[w]),
            )
        )
    return folds


def _summarize_predictions(
    samples: list[WriterSample],
    predictions: list[tuple[str, float]],
    classes: list[str],
) -> dict[str, object]:
    if len(samples) != len(predictions):
        raise ValueError(
            f"Prediction count ({len(predictions)}) does not match sample count ({len(samples)})."
        )
    idx_by_class = {c: i for i, c in enumerate(classes)}
    n = len(classes)
    matrix = [[0] * n for _ in range(n)]
    for sample, (pred_label, _conf) in zip(samples, predictions):
        if sample.label not in idx_by_class or pred_label not in idx_by_class:
            raise ValueError(
                f"Prediction or label outside class set: true={sample.label}, pred={pred_label}"
            )
        matrix[idx_by_class[sample.label]][idx_by_class[pred_label]] += 1

    total = len(samples)
    correct = sum(matrix[i][i] for i in range(n))
    accuracy = round(correct / total, 4) if total else 0.0
    ci = list(wilson_ci(correct, total))

    per_class: list[dict[str, object]] = []
    f1_vals: list[float] = []
    for i, label in enumerate(classes):
        support = sum(matrix[i])
        tp = matrix[i][i]
        fp = sum(matrix[r][i] for r in range(n)) - tp
        fn = support - tp
        precision = (tp / (tp + fp)) if (tp + fp) else 0.0
        recall = (tp / (tp + fn)) if (tp + fn) else 0.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        f1_vals.append(f1)
        per_class.append(
            {
                "label": label,
                "support": support,
                "correct": tp,
                "precision": round(precision, 4),
                "recall": round(recall, 4),
                "f1": round(f1, 4),
                "wilson_95_ci": list(wilson_ci(tp, support)),
            }
        )
    macro_f1 = round(sum(f1_vals) / max(len(f1_vals), 1), 4)
    return {
        "correct": correct,
        "total": total,
        "accuracy": accuracy,
        "wilson_95_ci": ci,
        "macro_f1": macro_f1,
        "classes": list(classes),
        "per_class": per_class,
        "confusion_matrix": matrix,
    }


def _default_torch_fold_evaluator(
    train_samples: list[WriterSample],
    val_samples: list[WriterSample],
    test_samples: list[WriterSample],
    classes: list[str],
    seed: int,
    *,
    epochs: int = 10,
    backbone: str = "mobilenet_v3_small",
    pretrained: bool = True,
) -> list[tuple[str, float]]:
    """Lazy PyTorch fold trainer used when no custom FoldEvaluator is supplied."""
    import torch

    from .config import TrainConfig
    from .data import _transform
    from .model import create_backbone
    from .train import train

    with tempfile.TemporaryDirectory(prefix="solaria_writer_cv_") as tmp:
        tmp_path = Path(tmp)
        data_root = tmp_path / "data"
        out_root = tmp_path / "run"
        for split_name, split_samples in (
            ("train", train_samples),
            ("val", val_samples),
            ("test", test_samples),
        ):
            for idx, sample in enumerate(split_samples):
                dest_dir = data_root / split_name / sample.label
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / f"{idx:04d}_{sample.writer_code}.png"
                with Image.open(sample.path) as img:
                    rgb = ImageOps.exif_transpose(img).convert("RGB")
                    rgb.thumbnail((512, 512), Image.Resampling.LANCZOS)
                    rgb.save(dest, format="PNG")

        cfg = TrainConfig(
            data_dir=str(data_root),
            output_dir=str(out_root),
            backbone=backbone,
            epochs=epochs,
            seed=seed,
            pretrained=pretrained,
        )
        ckpt_path = train(cfg, pretrained=pretrained)
        state = torch.load(ckpt_path, map_location="cpu", weights_only=False)
        ckpt_classes: list[str] = list(state["classes"])
        ckpt_cfg = state["config"]
        model = create_backbone(ckpt_cfg.backbone, len(ckpt_classes), pretrained=False)
        model.load_state_dict(state["model"])
        model.eval()

        eval_tf = _transform(
            False,
            ckpt_cfg.augmentation.image_size,
            ckpt_cfg.grayscale,
            0.0,
            (1.0, 1.0),
            0.0,
            0.0,
        )
        preds: list[tuple[str, float]] = []
        with torch.no_grad():
            for sample in test_samples:
                with Image.open(sample.path) as img:
                    rgb = ImageOps.exif_transpose(img).convert("RGB")
                    rgb.thumbnail((512, 512), Image.Resampling.LANCZOS)
                    tensor = eval_tf(rgb).unsqueeze(0)
                probs = torch.softmax(model(tensor), dim=1)[0]
                best_idx = int(torch.argmax(probs).item())
                preds.append((ckpt_classes[best_idx], float(probs[best_idx].item())))
        return preds


def evaluate_writer_cv(
    manifest_path: str | Path,
    *,
    train_and_predict: FoldEvaluator | None = None,
    holdout_manifest: str | Path | None = None,
    n_folds: int | None = None,
    seed: int = 42,
    val_writers_per_fold: int = 1,
) -> dict[str, object]:
    """Run writer-held-out CV (LOO or grouped K-fold) plus optional disjoint holdout batch."""
    samples = load_writer_manifest(manifest_path)
    evaluator = train_and_predict or _default_torch_fold_evaluator
    present_labels = {s.label for s in samples}
    holdout_samples: list[WriterSample] = []
    if holdout_manifest is not None:
        holdout_samples = load_writer_manifest(holdout_manifest)
        present_labels.update(s.label for s in holdout_samples)
        overlap = {s.writer_code for s in samples} & {s.writer_code for s in holdout_samples}
        if overlap:
            raise ValueError(
                f"Holdout manifest shares writer(s) with CV manifest: {sorted(overlap)}."
            )

    classes = [c for c in CLASS_IDS if c in present_labels]
    folds = build_writer_folds(
        samples,
        n_folds=n_folds,
        seed=seed,
        val_writers_per_fold=val_writers_per_fold,
    )
    strategy = (
        "leave_one_writer_out"
        if len(folds) == len({s.writer_code for s in samples})
        else "grouped_k_fold"
    )

    pooled_samples: list[WriterSample] = []
    pooled_preds: list[tuple[str, float]] = []
    fold_summaries: list[dict[str, object]] = []
    writer_correct: dict[str, int] = defaultdict(int)
    writer_total: dict[str, int] = defaultdict(int)

    for fold in folds:
        fold_preds = evaluator(
            list(fold.train),
            list(fold.val),
            list(fold.test),
            classes,
            seed + fold.fold,
        )
        fold_correct = 0
        for sample, (pred_label, conf) in zip(fold.test, fold_preds):
            is_ok = pred_label == sample.label
            if is_ok:
                fold_correct += 1
                writer_correct[sample.writer_code] += 1
            writer_total[sample.writer_code] += 1
            pooled_samples.append(sample)
            pooled_preds.append((pred_label, float(conf)))

        fold_summaries.append(
            {
                "fold": fold.fold,
                "train_writers": list(fold.train_writers),
                "val_writers": list(fold.val_writers),
                "test_writers": list(fold.test_writers),
                "n_train": len(fold.train),
                "n_val": len(fold.val),
                "n_test": len(fold.test),
                "correct": fold_correct,
                "accuracy": round(fold_correct / len(fold.test), 4) if fold.test else 0.0,
            }
        )

    pooled = _summarize_predictions(pooled_samples, pooled_preds, classes)
    per_writer: list[dict[str, object]] = []
    writer_accs: list[float] = []
    for writer in sorted(writer_total):
        tot = writer_total[writer]
        corr = writer_correct[writer]
        acc = corr / tot if tot else 0.0
        writer_accs.append(acc)
        per_writer.append(
            {
                "writer_code": writer,
                "correct": corr,
                "total": tot,
                "accuracy": round(acc, 4),
            }
        )
    mean_w = sum(writer_accs) / max(len(writer_accs), 1)
    var_w = sum((a - mean_w) ** 2 for a in writer_accs) / max(len(writer_accs), 1)

    report: dict[str, object] = {
        "strategy": strategy,
        "n_writers": len({s.writer_code for s in samples}),
        "n_samples": len(samples),
        "n_folds": len(folds),
        "seed": seed,
        "pooled": pooled,
        "per_writer": per_writer,
        "writer_accuracy_mean": round(mean_w, 4),
        "writer_accuracy_std": round(math.sqrt(var_w), 4),
        "folds": fold_summaries,
        "holdout": None,
    }

    if holdout_samples:
        all_writers = sorted({s.writer_code for s in samples})
        rng = random.Random(f"{seed}:holdout")
        rng.shuffle(all_writers)
        val_n = max(1, min(val_writers_per_fold, len(all_writers) - 1))
        val_set = set(all_writers[:val_n])
        train_all = [s for s in samples if s.writer_code not in val_set]
        val_all = [s for s in samples if s.writer_code in val_set]
        holdout_preds = evaluator(train_all, val_all, holdout_samples, classes, seed)
        holdout_summary = _summarize_predictions(holdout_samples, holdout_preds, classes)
        holdout_summary["n_writers"] = len({s.writer_code for s in holdout_samples})
        report["holdout"] = holdout_summary

    return report


def compare_phone_vs_webcam(
    manifest_path: str | Path,
    *,
    train_and_predict: FoldEvaluator | None = None,
    n_folds: int | None = None,
    seed: int = 42,
    train_sources: tuple[str, ...] = ("phone",),
) -> dict[str, object]:
    """Compare phone vs webcam generalization while keeping paired captures in the same split."""
    samples = load_writer_manifest(manifest_path)
    sources_present = {s.source for s in samples}
    if "phone" not in sources_present or "webcam" not in sources_present:
        raise ValueError(
            "Paired phone-vs-webcam manifest must include both 'phone' and 'webcam' source rows."
        )

    evaluator = train_and_predict or _default_torch_fold_evaluator
    classes = [c for c in CLASS_IDS if c in {s.label for s in samples}]
    folds = build_writer_folds(samples, n_folds=n_folds, seed=seed)

    phone_samples_all: list[WriterSample] = []
    phone_preds_all: list[tuple[str, float]] = []
    webcam_samples_all: list[WriterSample] = []
    webcam_preds_all: list[tuple[str, float]] = []
    phone_by_pair: dict[tuple[str, str, str], str] = {}
    webcam_by_pair: dict[tuple[str, str, str], str] = {}

    for fold in folds:
        # Verify paired samples of the same writer never span train/val/test.
        fold_train = [s for s in fold.train if s.source in train_sources]
        fold_val = [s for s in fold.val if s.source in train_sources]
        if not fold_train or not fold_val:
            raise ValueError(
                f"Fold {fold.fold} has no training or validation samples for sources {train_sources}."
            )
        fold_test = [s for s in fold.test if s.source in {"phone", "webcam"}]
        fold_preds = evaluator(fold_train, fold_val, fold_test, classes, seed + fold.fold)

        for sample, (pred_label, conf) in zip(fold_test, fold_preds):
            pair_key = (sample.writer_code, sample.label, sample.pair_id)
            if sample.source == "phone":
                phone_samples_all.append(sample)
                phone_preds_all.append((pred_label, float(conf)))
                phone_by_pair[pair_key] = pred_label
            elif sample.source == "webcam":
                webcam_samples_all.append(sample)
                webcam_preds_all.append((pred_label, float(conf)))
                webcam_by_pair[pair_key] = pred_label

    phone_summary = _summarize_predictions(phone_samples_all, phone_preds_all, classes)
    webcam_summary = _summarize_predictions(webcam_samples_all, webcam_preds_all, classes)
    matched_keys = sorted(set(phone_by_pair) & set(webcam_by_pair))
    agreed = sum(1 for k in matched_keys if phone_by_pair[k] == webcam_by_pair[k])
    paired_agreement = round(agreed / len(matched_keys), 4) if matched_keys else None

    return {
        "n_writers": len({s.writer_code for s in samples}),
        "n_folds": len(folds),
        "train_sources": list(train_sources),
        "disjoint_verified": True,
        "phone": {
            "correct": phone_summary["correct"],
            "total": phone_summary["total"],
            "accuracy": phone_summary["accuracy"],
            "wilson_95_ci": phone_summary["wilson_95_ci"],
            "macro_f1": phone_summary["macro_f1"],
        },
        "webcam": {
            "correct": webcam_summary["correct"],
            "total": webcam_summary["total"],
            "accuracy": webcam_summary["accuracy"],
            "wilson_95_ci": webcam_summary["wilson_95_ci"],
            "macro_f1": webcam_summary["macro_f1"],
        },
        "accuracy_gap": round(
            float(phone_summary["accuracy"]) - float(webcam_summary["accuracy"]), 4
        ),
        "paired_count": len(matched_keys),
        "paired_agreement": paired_agreement,
    }
