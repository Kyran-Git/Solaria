import json
from pathlib import Path

import pytest
from PIL import Image

torch = pytest.importorskip("torch")

from solaria_classifier.classes import CLASS_IDS
from solaria_classifier.config import AugmentationConfig, TrainConfig
from solaria_classifier.data import IMAGENET_MEAN, IMAGENET_STD, build_datasets, check_class_set
from solaria_classifier.export import check_onnx_parity, export_onnx
from solaria_classifier.inference import OnnxClassifier
from solaria_classifier.model import (
    create_backbone,
    get_classifier_head,
    set_backbone_frozen,
    set_training_mode,
)
from solaria_classifier.utils import confusion_matrix, save_checkpoint, seed_everything


def _write_dataset(root: Path) -> None:
    for split in ("train", "val", "test"):
        for label, color in (("earth", (255, 0, 0)), ("mars", (0, 255, 0))):
            directory = root / split / label
            directory.mkdir(parents=True)
            Image.new("RGB", (24, 24), color).save(directory / "one.png")


def test_stable_mapping_and_tensor_shape(tmp_path: Path) -> None:
    _write_dataset(tmp_path)
    bundle = build_datasets(tmp_path, AugmentationConfig(image_size=16))
    assert bundle.class_to_idx == {"earth": 0, "mars": 1}
    assert bundle.test is not None
    image, label = bundle.train[0]
    assert image.shape == (3, 16, 16)
    assert label == 0


def test_required_class_set_has_ten_unique_ids() -> None:
    assert len(CLASS_IDS) == 10
    assert len(set(CLASS_IDS)) == 10
    assert CLASS_IDS == tuple(label.lower() for label in CLASS_IDS)


def test_retired_classes_are_rejected() -> None:
    for retired in ("satellite", "solar_system", "lunar_eclipse", "solar_eclipse", "asteroid"):
        with pytest.raises(ValueError, match="unsupported class folders"):
            check_class_set([retired], "Test split")


def test_mercury_is_a_valid_class() -> None:
    check_class_set(["mercury"], "Test split")


def test_dataset_with_retired_class_folder_fails(tmp_path: Path) -> None:
    _write_dataset(tmp_path)
    retired = tmp_path / "train" / "asteroid"
    retired.mkdir()
    Image.new("RGB", (24, 24), (0, 0, 255)).save(retired / "one.png")

    with pytest.raises(ValueError, match="unsupported class folders"):
        build_datasets(tmp_path, AugmentationConfig(image_size=16))


def test_confusion_matrix_and_seed() -> None:
    assert confusion_matrix([0, 1, 1], [0, 0, 1], 2).tolist() == [[1, 0], [1, 1]]
    seed_everything(7)
    first = torch.rand(2)
    seed_everything(7)
    assert torch.equal(first, torch.rand(2))


def test_default_backbone_is_mobilenet_v3_small(monkeypatch: pytest.MonkeyPatch) -> None:
    from solaria_classifier import cli, train

    default_cfg = TrainConfig(data_dir=".")
    assert default_cfg.backbone == "mobilenet_v3_small"
    assert default_cfg.pretrained is True
    assert default_cfg.grayscale is False

    captured: list[TrainConfig] = []
    monkeypatch.setattr(train, "train", captured.append)
    monkeypatch.setattr("sys.argv", ["solaria-classifier", "train", "some-dir"])
    cli.main()
    assert len(captured) == 1
    assert captured[0].backbone == "mobilenet_v3_small"
    assert captured[0].pretrained is True


def test_cli_train_no_pretrained_and_hyperparameter_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    from solaria_classifier import cli, train

    captured: list[TrainConfig] = []
    monkeypatch.setattr(train, "train", captured.append)
    monkeypatch.setattr(
        "sys.argv",
        [
            "solaria-classifier",
            "train",
            "some-dir",
            "--no-pretrained",
            "--learning-rate",
            "0.002",
            "--fine-tune-learning-rate",
            "0.0002",
            "--warmup-epochs",
            "3",
            "--grayscale",
        ],
    )
    cli.main()
    assert len(captured) == 1
    assert captured[0].pretrained is False
    assert captured[0].learning_rate == pytest.approx(0.002)
    assert captured[0].fine_tune_learning_rate == pytest.approx(0.0002)
    assert captured[0].warmup_epochs == 3
    assert captured[0].grayscale is True


