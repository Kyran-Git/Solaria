from __future__ import annotations

import inspect
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

import torch
from torch import nn

from .classes import CLASS_IDS
from .config import TrainConfig
from .data import build_datasets, loaders
from .evaluate import evaluate
from .model import create_backbone, set_backbone_frozen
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
    sanitize_error_message,
    select_tracked_samples,
    utc_now_iso,
)
from .utils import save_checkpoint, seed_everything, write_json


def _build_model(backbone: str, num_classes: int, pretrained: bool) -> nn.Module:
    sig = inspect.signature(create_backbone)
    if "pretrained" in sig.parameters:
        return create_backbone(backbone, num_classes, pretrained=pretrained)
    return create_backbone(backbone, num_classes)


def _canonical_eval_classes(classes: list[str]) -> list[str]:
    present = set(classes)
    ordered = [c for c in CLASS_IDS if c in present]
    extras = [c for c in classes if c not in CLASS_IDS]
    return ordered + extras


def train(
    config: TrainConfig,
    *,
    pretrained: bool = False,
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
    model = _build_model(config.backbone, len(bundle.classes), pretrained).to(device)
    set_backbone_frozen(model, True)
    optimizer = torch.optim.AdamW(
        filter(lambda p: p.requires_grad, model.parameters()), lr=config.learning_rate
    )
    criterion = nn.CrossEntropyLoss()
    best = -1.0
    best_epoch: int | None = None
    checkpoint_saved = False
    config.save_resolved(output / "resolved_config.json", bundle.classes)

    resolved_inspection = inspection
    if resolved_inspection is None:
        resolved_inspection = inspect_dataset(
            config.data_dir,
            seed=config.seed,
            grayscale=config.grayscale,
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
            resolved_inspection, seed=config.seed, limit=10
        )
        run_doc = build_initial_run_document(
            run_id=run_id or generate_run_id(),
            mode="real",
            config=config,
            pretrained=pretrained,
            device=device.type,
            torch_available=True,
            inspection=resolved_inspection,
            tracked_samples=tracked_payload,
        )
    else:
        run_doc = initial_run_doc
        resolved_tracked = list(tracked_records or [])
        run_doc["environment"]["device"] = device.type  # type: ignore[index]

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

    def persist(event_name: str) -> None:
        run_doc["duration_seconds"] = round(time.monotonic() - started_mono, 3)
        atomic_write_json(output / "training_run.json", run_doc)
        if on_event is not None:
            on_event(event_name, run_doc)

    try:
        persist("started")
        for epoch in range(config.epochs):
            if cancel_event is not None and cancel_event.is_set():
                raise TrainingCancelled("Training cancelled by user.")
            ep_started = time.monotonic()
            epoch_num = epoch + 1
            if epoch == config.warmup_epochs:
                set_backbone_frozen(model, False)
                optimizer = torch.optim.AdamW(
                    model.parameters(), lr=config.fine_tune_learning_rate
                )
            phase = "warmup" if epoch < config.warmup_epochs else "fine_tuning"
            current_lr = (
                float(config.learning_rate)
                if phase == "warmup"
                else float(config.fine_tune_learning_rate)
            )
            run_doc["phase"] = phase
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS[phase]
            persist("phase")

            model.train()
            running_loss = 0.0
            running_correct = 0
            running_total = 0
            for images, labels in train_loader:
                if cancel_event is not None and cancel_event.is_set():
                    raise TrainingCancelled("Training cancelled by user.")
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
            write_json(output / "metrics.json", metrics)

            val_acc = float(metrics["accuracy"])
            is_best = val_acc >= best
            if is_best:
                best = val_acc
                best_epoch = epoch_num
                save_checkpoint(
                    output / "best.pt", model, optimizer, epoch, bundle.classes, config
                )
                checkpoint_saved = True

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
                val_loss=float(metrics["val_loss"]),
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
                "val_loss": round(float(metrics["val_loss"]), 4),
                "val_accuracy": round(val_acc, 4),
                "val_macro_f1": round(float(metrics["macro_f1"]), 4),
                "duration_seconds": round(max(0.001, time.monotonic() - ep_started), 3),
                "is_best": is_best,
                "sample_predictions": sample_preds,
            }
            epochs_list: list[dict[str, object]] = run_doc["epochs"]  # type: ignore[assignment]
            epochs_list.append(epoch_record)
            run_doc["best_epoch"] = best_epoch
            run_doc["latest_evaluation"] = eval_payload
            run_doc["phase"] = phase
            run_doc["phase_explanation"] = PHASE_EXPLANATIONS[phase]
            run_doc["model_ready"] = checkpoint_saved
            persist("epoch")

        run_doc["state"] = "completed"
        run_doc["phase"] = "completed"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["completed"]
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = checkpoint_saved
        persist("completed")
        return output / "best.pt"
    except TrainingCancelled:
        run_doc["state"] = "cancelled"
        run_doc["phase"] = "cancelled"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["cancelled"]
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = checkpoint_saved
        persist("cancelled")
        raise
    except Exception as exc:
        run_doc["state"] = "failed"
        run_doc["phase"] = "failed"
        run_doc["phase_explanation"] = PHASE_EXPLANATIONS["failed"]
        run_doc["error"] = sanitize_error_message(exc)
        run_doc["finished_at"] = utc_now_iso()
        run_doc["model_ready"] = checkpoint_saved
        persist("failed")
        raise
