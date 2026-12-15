"""T20 docs-vs-code, schema-vs-code, C4, C8, and C9 synchronization tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from solaria_classifier.classes import CLASS_IDS
from solaria_classifier.config import TrainConfig
from solaria_classifier.reason_codes import REASON_CODE_CATALOGUE
from solaria_classifier.scan_processor import ServiceError
from solaria_classifier.training_manager import TrainingManager, _validate_start_payload
from solaria_classifier.training_telemetry import SUPPORTED_BACKBONES
from solaria_vision.quality import QUALITY_HINTS

SOLARIA_AI_ROOT = Path(__file__).parents[1]
REPO_ROOT = SOLARIA_AI_ROOT.parent
SCHEMA_DIR = SOLARIA_AI_ROOT / "docs" / "schemas"
WEB_INDEX = SOLARIA_AI_ROOT / "solaria_classifier" / "web" / "index.html"

TRACKED_DOCS = (
    REPO_ROOT / "README.md",
    SOLARIA_AI_ROOT / "TEACHER_GUIDE.md",
    SOLARIA_AI_ROOT / "STUDENT_GUIDE.md",
)
OPTIONAL_LOCAL_DOCS = (
    SOLARIA_AI_ROOT / "DEVELOPER_GUIDE.md",
    SOLARIA_AI_ROOT / "COLLECTION_HANDOUT.md",
)

USERNAME_PATH_RE = re.compile(r"C:[/\\]Users[/\\]", re.IGNORECASE)
UNVERIFIED_KSSM_RE = re.compile(r"\b(?:Form\s*2\s+Bab|Bab\s*11|Bab\s*12)\b", re.IGNORECASE)


def _read_if_present(path: Path) -> str | None:
    return path.read_text(encoding="utf-8") if path.is_file() else None


def test_tracked_docs_match_canonical_classes_and_quality_codes() -> None:
    for doc in TRACKED_DOCS:
        text = doc.read_text(encoding="utf-8")
        for cls in CLASS_IDS:
            assert cls in text, f"{doc.name} missing canonical class {cls!r}"

    student_guide = (SOLARIA_AI_ROOT / "STUDENT_GUIDE.md").read_text(encoding="utf-8")
    for code in QUALITY_HINTS:
        assert code in student_guide, f"STUDENT_GUIDE.md missing quality code {code!r}"
        assert code in REASON_CODE_CATALOGUE, f"reason_codes.py missing quality code {code!r}"


def test_schemas_match_code_classes_backbones_and_epoch_cap() -> None:
    runtime_schema = json.loads((SCHEMA_DIR / "runtime_v1.schema.json").read_text(encoding="utf-8"))
    training_schema = json.loads(
        (SCHEMA_DIR / "training_v1.schema.json").read_text(encoding="utf-8")
    )

    assert set(runtime_schema["$defs"]["class"]["enum"]) == set(CLASS_IDS)
    assert set(training_schema["$defs"]["classId"]["enum"]) == set(CLASS_IDS)
    assert set(runtime_schema["$defs"]["qualityCode"]["enum"]) == set(QUALITY_HINTS)
    assert tuple(training_schema["$defs"]["backbone"]["enum"]) == SUPPORTED_BACKBONES

    schema_max_epochs = training_schema["$defs"]["trainingDataset"]["properties"]["defaults"][
        "properties"
    ]["epochs"]["maximum"]
    assert schema_max_epochs == 100
    assert _validate_start_payload({"epochs": 100})["epochs"] == 100
    with pytest.raises(ServiceError):
        _validate_start_payload({"epochs": 101})


def test_reason_code_catalogue_covers_guide_and_core_wire_codes() -> None:
    assert "CONF_BELOW_THRESHOLD" in REASON_CODE_CATALOGUE
    teacher_guide = (SOLARIA_AI_ROOT / "TEACHER_GUIDE.md").read_text(encoding="utf-8")
    for code in ("SERVICE_TOKEN_MISSING", "UNAUTHORIZED", "QUALITY_REJECTED", "REVIEW_CONFLICT", "NOT_FOUND"):
        assert code in teacher_guide
        assert code in REASON_CODE_CATALOGUE

    for code, entry in REASON_CODE_CATALOGUE.items():
        assert entry["code"] == code
        for field in ("audience", "teacher_message", "student_message", "action"):
            assert entry[field].strip(), f"{code} has empty {field}"
            assert not USERNAME_PATH_RE.search(entry[field])
            assert not UNVERIFIED_KSSM_RE.search(entry[field])


def test_readme_and_teacher_guide_match_training_defaults_and_dataset_counts() -> None:
    cfg = TrainConfig(data_dir="data")
    api_defaults = TrainingManager(data_dir="", runs_dir="").dataset_info()["defaults"]
    assert api_defaults["early_stopping"] is cfg.early_stopping
    assert api_defaults["early_stopping_patience"] == cfg.early_stopping_patience

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    teacher_guide = (SOLARIA_AI_ROOT / "TEACHER_GUIDE.md").read_text(encoding="utf-8")

    for label, text in (("README.md", readme), ("TEACHER_GUIDE.md", teacher_guide)):
        assert "100" in text, f"{label} should reflect 100 sample drawings"
        assert "OPTION_A_VS_OPTION_B.md" not in text, f"{label} has broken OPTION_A_VS_OPTION_B link"
        assert "80 .jpg" not in text and "8 per class" not in text, f"{label} has stale 80-image count"
        assert "for the projector" not in text.lower(), f"{label} violates never-projected decision"
        assert "3e-4" not in text and "1e-5" not in text, f"{label} has stale learning rates"
        assert "Demo mode: Synthetic result, not real recognition." in text, (
            f"{label} missing C8 verbatim Demo mode banner"
        )

    assert f"batch_size={cfg.batch_size}" in readme
    assert "learning_rate=1e-3" in readme
    assert "fine_tune_learning_rate=1e-4" in readme
    assert cfg.backbone in readme

    for preset in ("`5`", "`10`", "`20`", "`30`", "`50`", "`100`"):
        assert preset in teacher_guide, f"TEACHER_GUIDE.md missing epoch preset {preset}"
    assert "30%" in teacher_guide and "90%" in teacher_guide and "60%" in teacher_guide


def test_docs_schemas_and_console_html_obey_c4_c8_and_c9() -> None:
    index_html = WEB_INDEX.read_text(encoding="utf-8")
    assert "Demo mode: Synthetic result, not real recognition." in index_html

    targets: list[tuple[str, str]] = [
        ("web/index.html", index_html),
        *((p.name, p.read_text(encoding="utf-8")) for p in TRACKED_DOCS),
        *((p.name, p.read_text(encoding="utf-8")) for p in sorted(SCHEMA_DIR.glob("*.schema.json"))),
    ]
    for opt in OPTIONAL_LOCAL_DOCS:
        content = _read_if_present(opt)
        if content is not None:
            targets.append((opt.name, content))

    for name, text in targets:
        assert not USERNAME_PATH_RE.search(text), f"C9 username path leaked in {name}"
        assert not UNVERIFIED_KSSM_RE.search(text), f"C4 unverified KSSM chapter in {name}"