@pytest.mark.parametrize(
    ("name", "attr"),
    [
        ("mobilenet_v3_small", "classifier"),
        ("mobilenet-v3-small", "classifier"),
        ("mobilenet_v3_large", "classifier"),
        ("mobilenet-v3-large", "classifier"),
        ("resnet18", "fc"),
        ("efficientnet_b0", "classifier"),
        ("efficientnet-b0", "classifier"),
    ],
)
def test_backbone_head(name: str, attr: str) -> None:
    model = create_backbone(name, 10, pretrained=False)
    head = getattr(model, attr)
    final_layer = head[-1] if isinstance(head, torch.nn.Sequential) else head
    assert isinstance(final_layer, torch.nn.Linear)
    assert final_layer.out_features == 10


def test_unknown_backbone_lists_supported_options() -> None:
    with pytest.raises(ValueError, match="mobilenet_v3_small.*mobilenet_v3_large.*resnet18"):
        create_backbone("vgg16", 10, pretrained=False)


@pytest.mark.parametrize(
    "name",
    ["mobilenet_v3_small", "mobilenet_v3_large", "resnet18", "efficientnet_b0"],
)
def test_set_backbone_frozen_and_unfrozen(name: str) -> None:
    model = create_backbone(name, 10, pretrained=False)
    set_backbone_frozen(model, True)
    if hasattr(model, "features"):
        assert all(not p.requires_grad for p in model.features.parameters())
        assert all(p.requires_grad for p in model.classifier.parameters())
    else:
        assert all(p.requires_grad for p in model.fc.parameters())
        assert all(
            not p.requires_grad
            for param_name, p in model.named_parameters()
            if not param_name.startswith("fc.")
        )

    set_backbone_frozen(model, False)
    assert all(p.requires_grad for p in model.parameters())


@pytest.mark.parametrize(
    "name",
    ["mobilenet_v3_small", "mobilenet_v3_large", "resnet18", "efficientnet_b0"],
)
def test_warmup_keeps_frozen_backbone_batchnorm_in_eval_mode(name: str) -> None:
    model = create_backbone(name, 10, pretrained=False)
    set_backbone_frozen(model, True)
    set_training_mode(model, backbone_frozen=True)

    bn_layers = [m for m in model.modules() if isinstance(m, torch.nn.BatchNorm2d)]
    assert bn_layers
    assert all(not bn.training for bn in bn_layers)
    head = get_classifier_head(model)
    assert head is not None and head.training is True

    before = [
        (bn.running_mean.clone(), bn.running_var.clone())
        for bn in bn_layers
        if bn.running_mean is not None and bn.running_var is not None
    ]
    _ = model(torch.randn(2, 3, 64, 64))
    after = [
        (bn.running_mean.clone(), bn.running_var.clone())
        for bn in bn_layers
        if bn.running_mean is not None and bn.running_var is not None
    ]
    for (m0, v0), (m1, v1) in zip(before, after):
        assert torch.equal(m0, m1)
        assert torch.equal(v0, v1)

    set_backbone_frozen(model, False)
    set_training_mode(model, backbone_frozen=False)
    assert all(bn.training for bn in bn_layers)

    set_training_mode(model, backbone_frozen=False, freeze_bn=True)
    assert all(not bn.training for bn in bn_layers)
    conv_layers = [m for m in model.modules() if isinstance(m, torch.nn.Conv2d)]
    assert conv_layers and all(conv.training for conv in conv_layers)
    bn_before = [
        (bn.running_mean.clone(), bn.running_var.clone())
        for bn in bn_layers
        if bn.running_mean is not None and bn.running_var is not None
    ]
    _ = model(torch.randn(2, 3, 64, 64))
    bn_after = [
        (bn.running_mean.clone(), bn.running_var.clone())
        for bn in bn_layers
        if bn.running_mean is not None and bn.running_var is not None
    ]
    for (m0, v0), (m1, v1) in zip(bn_before, bn_after):
        assert torch.equal(m0, m1)
        assert torch.equal(v0, v1)


