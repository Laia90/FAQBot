from pathlib import Path

from evaluation import request_looper


def test_loadtest_output_directory_uses_cli_argument(tmp_path: Path) -> None:
    assert request_looper.loadtest_output_directory(tmp_path) == tmp_path


def test_loadtest_output_directory_defaults_to_eval_root(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("EVAL_OUTPUT", raising=False)
    monkeypatch.setattr(
        request_looper.run_db,
        "default_eval_root",
        lambda: tmp_path / "eval",
    )

    assert (
        request_looper.loadtest_output_directory()
        == tmp_path / "eval" / "output" / "Loadtest"
    )
