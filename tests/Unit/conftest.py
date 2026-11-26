"""Geteilte Fixtures der Unit-Tests.

Autouse: jede Test-Session bekommt eine eigene, leere Run-DB
(``evaluation.run_db``), damit Tests niemals die reale
``eval/output/runs.db`` lesen, beschreiben oder archivieren.
"""

from __future__ import annotations

import pytest

import evaluation.run_db as run_db


@pytest.fixture(autouse=True)
def isolated_runs_db(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """Lenkt die Run-DB aller Tests auf ``tmp_path`` um."""
    db_path = tmp_path / "test_runs.db"
    monkeypatch.setattr(run_db, "RUNS_DB", db_path)

    # eval_lib kappt den Verweis beim Import — auch dort umlenken.
    import evaluation.eval_lib as eval_lib
    if hasattr(eval_lib, "run_db"):
        monkeypatch.setattr(eval_lib.run_db, "RUNS_DB", db_path)

    yield db_path