def test_train_cosine_schedule_and_val_loss_tie_breaking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solaria_classifier import train as train_module

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    for split in ("train", "val", "test"):
        for label, color in (("earth", (20, 90, 220)), ("mars", (210, 60, 40))):
            directory = data_dir / split / label
            directory.mkdir(parents=True)
            for idx in range(2):
                Image.new("RGB", (32, 32), color).save(directory / f"{idx}.png")

    scripted = iter(
        [
            (0.5, 1.5),  # epoch 1 (warmup) -> best
            (0.5, 1.8),  # epoch 2 (warmup) -> tie, worse loss -> not best
            (0.5, 1.1),  # epoch 3 (fine_tuning) -> tie, better loss -> best
            (0.5, 1.2),  # epoch 4 (fine_tuning) -> tie, worse loss -> not best
            (0.75, 0.9),  # epoch 5 (fine_tuning) -> higher acc -> best
        ]
    )

    def _fake_evaluate(model, loader, classes, device, *, criterion=None, include_predictions=False):
        acc, val_loss = next(scripted)
        sample_details = [
            {
                "index": idx,
                "true_index": idx % len(classes),
                "true_label": classes[idx % len(classes)],
                "predicted_index": idx % len(classes),
                "predicted_label": classes[idx % len(classes)],
                "confidence": 0.8,
                "correct": True,
                "top3": [{"label": c, "confidence": 0.5} for c in classes[:2]],
            }
            for idx in range(len(loader.dataset))
        ]
        payload: dict[str, object] = {
            "accuracy": acc,
            "val_loss": val_loss,
            "per_class_accuracy": {c: acc for c in classes},
            "per_class_precision": {c: acc for c in classes},
            "per_class_recall": {c: acc for c in classes},
            "per_class_f1": {c: acc for c in classes},
            "macro_f1": acc,
            "coverage_vs_accuracy": [],
            "confusion_matrix": [[1, 0], [0, 1]],
        }
        if include_predictions:
            payload["sample_details"] = sample_details
        return payload

    monkeypatch.setattr(train_module, "evaluate", _fake_evaluate)

    config = TrainConfig(
        data_dir=str(data_dir),
        output_dir=str(out_dir),
        backbone="mobilenet_v3_small",
        epochs=5,
        warmup_epochs=2,
        batch_size=2,
        learning_rate=1e-3,
        fine_tune_learning_rate=1e-4,
        pretrained=False,
        augmentation=AugmentationConfig(image_size=32),
    )
    ckpt = train_module.train(config)
    assert ckpt.is_file()

    run_doc = json.loads((out_dir / "training_run.json").read_text(encoding="utf-8"))
    epochs = run_doc["epochs"]
    assert [ep["is_best"] for ep in epochs] == [True, False, True, False, True]
    assert run_doc["best_epoch"] == 5
    assert epochs[0]["learning_rate"] == pytest.approx(1e-3)
    assert epochs[1]["learning_rate"] == pytest.approx(1e-3)
    ft_lrs = [ep["learning_rate"] for ep in epochs[2:]]
    assert ft_lrs[0] == pytest.approx(1e-4)
    assert ft_lrs[0] > ft_lrs[1] > ft_lrs[2] > 0


