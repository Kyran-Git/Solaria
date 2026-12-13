from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

SPLIT_RATIOS: dict[str, float] = {"train": 0.7, "val": 0.2, "test": 0.1}


@dataclass
class AugmentationConfig:
    image_size: int = 224
    rotation: float = 12.0
    scale_jitter: tuple[float, float] = (0.85, 1.15)
    translate: tuple[float, float] = (0.06, 0.06)
    brightness_jitter: float = 0.15
    contrast_jitter: float = 0.15
    random_grayscale_prob: float = 0.15
    horizontal_flip: bool = False
    line_thickness: float = 0.0
    noise_std: float = 0.02


@dataclass
class TrainConfig:
    data_dir: str
    output_dir: str = "runs"
    backbone: str = "mobilenet_v3_small"
    epochs: int = 10
    batch_size: int = 8
    learning_rate: float = 1e-3
    fine_tune_learning_rate: float = 1e-4
    warmup_epochs: int = 2
    num_workers: int = 0
    seed: int = 42
    grayscale: bool = False
    pretrained: bool = True
    early_stopping: bool = True
    early_stopping_patience: int = 6
    augmentation: AugmentationConfig = field(default_factory=AugmentationConfig)

    def save_resolved(self, path: Path, classes: list[str]) -> None:
        value = asdict(self)
        value["classes"] = classes
        path.write_text(json.dumps(value, indent=2), encoding="utf-8")
