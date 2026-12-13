from __future__ import annotations

import inspect
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import torch
from torch import nn
from torchvision import datasets

from .classes import CLASS_IDS, display_name
from .config import TrainConfig
from .data import build_datasets, loaders
from .evaluate import evaluate, evaluate_test
from .model import (
    create_backbone,
    set_backbone_frozen,
    set_training_mode,
    split_backbone_and_head_parameters,
)
from .training_telemetry import (
    PHASE_EXPLANATIONS,
    DatasetInspection,
    DatasetRecord,
    TrainingCancelled,
    atomic_write_json,
    build_evaluation_payload,
    build_initial_run_document,
    generate_run_id,
    inspect_dataset,
    readiness_from_run,
    sanitize_error_message,
    select_tracked_samples,
    utc_now_iso,
)
from .utils import save_checkpoint, seed_everything, write_json

logger = logging.getLogger(__name__)

WEIGHT_DECAY = 1e-4
PRETRAINED_FALLBACK_WARNING = (
    "Could not load pretrained ImageNet weights (offline or download failed); "
    "training from scratch with random initialization."
)


def _build_model(backbone: str, num_classes: int, pretrained: bool) -> nn.Module:
    sig = inspect.signature(create_backbone)
    if "pretrained" in sig.parameters:
        return create_backbone(backbone, num_classes, pretrained=pretrained)
    return create_backbone(backbone, num_classes)


def _build_model_with_fallback(
    backbone: str,
    num_classes: int,
    pretrained: bool,
) -> tuple[nn.Module, bool, str | None]:
    if not pretrained:
        return _build_model(backbone, num_classes, False), False, None
    try:
        return _build_model(backbone, num_classes, True), True, None
    except (OSError, RuntimeError) as exc:
        logger.warning(
            "Pretrained weights unavailable for %s (%s); falling back to random initialization.",
            backbone,
            type(exc).__name__,
        )
        return _build_model(backbone, num_classes, False), False, PRETRAINED_FALLBACK_WARNING


def _build_fine_tune_optimizer(
    model: nn.Module,
    config: TrainConfig,
    fine_tune_epochs: int,
) -> tuple[torch.optim.Optimizer, torch.optim.lr_scheduler.LRScheduler | None]:
    ft_lr = float(config.fine_tune_learning_rate)
    head_ft_lr = max(ft_lr, min(float(config.learning_rate), ft_lr * 5.0))
    backbone_params, head_params = split_backbone_and_head_parameters(model)
    param_groups: list[dict[str, object]] = []
    if backbone_params:
        param_groups.append({"params": backbone_params, "lr": ft_lr})
    if head_params:
        param_groups.append({"params": head_params, "lr": head_ft_lr})
    if not param_groups:
        param_groups = [{"params": list(model.parameters()), "lr": ft_lr}]
    optimizer = torch.optim.AdamW(param_groups, lr=ft_lr, weight_decay=WEIGHT_DECAY)
    scheduler: torch.optim.lr_scheduler.LRScheduler | None = None
    if fine_tune_epochs > 1:
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
            optimizer,
            T_max=fine_tune_epochs,
            eta_min=max(1e-7, ft_lr * 0.05),
        )
    return optimizer, scheduler


def _canonical_eval_classes(classes: list[str]) -> list[str]:
    present = set(classes)
    ordered = [c for c in CLASS_IDS if c in present]
    extras = [c for c in classes if c not in CLASS_IDS]
    return ordered + extras