def test_train_falls_back_gracefully_when_pretrained_download_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solaria_classifier import train as train_module

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    for split in ("train", "val", "test"):
        for label, color in (("earth", (20, 90, 220)), ("mars", (210, 60, 40))):
            directory = data_dir / split / label
            directory.mkdir(parents=True)
            for idx in range(2):
                Image.new("RGB", (32, 32), color).save(directory / f"{idx}.png")

    calls: list[bool] = []

    def _offline_backbone(name: str, num_classes: int, pretrained: bool = True):
        calls.append(pretrained)
        if pretrained:
            raise OSError("Simulated offline network error")
        return create_backbone(name, num_classes, pretrained=False)

    monkeypatch.setattr(train_module, "create_backbone", _offline_backbone)

    config = TrainConfig(
        data_dir=str(data_dir),
        output_dir=str(out_dir),
        backbone="mobilenet_v3_small",
        epochs=1,
        warmup_epochs=0,
        batch_size=2,
        pretrained=True,
        augmentation=AugmentationConfig(image_size=32),
    )
    ckpt = train_module.train(config)
    assert ckpt.is_file()
    assert calls == [True, False]

    resolved = json.loads((out_dir / "resolved_config.json").read_text(encoding="utf-8"))
    assert resolved["pretrained"] is False

    run_doc = json.loads((out_dir / "training_run.json").read_text(encoding="utf-8"))
    assert run_doc["config"]["pretrained"] is False
    warnings_list = run_doc["environment"]["dataset_warnings"]
    assert any("pretrained" in msg.lower() for msg in warnings_list), warnings_list


@pytest.mark.parametrize(
    "backbone",
    ["mobilenet_v3_small", "mobilenet_v3_large", "resnet18", "efficientnet_b0"],
)
def test_onnx_export_matches_pytorch(tmp_path: Path, backbone: str) -> None:
    pytest.importorskip("onnx")
    ort = pytest.importorskip("onnxruntime")
    import torch.optim

    classes = list(CLASS_IDS)
    config = TrainConfig(data_dir=str(tmp_path), output_dir=str(tmp_path), backbone=backbone)
    model = create_backbone(backbone, len(classes), pretrained=False)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    checkpoint = tmp_path / f"{backbone}.pt"
    save_checkpoint(checkpoint, model, optimizer, 0, classes, config)
    exported = tmp_path / f"{backbone}.onnx"
    export_onnx(checkpoint, exported)

    assert exported.is_file()
    assert not Path(f"{exported}.data").exists()

    metadata = json.loads(Path(f"{exported}.metadata.json").read_text(encoding="utf-8"))
    assert metadata == {
        "backbone": backbone,
        "resize": [224, 224],
        "resize_method": "bilinear",
        "pad_to_square": True,
        "channels": "RGB (grayscale replicated to 3)",
        "mean": list(IMAGENET_MEAN),
        "std": list(IMAGENET_STD),
        "labels": classes,
    }

    session = ort.InferenceSession(str(exported), providers=["CPUExecutionProvider"])
    inp, out = session.get_inputs()[0], session.get_outputs()[0]
    assert inp.name == "images"
    assert out.name == "logits"
    assert not isinstance(inp.shape[0], int)
    assert not isinstance(out.shape[0], int)
    for batch_size in (1, 2, 4):
        sample = torch.randn(batch_size, 3, 224, 224).numpy()
        logits = session.run(None, {"images": sample})[0]
        assert logits.shape == (batch_size, len(classes))

    assert check_onnx_parity(checkpoint, exported) <= 1e-4

    if backbone.startswith("mobilenet"):
        classifier = OnnxClassifier(exported)
        assert classifier.metadata["backbone"] == backbone
        assert classifier.classes == classes
        probs = classifier.probabilities(Image.new("RGB", (224, 224), (128, 64, 32)))
        assert probs.shape == (len(classes),)
        assert abs(float(probs.sum()) - 1.0) < 1e-6


