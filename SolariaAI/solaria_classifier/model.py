from __future__ import annotations

from torch import nn
from torchvision import models


def create_backbone(name: str, num_classes: int, pretrained: bool = True) -> nn.Module:
    """Factory keeps backbone replacement (for example mobilenet_v3_small) localized."""
    name = name.lower()
    if name in {"mobilenet_v3_small", "mobilenet-v3-small"}:
        weights = models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
        model = models.mobilenet_v3_small(weights=weights)
        model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, num_classes)
        return model
    if name in {"mobilenet_v3_large", "mobilenet-v3-large"}:
        weights = models.MobileNet_V3_Large_Weights.DEFAULT if pretrained else None
        model = models.mobilenet_v3_large(weights=weights)
        model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, num_classes)
        return model
    if name == "resnet18":
        weights = models.ResNet18_Weights.DEFAULT if pretrained else None
        model = models.resnet18(weights=weights)
        model.fc = nn.Linear(model.fc.in_features, num_classes)
        return model
    if name in {"efficientnet_b0", "efficientnet-b0"}:
        weights = models.EfficientNet_B0_Weights.DEFAULT if pretrained else None
        model = models.efficientnet_b0(weights=weights)
        model.classifier[1] = nn.Linear(model.classifier[1].in_features, num_classes)
        return model
    raise ValueError(
        f"Unsupported backbone {name!r}; expected mobilenet_v3_small, "
        "mobilenet_v3_large, resnet18, or efficientnet_b0"
    )


def get_classifier_head(model: nn.Module) -> nn.Module | None:
    head = getattr(model, "fc", None)
    if head is None:
        head = getattr(model, "classifier", None)
    return head if isinstance(head, nn.Module) else None


def set_backbone_frozen(model: nn.Module, frozen: bool) -> None:
    for parameter in model.parameters():
        parameter.requires_grad = not frozen
    if frozen:
        head = get_classifier_head(model)
        if head is not None:
            for parameter in head.parameters():
                parameter.requires_grad = True


def set_training_mode(
    model: nn.Module,
    *,
    backbone_frozen: bool,
    freeze_bn: bool = False,
) -> None:
    """Configure train/eval mode while optionally preserving pretrained BatchNorm stats."""
    if not backbone_frozen:
        model.train()
        if freeze_bn:
            for module in model.modules():
                if isinstance(module, nn.modules.batchnorm._BatchNorm):
                    module.eval()
        return
    model.eval()
    head = get_classifier_head(model)
    if head is not None:
        head.train()
        if freeze_bn:
            for module in head.modules():
                if isinstance(module, nn.modules.batchnorm._BatchNorm):
                    module.eval()
        return
    for module in model.modules():
        if freeze_bn and isinstance(module, nn.modules.batchnorm._BatchNorm):
            continue
        direct_params = list(module.parameters(recurse=False))
        if direct_params and any(p.requires_grad for p in direct_params):
            module.train()


def split_backbone_and_head_parameters(
    model: nn.Module,
) -> tuple[list[nn.Parameter], list[nn.Parameter]]:
    """Split trainable parameters into backbone and classifier head groups."""
    head = get_classifier_head(model)
    head_param_ids = {id(p) for p in head.parameters()} if head is not None else set()
    backbone_params = [
        p for p in model.parameters() if p.requires_grad and id(p) not in head_param_ids
    ]
    head_params = [
        p for p in model.parameters() if p.requires_grad and id(p) in head_param_ids
    ]
    return backbone_params, head_params