def _build_test_evaluation_payload(
    metrics: dict[str, object],
    *,
    epoch: int,
    classes: list[str],
    source_classes: list[str],
    sample_count: int,
) -> dict[str, object]:
    raw_matrix: list[list[int]] = metrics["confusion_matrix"]  # type: ignore[assignment]
    src_idx_by_label = {label: idx for idx, label in enumerate(source_classes)}
    n = len(classes)
    matrix = [[0] * n for _ in range(n)]
    for i, true_label in enumerate(classes):
        si = src_idx_by_label.get(true_label)
        if si is None or si >= len(raw_matrix):
            continue
        for j, pred_label in enumerate(classes):
            sj = src_idx_by_label.get(pred_label)
            if sj is None or sj >= len(raw_matrix[si]):
                continue
            matrix[i][j] = int(raw_matrix[si][sj])

    per_class: list[dict[str, object]] = []
    for i, label in enumerate(classes):
        support = int(sum(matrix[i]))
        tp = int(matrix[i][i])
        fp = int(sum(matrix[row][i] for row in range(n)) - tp)
        fn = int(support - tp)
        acc = (tp / support) if support else 0.0
        precision = (tp / (tp + fp)) if (tp + fp) else 0.0
        recall = (tp / (tp + fn)) if (tp + fn) else 0.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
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

    cov_rows: list[dict[str, float | int | None]] = []
    for row in metrics.get("coverage_vs_accuracy", []):  # type: ignore[union-attr]
        raw_acc = row.get("accepted_accuracy")
        cov_rows.append(
            {
                "threshold": float(row["threshold"]),
                "accepted_count": int(row.get("accepted_count", 0)),
                "total_count": int(row.get("total_count", sample_count)),
                "accepted_fraction": round(float(row["accepted_fraction"]), 4),
                "accepted_accuracy": round(float(raw_acc), 4) if raw_acc is not None else None,
            }
        )
    total_misclassified = sum(
        matrix[i][j] for i in range(n) for j in range(n) if i != j
    )
    return {
        "epoch": epoch,
        "sample_count": sample_count,
        "accuracy": round(float(metrics["accuracy"]), 4),
        "macro_f1": round(float(metrics["macro_f1"]), 4),
        "val_loss": round(float(metrics["val_loss"]), 4),
        "classes": list(classes),
        "confusion_matrix": matrix,
        "per_class": per_class,
        "coverage_vs_accuracy": cov_rows,
        "total_misclassified": total_misclassified,
        "misclassified_samples": [],
    }