def test_mobilenet_onnx_classifier_preserves_permuted_class_order(tmp_path: Path) -> None:
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    import torch.optim

    permuted = list(reversed(CLASS_IDS))
    config = TrainConfig(
        data_dir=str(tmp_path),
        output_dir=str(tmp_path),
        backbone="mobilenet_v3_small",
    )
    model = create_backbone("mobilenet_v3_small", len(permuted), pretrained=False)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    checkpoint = tmp_path / "permuted.pt"
    save_checkpoint(checkpoint, model, optimizer, 0, permuted, config)
    exported = tmp_path / "permuted.onnx"
    export_onnx(checkpoint, exported)

    assert exported.is_file()
    assert not Path(f"{exported}.data").exists()

    classifier = OnnxClassifier(exported)
    assert classifier.metadata["backbone"] == "mobilenet_v3_small"
    assert classifier.classes == permuted
    probs = classifier.probabilities(Image.new("RGB", (224, 224), (20, 40, 60)))
    assert probs.shape == (len(permuted),)
    assert abs(float(probs.sum()) - 1.0) < 1e-6


def test_export_and_parity_resolve_runs_directory_and_create_output_dir(tmp_path: Path) -> None:
    pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    import torch.optim

    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "20261202T020000Z_abc123"
    run_dir.mkdir(parents=True)
    classes = list(CLASS_IDS)
    config = TrainConfig(
        data_dir=str(tmp_path),
        output_dir=str(run_dir),
        backbone="mobilenet_v3_small",
    )
    model = create_backbone("mobilenet_v3_small", len(classes), pretrained=False)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3)
    save_checkpoint(run_dir / "best.pt", model, optimizer, 0, classes, config)

    exported = runs_dir / "classroom" / "model.onnx"
    export_onnx(runs_dir, exported)

    assert exported.is_file()
    assert Path(f"{exported}.metadata.json").is_file()
    assert check_onnx_parity(runs_dir, exported) <= 1e-4


@pytest.mark.parametrize(
    ("pretrained", "batch_size", "expected_freeze_bn"),
    [
        (True, 8, True),
        (True, 16, True),
        (True, 32, False),
        (False, 8, False),
    ],
)
def test_train_freezes_pretrained_bn_stats_for_small_batches(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    pretrained: bool,
    batch_size: int,
    expected_freeze_bn: bool,
) -> None:
    from solaria_classifier import train as train_module

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    for split in ("train", "val", "test"):
        for label, color in (("earth", (20, 90, 220)), ("mars", (210, 60, 40))):
            directory = data_dir / split / label
            directory.mkdir(parents=True)
            for idx in range(2):
                Image.new("RGB", (32, 32), color).save(directory / f"{idx}.png")

    monkeypatch.setattr(
        train_module,
        "create_backbone",
        lambda name, num_classes, pretrained=True: create_backbone(
            name, num_classes, pretrained=False
        ),
    )

    observed: list[tuple[bool, bool]] = []
    real_set_training_mode = train_module.set_training_mode

    def _spy_set_training_mode(model, *, backbone_frozen: bool, freeze_bn: bool = False):
        observed.append((backbone_frozen, freeze_bn))
        return real_set_training_mode(model, backbone_frozen=backbone_frozen, freeze_bn=freeze_bn)

    monkeypatch.setattr(train_module, "set_training_mode", _spy_set_training_mode)

    config = TrainConfig(
        data_dir=str(data_dir),
        output_dir=str(out_dir),
        backbone="mobilenet_v3_small",
        epochs=2,
        warmup_epochs=1,
        batch_size=batch_size,
        pretrained=pretrained,
        augmentation=AugmentationConfig(image_size=32),
    )
    train_module.train(config)
    assert observed == [(True, expected_freeze_bn), (False, expected_freeze_bn)]


