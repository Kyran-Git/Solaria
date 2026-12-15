from __future__ import annotations

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader

from .data import DatasetBundle, test_loader
from .utils import confusion_matrix


@torch.no_grad()
def evaluate(
    model: torch.nn.Module,
    loader: DataLoader,
    classes: list[str],
    device: torch.device,
    *,
    criterion: torch.nn.Module | None = None,
    include_predictions: bool = False,
) -> dict[str, object]:
    model.eval()
    loss_fn = criterion if criterion is not None else nn.CrossEntropyLoss()
    targets: list[int] = []
    predictions: list[int] = []
    confidences: list[float] = []
    sample_details: list[dict[str, object]] = []
    total_loss = 0.0
    sample_idx = 0
    top_k = min(3, max(len(classes), 1))

    for images, labels in loader:
        target_dev = labels.to(device)
        output = model(images.to(device))
        batch_loss = float(loss_fn(output, target_dev).item())
        total_loss += batch_loss * int(labels.size(0))

        probabilities = torch.softmax(output, dim=1)
        pred = probabilities.argmax(1)
        top_probs, top_indices = torch.topk(probabilities, k=top_k, dim=1)

        pred_list = pred.cpu().tolist()
        label_list = labels.tolist()
        conf_list = probabilities.max(dim=1).values.detach().cpu().tolist()
        predictions.extend(pred_list)
        targets.extend(label_list)
        confidences.extend(conf_list)

        if include_predictions:
            top_probs_list = top_probs.detach().cpu().tolist()
            top_idx_list = top_indices.detach().cpu().tolist()
            for t_idx, p_idx, conf, row_probs, row_indices in zip(
                label_list, pred_list, conf_list, top_probs_list, top_idx_list
            ):
                sample_details.append(
                    {
                        "index": sample_idx,
                        "true_index": int(t_idx),
                        "true_label": classes[t_idx],
                        "predicted_index": int(p_idx),
                        "predicted_label": classes[p_idx],
                        "confidence": float(conf),
                        "correct": bool(p_idx == t_idx),
                        "top3": [
                            {"label": classes[idx], "confidence": float(prob)}
                            for idx, prob in zip(row_indices, row_probs)
                        ],
                    }
                )
                sample_idx += 1

    val_loss = float(total_loss / max(len(targets), 1))
    matrix = confusion_matrix(targets, predictions, len(classes))
    per_class_accuracy = {
        name: float(matrix[i, i] / matrix[i].sum()) if matrix[i].sum() else 0.0
        for i, name in enumerate(classes)
    }
    per_class_precision: dict[str, float] = {}
    per_class_recall: dict[str, float] = {}
    per_class_f1: dict[str, float] = {}
    for i, name in enumerate(classes):
        tp = int(matrix[i, i])
        fp = int(matrix[:, i].sum() - tp)
        fn = int(matrix[i, :].sum() - tp)
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
        per_class_precision[name] = precision
        per_class_recall[name] = recall
        per_class_f1[name] = f1
    macro_f1 = float(sum(per_class_f1.values()) / max(len(per_class_f1), 1))
    coverage_vs_accuracy: list[dict[str, float | int | None]] = []
    total_count = len(confidences)
    for threshold in (0.5, 0.6, 0.7, 0.8, 0.9):
        accepted_idx = [idx for idx, conf in enumerate(confidences) if float(conf) >= threshold]
        accepted_count = len(accepted_idx)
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
        accepted_correct = sum(1 for idx in accepted_idx if predictions[idx] == targets[idx])
        coverage_vs_accuracy.append(
            {
                "threshold": threshold,
                "accepted_count": accepted_count,
                "total_count": total_count,
                "accepted_fraction": float(accepted_count / max(total_count, 1)),
                "accepted_accuracy": float(accepted_correct / accepted_count),
            }
        )
    result: dict[str, object] = {
        "accuracy": float(np.trace(matrix) / max(matrix.sum(), 1)),
        "val_loss": val_loss,
        "per_class_accuracy": per_class_accuracy,
        "per_class_precision": per_class_precision,
        "per_class_recall": per_class_recall,
        "per_class_f1": per_class_f1,
        "macro_f1": macro_f1,
        "coverage_vs_accuracy": coverage_vs_accuracy,
        "confusion_matrix": matrix.tolist(),
    }
    if include_predictions:
        result["sample_details"] = sample_details
    return result


def evaluate_test(
    model: torch.nn.Module,
    bundle: DatasetBundle,
    batch_size: int,
    workers: int,
    device: torch.device,
) -> dict[str, object]:
    """Run final held-out evaluation strictly on the required test split."""
    return evaluate(model, test_loader(bundle, batch_size, workers), bundle.classes, device)