def train(
    config: TrainConfig,
    *,
    pretrained: bool | None = None,
    cancel_event: threading.Event | None = None,
    on_event: Callable[[str, dict[str, object]], None] | None = None,
    run_id: str | None = None,
    initial_run_doc: dict[str, object] | None = None,
    inspection: DatasetInspection | None = None,
    tracked_records: list[DatasetRecord] | None = None,
) -> Path:
    started_mono = time.monotonic()
    seed_everything(config.seed)
    output = Path(config.output_dir)
    output.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type == "cpu":
        try:
            torch.set_num_threads(min(2, os.cpu_count() or 1))
        except RuntimeError:
            pass

    bundle = build_datasets(config.data_dir, config.augmentation, config.grayscale)
    train_loader, val_loader = loaders(bundle, config.batch_size, config.num_workers)
    requested_pretrained = bool(config.pretrained if pretrained is None else pretrained)
    model, effective_pretrained, fallback_warning = _build_model_with_fallback(
        config.backbone, len(bundle.classes), requested_pretrained
    )
    model = model.to(device)
    resolved_config = replace(config, pretrained=effective_pretrained)

    set_backbone_frozen(model, True)
    backbone_frozen = True
    optimizer: torch.optim.Optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=resolved_config.learning_rate,
        weight_decay=WEIGHT_DECAY,
    )
    scheduler: torch.optim.lr_scheduler.LRScheduler | None = None
    criterion = nn.CrossEntropyLoss()
    best_acc = -1.0
    best_loss = float("inf")
    best_epoch: int | None = None
    checkpoint_saved = False
    resolved_config.save_resolved(output / "resolved_config.json", bundle.classes)

    resolved_inspection = inspection
    if resolved_inspection is None:
        resolved_inspection = inspect_dataset(
            resolved_config.data_dir,
            seed=resolved_config.seed,
            grayscale=resolved_config.grayscale,
            allow_synthetic_fallback=False,
            include_examples=False,
        )
        if not resolved_inspection.available:
            val_recs = [
                DatasetRecord(
                    sample_id=f"{bundle.classes[label_idx]}_val_{idx}",
                    label=bundle.classes[label_idx],
                    split="val",
                    path=Path(path),
                )
                for idx, (path, label_idx) in enumerate(bundle.val.samples)
            ]
            tr_recs = [
                DatasetRecord(
                    sample_id=f"{bundle.classes[label_idx]}_train_{idx}",
                    label=bundle.classes[label_idx],
                    split="train",
                    path=Path(path),
                )
                for idx, (path, label_idx) in enumerate(bundle.train.samples)
            ]
            resolved_inspection = DatasetInspection(
                available=True,
                dataset_source="prepared_split",
                classes=list(bundle.classes),
                records_by_split={"train": tr_recs, "val": val_recs, "test": []},
                warnings=[],
                summary=None,
            )

    if initial_run_doc is None:
        tracked_payload, resolved_tracked = select_tracked_samples(
            resolved_inspection, seed=resolved_config.seed, limit=10
        )
        run_doc = build_initial_run_document(
            run_id=run_id or generate_run_id(),
            mode="real",
            config=resolved_config,
            pretrained=effective_pretrained,
            device=device.type,
            torch_available=True,
            inspection=resolved_inspection,
            tracked_samples=tracked_payload,
        )
    else:
        run_doc = initial_run_doc
        resolved_tracked = list(tracked_records or [])
        run_doc["environment"]["device"] = device.type  # type: ignore[index]
        run_doc["config"]["pretrained"] = effective_pretrained  # type: ignore[index]

    if fallback_warning is not None:
        env_warnings: list[str] = run_doc["environment"]["dataset_warnings"]  # type: ignore[index]
        if fallback_warning not in env_warnings:
            env_warnings.append(fallback_warning)

    tracked_by_path: dict[Path, str] = {}
    tracked_by_name: dict[str, str] = {}
    for rec in resolved_tracked:
        if rec.path is not None:
            tracked_by_path[rec.path.resolve()] = rec.sample_id
        tracked_by_name[rec.sample_id] = rec.sample_id

    val_records: list[DatasetRecord] = []
    tracked_idx_to_id: dict[int, str] = {}
    for idx, (path_str, label_idx) in enumerate(bundle.val.samples):
        sample_path = Path(path_str)
        label_name = bundle.classes[label_idx]
        matched_id = tracked_by_path.get(sample_path.resolve())
        if matched_id is None:
            for sid in tracked_by_name:
                if sid in sample_path.stem:
                    matched_id = sid
                    break
        sample_id = matched_id or f"{label_name}_val_{idx}"
        val_records.append(
            DatasetRecord(
                sample_id=sample_id,
                label=label_name,
                split="val",
                path=sample_path,
            )
        )
        if matched_id is not None:
            tracked_idx_to_id[idx] = matched_id

    eval_classes = _canonical_eval_classes(list(bundle.classes))
    fine_tune_epochs = max(0, resolved_config.epochs - resolved_config.warmup_epochs)
    freeze_bn = effective_pretrained and resolved_config.batch_size <= 16
    early_stopping = bool(getattr(resolved_config, "early_stopping", True))
    es_patience = max(1, int(getattr(resolved_config, "early_stopping_patience", 6)))
    es_min_delta = 0.01
    es_best_loss = float("inf")
    es_wait = 0
    run_doc.setdefault("early_stopped", False)
    run_doc.setdefault("stopped_epoch", None)

    def persist(event_name: str) -> None:
        run_doc["duration_seconds"] = round(time.monotonic() - started_mono, 3)
        atomic_write_json(output / "training_run.json", run_doc)
        if on_event is not None:
            on_event(event_name, run_doc)

    try:
        persist("started")
        for epoch in range(resolved_config.epochs):
            if cancel_event is not None and cancel_event.is_set():
                raise TrainingCancelled("Training cancelled by user.")
            ep_started = time.monotonic()
            epoch_num = epoch + 1
            if epoch == resolved_config.warmup_epochs:
                set_backbone_frozen(model, False)
                backbone_frozen = False
                optimizer, scheduler = _build_fine_tune_optimizer(
                    model, resolved_config, fine_tune_epochs
                )
            phase = "warmup" if epoch < resolved_config.warmup_epochs else "fine_tuning"
            current_lr = round(float(optimizer.param_groups[0]["lr"]), 8)
            run_doc["phase"] = phase
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS[phase]
            persist("phase")

            set_training_mode(model, backbone_frozen=backbone_frozen, freeze_bn=freeze_bn)
            running_loss = 0.0
            running_correct = 0
            running_total = 0
            total_batches = len(train_loader)
            for images, labels in train_loader:
                if cancel_event is not None and cancel_event.is_set():
                    raise TrainingCancelled("Training cancelled by user.")
                if (
                    not backbone_frozen
                    and not freeze_bn
                    and total_batches > 1
                    and int(images.size(0)) == 1
                ):
                    # Avoid BatchNorm2d failure on a trailing 1-sample batch during fine-tuning.
                    continue
                optimizer.zero_grad(set_to_none=True)
                logits = model(images.to(device))
                target = labels.to(device)
                loss = criterion(logits, target)
                loss.backward()
                optimizer.step()
                batch_n = int(labels.size(0))
                running_loss += float(loss.item()) * batch_n
                running_correct += int((logits.argmax(1) == target).sum().item())
                running_total += batch_n

            if scheduler is not None:
                scheduler.step()

            if cancel_event is not None and cancel_event.is_set():
                raise TrainingCancelled("Training cancelled by user.")

            run_doc["phase"] = "evaluating"
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS["evaluating"]
            metrics = evaluate(
                model,
                val_loader,
                bundle.classes,
                device,
                criterion=criterion,
                include_predictions=True,
            )
            sample_details: list[dict[str, object]] = metrics.pop(
                "sample_details", []
            )  # type: ignore[assignment]

            val_acc = float(metrics["accuracy"])
            val_loss = float(metrics["val_loss"])
            # Unified C6 Option 1: lowest val_loss primary, highest val_accuracy tie-break.
            is_best = (
                best_epoch is None
                or val_loss < best_loss - 1e-4
                or (abs(val_loss - best_loss) <= 1e-4 and val_acc > best_acc)
            )
            if is_best:
                best_acc = val_acc
                best_loss = val_loss
                best_epoch = epoch_num
                write_json(output / "metrics.json", metrics)
                save_checkpoint(
                    output / "best.pt",
                    model,
                    optimizer,
                    epoch,
                    bundle.classes,
                    resolved_config,
                )
                checkpoint_saved = True

            if val_loss < es_best_loss - es_min_delta:
                es_best_loss = val_loss
                es_wait = 0
            elif epoch_num > resolved_config.warmup_epochs:
                es_wait += 1

            targets = [int(item["true_index"]) for item in sample_details]
            preds = [int(item["predicted_index"]) for item in sample_details]
            confs = [float(item["confidence"]) for item in sample_details]
            top3s = [item["top3"] for item in sample_details]  # type: ignore[misc]

            sample_preds: list[dict[str, object]] = []
            for idx, detail in enumerate(sample_details):
                sid = tracked_idx_to_id.get(idx)
                if sid is None:
                    continue
                sample_preds.append(
                    {
                        "sample_id": sid,
                        "predicted_label": detail["predicted_label"],
                        "confidence": round(float(detail["confidence"]), 4),
                        "correct": bool(detail["correct"]),
                        "top3": [
                            {
                                "label": str(item["label"]),
                                "confidence": round(float(item["confidence"]), 4),
                            }
                            for item in detail["top3"]  # type: ignore[attr-defined]
                        ],
                    }
                )

            eval_payload = build_evaluation_payload(
                epoch=epoch_num,
                targets=targets,
                predictions=preds,
                confidences=confs,
                top3_list=top3s,  # type: ignore[arg-type]
                val_loss=val_loss,
                classes=eval_classes,
                val_records=val_records,
                source_classes=list(bundle.classes),
            )

            train_loss = running_loss / max(running_total, 1)
            train_acc = running_correct / max(running_total, 1)
            epoch_record = {
                "epoch": epoch_num,
                "phase": phase,
                "learning_rate": current_lr,
                "train_loss": round(train_loss, 4),
                "train_accuracy": round(train_acc, 4),
                "val_loss": round(val_loss, 4),
                "val_accuracy": round(val_acc, 4),
                "val_macro_f1": round(float(metrics["macro_f1"]), 4),
                "duration_seconds": round(max(0.001, time.monotonic() - ep_started), 3),
                "is_best": is_best,
                "sample_predictions": sample_preds,
            }
            epochs_list: list[dict[str, object]] = run_doc["epochs"]  # type: ignore[assignment]
            epochs_list.append(epoch_record)
            run_doc["best_epoch"] = best_epoch
            if is_best:
                run_doc["best_evaluation"] = eval_payload
            run_doc["latest_evaluation"] = eval_payload
            run_doc["phase"] = phase
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS[phase]
            run_doc["model_ready"] = False
            if (
                early_stopping
                and epoch_num > resolved_config.warmup_epochs
                and es_wait >= es_patience
            ):
                run_doc["early_stopped"] = True
                run_doc["stopped_epoch"] = epoch_num
                persist("epoch")
                break
            persist("epoch")

        if (
            checkpoint_saved
            and best_epoch is not None
            and isinstance(bundle.test, datasets.ImageFolder)
            and len(bundle.test.samples) > 0
        ):
            best_state = torch.load(output / "best.pt", map_location=device, weights_only=False)
            model.load_state_dict(best_state["model"])
            test_metrics = evaluate_test(
                model,
                bundle,
                resolved_config.batch_size,
                resolved_config.num_workers,
                device,
            )
            run_doc["test_evaluation"] = _build_test_evaluation_payload(
                test_metrics,
                epoch=best_epoch,
                classes=eval_classes,
                source_classes=list(bundle.classes),
                sample_count=len(bundle.test.samples),
            )

        run_doc["state"] = "completed"
        run_doc["phase"] = "completed"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["completed"]
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = bool(readiness_from_run(run_doc)["ready"])
        persist("completed")
        return output / "best.pt"
    except TrainingCancelled:
        run_doc["state"] = "cancelled"
        run_doc["phase"] = "cancelled"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["cancelled"]
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = False
        persist("cancelled")
        raise
    except Exception as exc:
        run_doc["state"] = "failed"
        run_doc["phase"] = "failed"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["failed"]
        run_doc["error"] = sanitize_error_message(exc)
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = False
        persist("failed")
        raise