def test_train_runs_evaluate_test_once_on_best_checkpoint_and_writes_best_metrics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solaria_classifier import train as train_module

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    for split in ("train", "val", "test"):
        for label, color in (("earth", (20, 90, 220)), ("mars", (210, 60, 40))):
            directory = data_dir / split / label
            directory.mkdir(parents=True)
            for idx in range(2):
                Image.new("RGB", (32, 32), color).save(directory / f"{idx}.png")

    scripted = iter([(0.75, 0.8), (0.25, 1.9)])
    test_calls: list[int] = []

    def _fake_evaluate(model, loader, classes, device, *, criterion=None, include_predictions=False):
        acc, val_loss = next(scripted)
        sample_details = [
            {
                "index": idx,
                "true_index": idx % len(classes),
                "true_label": classes[idx % len(classes)],
                "predicted_index": idx % len(classes),
                "predicted_label": classes[idx % len(classes)],
                "confidence": 0.8,
                "correct": True,
                "top3": [{"label": c, "confidence": 0.5} for c in classes[:2]],
            }
            for idx in range(len(loader.dataset))
        ]
        payload: dict[str, object] = {
            "accuracy": acc,
            "val_loss": val_loss,
            "per_class_accuracy": {c: acc for c in classes},
            "per_class_precision": {c: acc for c in classes},
            "per_class_recall": {c: acc for c in classes},
            "per_class_f1": {c: acc for c in classes},
            "macro_f1": acc,
            "coverage_vs_accuracy": [
                {"threshold": 0.6, "accepted_fraction": 1.0, "accepted_accuracy": acc}
            ],
            "confusion_matrix": [[2, 0], [0, 2]],
        }
        if include_predictions:
            payload["sample_details"] = sample_details
        return payload

    real_eval_test = train_module.evaluate_test

    def _spy_eval_test(model, bundle, batch_size, workers, device):
        test_calls.append(len(bundle.test))
        return real_eval_test(model, bundle, batch_size, workers, device)

    monkeypatch.setattr(train_module, "evaluate", _fake_evaluate)
    monkeypatch.setattr(train_module, "evaluate_test", _spy_eval_test)

    config = TrainConfig(
        data_dir=str(data_dir),
        output_dir=str(out_dir),
        backbone="mobilenet_v3_small",
        epochs=2,
        warmup_epochs=1,
        batch_size=2,
        pretrained=False,
        augmentation=AugmentationConfig(image_size=32),
    )
    train_module.train(config)

    assert test_calls == [4]
    metrics_json = json.loads((out_dir / "metrics.json").read_text(encoding="utf-8"))
    # metrics.json must reflect best epoch (epoch 1, acc 0.75), not degraded final epoch (0.25).
    assert metrics_json["accuracy"] == pytest.approx(0.75)

    run_doc = json.loads((out_dir / "training_run.json").read_text(encoding="utf-8"))
    assert run_doc["best_epoch"] == 1
    assert run_doc["best_evaluation"]["epoch"] == 1
    assert run_doc["best_evaluation"]["accuracy"] == pytest.approx(1.0)
    assert run_doc["test_evaluation"] is not None
    assert run_doc["test_evaluation"]["epoch"] == 1
    assert run_doc["test_evaluation"]["sample_count"] == 4
    assert 0.0 <= run_doc["test_evaluation"]["accuracy"] <= 1.0


