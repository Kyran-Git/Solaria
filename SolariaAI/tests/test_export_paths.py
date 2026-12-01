import os
from pathlib import Path

import pytest

from solaria_classifier import cli
from solaria_classifier.export import check_onnx_parity, export_onnx, resolve_checkpoint_path


def test_resolve_checkpoint_accepts_file_and_run_dir(tmp_path: Path) -> None:
    run_dir = tmp_path / "20261202T010000Z_aaa111"
    run_dir.mkdir()
    ckpt = run_dir / "best.pt"
    ckpt.write_bytes(b"stub")

    assert resolve_checkpoint_path(ckpt) == ckpt
    assert resolve_checkpoint_path(run_dir) == ckpt


def test_resolve_checkpoint_picks_newest_from_runs_dir(tmp_path: Path) -> None:
    older = tmp_path / "20261202T010000Z_aaa111"
    newer = tmp_path / "20261202T020000Z_bbb222"
    demo_only = tmp_path / "20261202T030000Z_ccc333"
    classroom = tmp_path / "classroom"
    for folder in (older, newer, demo_only, classroom):
        folder.mkdir()

    old_ckpt = older / "best.pt"
    new_ckpt = newer / "best.pt"
    old_ckpt.write_bytes(b"old")
    new_ckpt.write_bytes(b"new")
    (demo_only / "training_run.json").write_text("{}", encoding="utf-8")
    (classroom / "model.onnx").write_bytes(b"onnx")

    os.utime(old_ckpt, (1_700_000_000, 1_700_000_000))
    os.utime(new_ckpt, (1_700_000_100, 1_700_000_100))

    assert resolve_checkpoint_path(tmp_path) == new_ckpt


def test_resolve_checkpoint_rejects_placeholder_brackets() -> None:
    with pytest.raises(ValueError, match="unreplaced placeholder"):
        resolve_checkpoint_path(r".\SolariaAI\runs\<run-folder>\best.pt")


def test_resolve_checkpoint_reports_missing_best_pt(tmp_path: Path) -> None:
    (tmp_path / "20261202T030000Z_demo00").mkdir()
    with pytest.raises(FileNotFoundError, match="No best.pt checkpoint found"):
        resolve_checkpoint_path(tmp_path)


def test_resolve_checkpoint_reports_missing_path(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="Checkpoint not found"):
        resolve_checkpoint_path(tmp_path / "does_not_exist.pt")


def test_export_and_parity_reject_invalid_onnx_paths(tmp_path: Path) -> None:
    ckpt = tmp_path / "best.pt"
    ckpt.write_bytes(b"stub")
    out_dir = tmp_path / "classroom"
    out_dir.mkdir()

    with pytest.raises(ValueError, match="is a directory"):
        export_onnx(ckpt, out_dir)
    with pytest.raises(FileNotFoundError, match="ONNX model not found"):
        check_onnx_parity(ckpt, out_dir / "missing.onnx")


@pytest.mark.parametrize("subcommand", ["export", "parity"])
def test_cli_placeholder_exits_cleanly(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    subcommand: str,
) -> None:
    monkeypatch.setattr(
        "sys.argv",
        [
            "solaria-classifier",
            subcommand,
            r".\SolariaAI\runs\<run-folder>\best.pt",
            r".\SolariaAI\runs\classroom\model.onnx",
        ],
    )
    with pytest.raises(SystemExit) as exc_info:
        cli.main()
    assert exc_info.value.code == 2
    assert "unreplaced placeholder" in capsys.readouterr().err
