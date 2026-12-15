"""Background training lifecycle manager for the Solaria HTTP runtime.

Never imports PyTorch at module import time; real training imports torch
lazily inside the dedicated ``solaria-train`` daemon thread.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import math
import os
import tempfile
import threading
from collections import OrderedDict
from contextlib import nullcontext
from pathlib import Path

from .config import AugmentationConfig, TrainConfig
from .scan_processor import ServiceError
from .training_telemetry import (
    PHASE_EXPLANATIONS,
    RUN_ID_PATTERN,
    SUPPORTED_BACKBONES,
    TrainingCancelled,
    atomic_write_json,
    build_initial_run_document,
    build_status_from_run,
    check_cached_backbones,
    compute_readiness_tier,
    discover_default_data_dir,
    generate_run_id,
    inspect_dataset,
    is_torch_available,
    materialize_split_dir,
    run_demo_training,
    sanitize_error_message,
    select_tracked_samples,
    summarize_run,
    uncached_backbone_warning,
    utc_now_iso,
    validate_run_id,
)

MAX_CACHED_RUNS = 10
MAX_LISTED_RUNS = 50
ALLOWED_START_KEYS: frozenset[str] = frozenset(
    {
        "mode",
        "epochs",
        "warmup_epochs",
        "batch_size",
        "backbone",
        "learning_rate",
        "fine_tune_learning_rate",
        "seed",
        "grayscale",
        "pretrained",
        "early_stopping",
        "early_stopping_patience",
        "step_delay_ms",
    }
)


def _resolve_runs_dir(explicit: str | Path | None) -> Path | None:
    if explicit is not None:
        raw = str(explicit).strip()
        return Path(raw) if raw else None
    env_dir = os.environ.get("SOLARIA_RUNS_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path("runs")


def _validate_start_payload(payload: object) -> dict[str, object]:
    if not isinstance(payload, dict):
        raise ServiceError(400, "INPUT_INVALID", "Supply a JSON object.")
    unknown = sorted(set(payload) - ALLOWED_START_KEYS)
    if unknown:
        raise ServiceError(
            400,
            "INPUT_INVALID",
            f"Unsupported training setting(s): {', '.join(unknown)}.",
        )

    mode = payload.get("mode", "demo")
    if mode not in {"demo", "real"}:
        raise ServiceError(400, "INPUT_INVALID", "Mode must be 'demo' or 'real'.")

    epochs = payload.get("epochs", 20)
    if type(epochs) is not int or not 1 <= epochs <= 100:
        raise ServiceError(400, "INPUT_INVALID", "Epochs must be an integer between 1 and 100.")

    warmup_epochs = payload.get("warmup_epochs", min(2, epochs))
    if type(warmup_epochs) is not int or not 0 <= warmup_epochs <= epochs:
        raise ServiceError(
            400,
            "INPUT_INVALID",
            "Warmup epochs must be an integer between 0 and epochs.",
        )

    batch_size = payload.get("batch_size", 8)
    if type(batch_size) is not int or not 2 <= batch_size <= 64:
        raise ServiceError(
            400, "INPUT_INVALID", "Batch size must be an integer between 2 and 64."
        )

    backbone = payload.get("backbone", "mobilenet_v3_small")
    if not isinstance(backbone, str) or backbone not in SUPPORTED_BACKBONES:
        raise ServiceError(
            400,
            "INPUT_INVALID",
            f"Backbone must be one of: {', '.join(SUPPORTED_BACKBONES)}.",
        )

    learning_rate = payload.get("learning_rate", 1e-3)
    if (
        isinstance(learning_rate, bool)
        or not isinstance(learning_rate, (int, float))
        or not math.isfinite(float(learning_rate))
        or not 1e-6 <= float(learning_rate) <= 1.0
    ):
        raise ServiceError(
            400, "INPUT_INVALID", "Learning rate must be between 1e-6 and 1.0."
        )

    fine_tune_learning_rate = payload.get("fine_tune_learning_rate", 1e-4)
    if (
        isinstance(fine_tune_learning_rate, bool)
        or not isinstance(fine_tune_learning_rate, (int, float))
        or not math.isfinite(float(fine_tune_learning_rate))
        or not 1e-7 <= float(fine_tune_learning_rate) <= 1.0
    ):
        raise ServiceError(
            400,
            "INPUT_INVALID",
            "Fine-tune learning rate must be between 1e-7 and 1.0.",
        )

    seed = payload.get("seed", 42)
    if type(seed) is not int or not 0 <= seed <= 2_147_483_647:
        raise ServiceError(
            400, "INPUT_INVALID", "Seed must be a non-negative 32-bit integer."
        )

    grayscale = payload.get("grayscale", False)
    if type(grayscale) is not bool:
        raise ServiceError(400, "INPUT_INVALID", "Grayscale must be a boolean.")

    pretrained = payload.get("pretrained", True)
    if type(pretrained) is not bool:
        raise ServiceError(400, "INPUT_INVALID", "Pretrained must be a boolean.")

    early_stopping = payload.get("early_stopping", True)
    if type(early_stopping) is not bool:
        raise ServiceError(400, "INPUT_INVALID", "Early stopping must be a boolean.")

    early_stopping_patience = payload.get("early_stopping_patience", 6)
    if type(early_stopping_patience) is not int or not 1 <= early_stopping_patience <= 50:
        raise ServiceError(
            400,
            "INPUT_INVALID",
            "Early stopping patience must be an integer between 1 and 50.",
        )

    step_delay_ms = payload.get("step_delay_ms", 650)
    if type(step_delay_ms) is not int or not 0 <= step_delay_ms <= 2000:
        raise ServiceError(
            400, "INPUT_INVALID", "Step delay must be an integer between 0 and 2000 ms."
        )

    return {
        "mode": mode,
        "epochs": epochs,
        "warmup_epochs": warmup_epochs,
        "batch_size": batch_size,
        "backbone": backbone,
        "learning_rate": float(learning_rate),
        "fine_tune_learning_rate": float(fine_tune_learning_rate),
        "seed": seed,
        "grayscale": grayscale,
        "pretrained": pretrained,
        "early_stopping": early_stopping,
        "early_stopping_patience": early_stopping_patience,
        "step_delay_ms": step_delay_ms,
    }


class TrainingManager:
    """Coordinates background demo/real training jobs and run telemetry."""

    def __init__(
        self,
        *,
        data_dir: str | Path | None = None,
        runs_dir: str | Path | None = None,
    ) -> None:
        self.data_dir = discover_default_data_dir(data_dir)
        self.runs_dir = _resolve_runs_dir(runs_dir)
        self._lock = threading.RLock()
        self._runs_cache: OrderedDict[str, dict[str, object]] = OrderedDict()
        self._current_run_id: str | None = None
        self._active_run_id: str | None = None
        self._thread: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._closed = False
        self._reconcile_orphaned_runs()

    def _reconcile_orphaned_runs(self) -> None:
        if self.runs_dir is None or not self.runs_dir.is_dir():
            return
        try:
            entries = list(self.runs_dir.iterdir())
        except OSError:
            return
        for entry in entries:
            if not entry.is_dir() or not RUN_ID_PATTERN.fullmatch(entry.name):
                continue
            loaded = self._load_run_from_disk(entry.name)
            if loaded is None or loaded.get("state") != "running":
                continue
            loaded["state"] = "failed"
            loaded["phase"] = "failed"
            loaded["phase_explanation"] = PHASE_EXPLANATIONS["failed"]
            loaded["model_ready"] = False
            loaded["finished_at"] = utc_now_iso()
            loaded["error"] = "Interrupted by service restart before completion."
            self._persist_run(loaded)

    def _cache_put(self, run_id: str, run_doc: dict[str, object]) -> None:
        self._runs_cache[run_id] = copy.deepcopy(run_doc)
        self._runs_cache.move_to_end(run_id)
        while len(self._runs_cache) > MAX_CACHED_RUNS:
            oldest_id = next(iter(self._runs_cache))
            if oldest_id == self._active_run_id or oldest_id == self._current_run_id:
                if len(self._runs_cache) == 1:
                    break
                # Move active/current run to end and evict the next oldest instead.
                self._runs_cache.move_to_end(oldest_id)
                continue
            self._runs_cache.popitem(last=False)

    def _persist_run(self, run_doc: dict[str, object]) -> bool:
        if self.runs_dir is None:
            return False
        run_id = str(run_doc["run_id"])
        try:
            atomic_write_json(self.runs_dir / run_id / "training_run.json", run_doc)
            return True
        except OSError:
            return False

    def _load_run_from_disk(self, run_id: str) -> dict[str, object] | None:
        if self.runs_dir is None or not self.runs_dir.is_dir():
            return None
        path = self.runs_dir / run_id / "training_run.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        if not isinstance(data, dict) or data.get("run_id") != run_id:
            return None
        return data

    def status(self) -> dict[str, object]:
        with self._lock:
            run_doc = (
                self._runs_cache.get(self._current_run_id)
                if self._current_run_id is not None
                else None
            )
            return build_status_from_run(run_doc)

    def _split_manifest_path(self) -> Path | None:
        if self.runs_dir is None:
            return None
        return self.runs_dir / "split_manifest.json"

    def dataset_info(self) -> dict[str, object]:
        torch_available = is_torch_available()
        cached_backbones = check_cached_backbones()
        cache_warnings = [
            warning
            for backbone in SUPPORTED_BACKBONES
            if (warning := uncached_backbone_warning(backbone, cached_backbones)) is not None
        ]
        inspection = inspect_dataset(
            self.data_dir,
            allow_synthetic_fallback=False,
            include_examples=True,
            split_manifest_path=self._split_manifest_path(),
            persist_split_manifest=False,
        )
        return {
            "api_version": "api_v1",
            "available": inspection.available,
            "torch_available": torch_available,
            "dataset_source": inspection.dataset_source,
            "dataset_summary": inspection.summary,
            "supported_backbones": list(SUPPORTED_BACKBONES),
            "cached_backbones": cached_backbones,
            "cache_warnings": cache_warnings,
            "defaults": {
                "mode": "demo",
                "backbone": "mobilenet_v3_small",
                "epochs": 20,
                "warmup_epochs": 2,
                "batch_size": 8,
                "learning_rate": 1e-3,
                "fine_tune_learning_rate": 1e-4,
                "seed": 42,
                "grayscale": False,
                "pretrained": True,
                "early_stopping": True,
                "early_stopping_patience": 6,
                "step_delay_ms": 650,
            },
        }

    def list_runs(self) -> dict[str, object]:
        with self._lock:
            active_id = self._active_run_id
            runs_by_id: dict[str, dict[str, object]] = {
                run_id: summarize_run(doc) for run_id, doc in self._runs_cache.items()
            }

        if self.runs_dir is not None and self.runs_dir.is_dir():
            try:
                entries = sorted(self.runs_dir.iterdir(), key=lambda p: p.name, reverse=True)
            except OSError:
                entries = []
            for entry in entries:
                if not entry.is_dir() or not RUN_ID_PATTERN.fullmatch(entry.name):
                    continue
                if entry.name in runs_by_id:
                    continue
                loaded = self._load_run_from_disk(entry.name)
                if loaded is not None:
                    runs_by_id[entry.name] = summarize_run(loaded)
                if len(runs_by_id) >= MAX_LISTED_RUNS * 2:
                    break

        ordered = sorted(
            runs_by_id.values(),
            key=lambda item: (str(item["created_at"]), str(item["run_id"])),
            reverse=True,
        )[:MAX_LISTED_RUNS]
        return {
            "api_version": "api_v1",
            "active_run_id": active_id,
            "runs": ordered,
        }

    def get_run(self, run_id: str) -> dict[str, object]:
        try:
            validated = validate_run_id(run_id)
        except ValueError as exc:
            raise ServiceError(400, "INPUT_INVALID", str(exc)) from None

        with self._lock:
            cached = self._runs_cache.get(validated)
            if cached is not None:
                return {"api_version": "api_v1", "run": copy.deepcopy(cached)}

        loaded = self._load_run_from_disk(validated)
        if loaded is None:
            raise ServiceError(404, "NOT_FOUND", "Training run was not found.")
        with self._lock:
            if validated not in self._runs_cache:
                self._cache_put(validated, loaded)
            return {"api_version": "api_v1", "run": copy.deepcopy(loaded)}

    def start(self, payload: object) -> dict[str, object]:
        params = _validate_start_payload(payload)
        mode = str(params["mode"])
        seed = int(params["seed"])  # type: ignore[arg-type]
        grayscale = bool(params["grayscale"])
        requested_pretrained = bool(params["pretrained"])
        effective_pretrained = False if mode == "demo" else requested_pretrained
        torch_available = is_torch_available()

        if mode == "real" and not torch_available:
            raise ServiceError(
                409,
                "TRAINING_UNAVAILABLE",
                "PyTorch is not installed in this runtime; use Classroom Demo mode.",
            )

        inspection = inspect_dataset(
            self.data_dir,
            seed=seed,
            grayscale=grayscale,
            allow_synthetic_fallback=(mode == "demo"),
            include_examples=True,
            split_manifest_path=self._split_manifest_path(),
            persist_split_manifest=self.runs_dir is not None,
        )
        if mode == "real" and not inspection.available:
            raise ServiceError(
                409,
                "TRAINING_UNAVAILABLE",
                "No training dataset directory is available for real PyTorch training.",
            )

        config = TrainConfig(
            data_dir=str(self.data_dir) if self.data_dir is not None else "",
            output_dir="",
            backbone=str(params["backbone"]),
            epochs=int(params["epochs"]),  # type: ignore[arg-type]
            batch_size=int(params["batch_size"]),  # type: ignore[arg-type]
            learning_rate=float(params["learning_rate"]),  # type: ignore[arg-type]
            fine_tune_learning_rate=float(
                params["fine_tune_learning_rate"]  # type: ignore[arg-type]
            ),
            warmup_epochs=int(params["warmup_epochs"]),  # type: ignore[arg-type]
            num_workers=0,
            seed=seed,
            grayscale=grayscale,
            pretrained=effective_pretrained,
            early_stopping=bool(params["early_stopping"]),
            early_stopping_patience=int(params["early_stopping_patience"]),  # type: ignore[arg-type]
            augmentation=AugmentationConfig(),
        )

        with self._lock:
            if self._closed:
                raise ServiceError(503, "SERVICE_UNAVAILABLE", "Service is stopping.")
            if self._active_run_id is not None or (
                self._thread is not None and self._thread.is_alive()
            ):
                raise ServiceError(
                    409,
                    "TRAINING_ACTIVE",
                    "A training run is already in progress; wait or cancel first.",
                )

            run_id = generate_run_id()
            tracked_samples, tracked_records = select_tracked_samples(
                inspection, seed=seed, limit=10
            )
            run_doc = build_initial_run_document(
                run_id=run_id,
                mode=mode,
                config=config,
                pretrained=effective_pretrained,
                device="demo" if mode == "demo" else "cpu",
                torch_available=torch_available,
                inspection=inspection,
                tracked_samples=tracked_samples,
            )
            if not self._persist_run(run_doc) and self.runs_dir is not None:
                env_dict = run_doc["environment"]  # type: ignore[index]
                warnings_list: list[str] = env_dict["dataset_warnings"]  # type: ignore[index]
                warnings_list.append(
                    "Run directory is read-only; storing telemetry in memory for this session."
                )
            if mode == "real" and effective_pretrained:
                cache_warning = uncached_backbone_warning(
                    config.backbone, check_cached_backbones()
                )
                if cache_warning is not None:
                    env_dict = run_doc["environment"]  # type: ignore[index]
                    warnings_list = env_dict["dataset_warnings"]  # type: ignore[index]
                    if cache_warning not in warnings_list:
                        warnings_list.append(cache_warning)

            self._cancel_event = threading.Event()
            self._current_run_id = run_id
            self._active_run_id = run_id
            self._cache_put(run_id, run_doc)

            step_delay_ms = int(params["step_delay_ms"])  # type: ignore[arg-type]
            worker = threading.Thread(
                target=self._run_worker,
                args=(
                    run_id,
                    mode,
                    config,
                    inspection,
                    tracked_records,
                    step_delay_ms,
                    self._cancel_event,
                ),
                name="solaria-train",
                daemon=True,
            )
            self._thread = worker
            worker.start()
            return {
                "api_version": "api_v1",
                "status": build_status_from_run(run_doc),
                "run": copy.deepcopy(run_doc),
            }

    def cancel(self) -> dict[str, object]:
        with self._lock:
            if self._active_run_id is None or (
                self._thread is None or not self._thread.is_alive()
            ):
                raise ServiceError(
                    409,
                    "TRAINING_NOT_ACTIVE",
                    "No training run is currently running.",
                )
            self._cancel_event.set()
            run_doc = (
                self._runs_cache.get(self._current_run_id)
                if self._current_run_id is not None
                else None
            )
            return {
                "api_version": "api_v1",
                "status": build_status_from_run(run_doc),
            }

    def _update_run_state(self, run_id: str, updated_doc: dict[str, object]) -> None:
        with self._lock:
            self._cache_put(run_id, updated_doc)
        self._persist_run(updated_doc)

    def _run_worker(
        self,
        run_id: str,
        mode: str,
        config: TrainConfig,
        inspection,
        tracked_records,
        step_delay_ms: int,
        cancel_event: threading.Event,
    ) -> None:
        try:
            with self._lock:
                initial_doc = copy.deepcopy(self._runs_cache[run_id])

            if mode == "demo":
                run_demo_training(
                    initial_doc,
                    inspection,
                    step_delay_ms=step_delay_ms,
                    cancel_event=cancel_event,
                    on_update=lambda doc: self._update_run_state(run_id, doc),
                )
                return

            # Real PyTorch training path (imports torch lazily only here).
            from . import train as train_module

            run_output_dir: Path | None = None
            tmp_output_ctx = nullcontext(None)
            if self.runs_dir is not None:
                candidate = self.runs_dir / run_id
                try:
                    candidate.mkdir(parents=True, exist_ok=True)
                    run_output_dir = candidate
                except OSError:
                    run_output_dir = None
            if run_output_dir is None:
                tmp_output_ctx = tempfile.TemporaryDirectory(prefix="solaria_run_")

            split_ctx = (
                tempfile.TemporaryDirectory(prefix="solaria_split_")
                if inspection.dataset_source == "flat_folder"
                else nullcontext(None)
            )

            with tmp_output_ctx as tmp_out, split_ctx as tmp_split:
                output_path = run_output_dir or Path(str(tmp_out))
                if tmp_split is not None:
                    data_path = materialize_split_dir(inspection, Path(str(tmp_split)))
                else:
                    data_path = Path(config.data_dir)

                real_config = TrainConfig(
                    data_dir=str(data_path),
                    output_dir=str(output_path),
                    backbone=config.backbone,
                    epochs=config.epochs,
                    batch_size=config.batch_size,
                    learning_rate=config.learning_rate,
                    fine_tune_learning_rate=config.fine_tune_learning_rate,
                    warmup_epochs=config.warmup_epochs,
                    num_workers=0,
                    seed=config.seed,
                    grayscale=config.grayscale,
                    pretrained=config.pretrained,
                    early_stopping=config.early_stopping,
                    early_stopping_patience=config.early_stopping_patience,
                    augmentation=config.augmentation,
                )
                try:
                    train_module.train(
                        real_config,
                        pretrained=config.pretrained,
                        cancel_event=cancel_event,
                        on_event=lambda _event, doc: self._update_run_state(run_id, doc),
                        run_id=run_id,
                        initial_run_doc=initial_doc,
                        inspection=inspection,
                        tracked_records=tracked_records,
                    )
                except TrainingCancelled:
                    pass
        except Exception as exc:  # noqa: BLE001 -- record unexpected worker error in run telemetry
            with self._lock:
                failed_doc = copy.deepcopy(self._runs_cache.get(run_id))
            if failed_doc is not None and failed_doc.get("state") == "running":
                failed_doc["state"] = "failed"
                failed_doc["phase"] = "failed"
                failed_doc["phase_explanation"] = PHASE_EXPLANATIONS["failed"]
                failed_doc["error"] = sanitize_error_message(exc)
                failed_doc["finished_at"] = utc_now_iso()
                failed_doc["model_ready"] = False
                self._update_run_state(run_id, failed_doc)
        finally:
            with self._lock:
                if self._active_run_id == run_id:
                    self._active_run_id = None

    def export_run(
        self, run_id: str, *, active_lesson_warning: str | None = None
    ) -> dict[str, object]:
        try:
            validated = validate_run_id(run_id)
        except ValueError as exc:
            raise ServiceError(400, "INPUT_INVALID", str(exc)) from None

        worker_to_join: threading.Thread | None = None
        with self._lock:
            if self._closed:
                raise ServiceError(503, "SERVICE_UNAVAILABLE", "Service is stopping.")
            if self._active_run_id == validated and (
                self._thread is not None and self._thread.is_alive()
            ):
                cached = self._runs_cache.get(validated)
                state = cached.get("state") if isinstance(cached, dict) else "running"
                if state == "running":
                    raise ServiceError(
                        409,
                        "TRAINING_ACTIVE",
                        "Wait for this training run to finish before exporting.",
                    )
                worker_to_join = self._thread
        if worker_to_join is not None:
            worker_to_join.join(timeout=2.0)

        if self.runs_dir is None:
            raise ServiceError(
                409,
                "TRAINING_UNAVAILABLE",
                "Runs directory is not configured for model export.",
            )

        run_dir = self.runs_dir / validated
        checkpoint_path = run_dir / "best.pt"
        if not checkpoint_path.is_file():
            if run_dir.is_dir() or self._load_run_from_disk(validated) is not None:
                raise ServiceError(
                    409,
                    "TRAINING_UNAVAILABLE",
                    "This run has no saved PyTorch checkpoint (best.pt) to export.",
                )
            raise ServiceError(404, "NOT_FOUND", "Training run was not found.")

        if (
            not is_torch_available()
            or importlib.util.find_spec("onnx") is None
            or importlib.util.find_spec("onnxruntime") is None
        ):
            raise ServiceError(
                409,
                "TRAINING_UNAVAILABLE",
                "Export requires PyTorch, onnx, and onnxruntime in this environment.",
            )

        from .export import export_run_to_classroom

        try:
            exported = export_run_to_classroom(self.runs_dir, validated)
        except (AssertionError, OSError, RuntimeError, ValueError) as exc:
            raise ServiceError(
                500, "INTERNAL_ERROR", sanitize_error_message(exc)
            ) from None

        meta = exported["metadata"]
        readiness = compute_readiness_tier(
            mock=False,
            run_id=meta.get("run_id") if isinstance(meta, dict) else validated,
            train_images=meta.get("train_images") if isinstance(meta, dict) else None,
            test_accuracy=meta.get("test_accuracy") if isinstance(meta, dict) else None,
            test_count=meta.get("test_count") if isinstance(meta, dict) else None,
        )
        return {
            "api_version": "api_v1",
            "run_id": validated,
            "onnx_filename": Path(str(exported["onnx_path"])).name,
            "parity_max_abs_error": round(float(exported["parity_max_abs_error"]), 8),
            "metadata": meta,
            "restart_required": True,
            "readiness": readiness,
            "active_lesson_warning": active_lesson_warning,
        }

    def close(self, timeout: float = 5.0) -> None:
        with self._lock:
            self._closed = True
            self._cancel_event.set()
            worker = self._thread
        if worker is not None and worker.is_alive():
            worker.join(timeout=timeout)