def test_c6_unified_val_loss_checkpointing_and_early_stopping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solaria_classifier import train as train_module

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    for split in ("train", "val", "test"):
        for label, color in (("earth", (20, 90, 220)), ("mars", (210, 60, 40))):
            directory = data_dir / split / label
            directory.mkdir(parents=True)
            for idx in range(2):
                Image.new("RGB", (32, 32), color).save(directory / f"{idx}.png")

    # Epoch 1 (warmup): loss=1.50, acc=0.50 -> best
    # Epoch 2 (ft): loss=1.10, acc=0.50 -> best (lower val_loss)
    # Epoch 3 (ft): loss=1.10, acc=0.75 -> best (val_loss tie <=1e-4, higher acc), es_wait=1
    # Epoch 4 (ft): loss=1.30, acc=0.75 -> not best, es_wait=2 -> triggers early stop (patience=2)
    scripted = iter([(0.50, 1.50), (0.50, 1.10), (0.75, 1.10), (0.75, 1.30), (0.75, 1.40)])

    def _fake_evaluate(model, loader, classes, device, *, criterion=None, include_predictions=False):
        acc, val_loss = next(scripted)
        sample_details = [
            {
                "index": idx,
                "true_index": idx % len(classes),
                "true_label": classes[idx % len(classes)],
                "predicted_index": idx % len(classes),
                "predicted_label": classes[idx % len(classes)],
                "confidence": 0.4,
                "correct": True,
                "top3": [{"label": c, "confidence": 0.4} for c in classes[:2]],
            }
            for idx in range(len(loader.dataset))
        ]
        payload: dict[str, object] = {
            "accuracy": acc,
            "val_loss": val_loss,
            "per_class_accuracy": {c: acc for c in classes},
            "per_class_precision": {c: acc for c in classes},
            "per_class_recall": {c: acc for c in classes},
            "per_class_f1": {c: acc for c in classes},
            "macro_f1": acc,
            "coverage_vs_accuracy": [
                {
                    "threshold": 0.9,
                    "accepted_count": 0,
                    "total_count": 4,
                    "accepted_fraction": 0.0,
                    "accepted_accuracy": None,
                }
            ],
            "confusion_matrix": [[2, 0], [0, 2]],
        }
        if include_predictions:
            payload["sample_details"] = sample_details
        return payload

    monkeypatch.setattr(train_module, "evaluate", _fake_evaluate)

    config = TrainConfig(
        data_dir=str(data_dir),
        output_dir=str(out_dir),
        backbone="mobilenet_v3_small",
        epochs=10,
        warmup_epochs=1,
        batch_size=2,
        pretrained=False,
        early_stopping=True,
        early_stopping_patience=2,
        augmentation=AugmentationConfig(image_size=32),
    )
    train_module.train(config)

    run_doc = json.loads((out_dir / "training_run.json").read_text(encoding="utf-8"))
    assert len(run_doc["epochs"]) == 4
    assert [ep["is_best"] for ep in run_doc["epochs"]] == [True, True, True, False]
    assert run_doc["best_epoch"] == 3
    assert run_doc["early_stopped"] is True
    assert run_doc["stopped_epoch"] == 4
    # T8: empty coverage threshold row reports None instead of 0.0 plus integer counts.
    cov_90 = next(
        row
        for row in run_doc["best_evaluation"]["coverage_vs_accuracy"]
        if row["threshold"] == 0.9
    )
    assert cov_90["accepted_count"] == 0
    assert cov_90["total_count"] == 4
    assert cov_90["accepted_accuracy"] is None


def test_t20_reason_code_catalogue_completeness_and_plain_style() -> None:
    from solaria_classifier.reason_codes import REASON_CODE_CATALOGUE, describe_reason_code

    expected_codes = {
        "CONF_BELOW_THRESHOLD",
        "no_drawing_found",
        "too_blurry",
        "too_dark",
        "too_bright",
        "low_contrast",
        "drawing_too_small",
        "drawing_off_centre",
        "QUALITY_REJECTED",
        "REVIEW_CONFLICT",
        "NOT_FOUND",
        "UNAUTHORIZED",
        "SERVICE_TOKEN_MISSING",
        "SERVICE_UNAVAILABLE",
        "MODEL_UNAVAILABLE",
        "QUEUE_FULL",
        "SCAN_TIMEOUT",
        "INPUT_INVALID",
        "INTERNAL_ERROR",
        "TRAINING_UNAVAILABLE",
        "TRAINING_ACTIVE",
        "TRAINING_NOT_ACTIVE",
    }
    assert expected_codes.issubset(set(REASON_CODE_CATALOGUE))
    for code in expected_codes:
        entry = describe_reason_code(code)
        assert entry is not None and entry["code"] == code
        assert set(entry) == {"code", "audience", "teacher_message", "student_message", "action"}
        for value in entry.values():
            assert isinstance(value, str) and value.strip()
            assert "\u2014" not in value and ";" not in value
