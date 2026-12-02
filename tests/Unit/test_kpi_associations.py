"""KPI-Assoziationen: Latenz-Signatur (Loadtest) und KB-Fingerprint
(Health-Check).

Der KPI-Report darf Loadtest- bzw. Health-Check-Daten nur dann einem
Quality-Run unterschieben, wenn sie nachweislich zur selben Konfiguration
bzw. Collection gehören — Magnituden-Änderungen an Gewichten ändern die
Latenz nicht (außer sie schalten ein Feature ab), und Health-Checks gegen
nicht ingestete Kandidaten-KBs (Health-Gate) dürfen nicht per mtime
gewinnen.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evaluation import calculate_kpis, run_db


# ---------------------------------------------------------------
# Hilfs-Fixtures

def _settings(**overrides):
    base = {
        "RAG_TOP_K": 5,
        "NUMBER_OF_TURNS": 0,
        # Feldname wie im echten Settings-Objekt (kleingeschrieben) —
        # siehe test_latency_features_works_against_real_settings.
        "ollama_model": "test-model",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _snapshot(**overrides):
    base = {
        "intent_weight": 0.5,
        "kw_weight": 0.3,
        "dm_weights": [0.1, 0.0],
        "decision_model_prompts": ["p1", "p2"],
        "decision_model": "dm-model",
        "centroid_facet_names": ["f1", "f2"],
        "centroid_facet_weights": [0.2, 0.0],
        "centroid_dm_fallback": False,
        "aspect_instructions": [("a1", "i1"), ("a2", "i2")],
        "instruction_weights": [0.1, 0.0],
        "embedding_model": "emb",
        "chroma_collection": "col",
    }
    base.update(overrides)
    return base


# ---------------------------------------------------------------
# Latenz-Signatur: Flags, Magnituden-Invarianz, aktive Prompt-Liste

def test_signature_ignores_weight_magnitudes():
    a = run_db.latency_signature(_snapshot(), _settings())
    b = run_db.latency_signature(
        _snapshot(intent_weight=0.9, kw_weight=0.7,
                  centroid_facet_weights=[0.9, 0.0],
                  instruction_weights=[0.9, 0.0]),
        _settings(),
    )
    assert a == b


def test_signature_flips_when_weight_turns_zero():
    a = run_db.latency_signature(_snapshot(), _settings())
    b = run_db.latency_signature(
        _snapshot(intent_weight=0.0), _settings()
    )
    assert a != b


def test_signature_flips_on_setting_change():
    a = run_db.latency_signature(_snapshot(), _settings())
    b = run_db.latency_signature(_snapshot(), _settings(RAG_TOP_K=7))
    assert a != b


def test_dm_active_prompts_follow_nonzero_weights():
    features = run_db.latency_features(_snapshot(), _settings())
    assert features["dm_active_prompts"] == ["p1"]

    features = run_db.latency_features(
        _snapshot(dm_weights=[0.0, 0.5], decision_model="other"),
        _settings(),
    )
    assert features["dm_active_prompts"] == ["p2"]
    assert features["decision_model"] == "other"

    features = run_db.latency_features(
        _snapshot(dm_weights=[0.0, 0.0]), _settings()
    )
    assert features["dm_active_prompts"] == []
    assert features["dm_active"] is False
    assert features["decision_model"] is None


def test_latency_features_works_against_real_settings():
    """Regression: latency_features liest Felder vom ECHTEN Settings-Objekt.

    Die anderen Tests nutzen SimpleNamespace-Stubs — damit rutschte
    ``settings.OLLAMA_MODEL`` (Feld heißt ``ollama_model``) durch. Der
    Test läuft ohne Snapshot-Stub gegen die echte Settings-Klasse und
    schlägt bei jedem falsch geschriebenen Feldnamen fehl.
    """
    from app.config.settings import get_settings

    features = run_db.latency_features(snapshot={}, settings=get_settings())
    assert features["ollama_model"] == get_settings().ollama_model
    assert features["rag_top_k"] == get_settings().RAG_TOP_K


# ---------------------------------------------------------------
# notes-Parsing: Loadtest-Metadaten

def test_run_notes_payload_accepts_json_rejects_prose():
    assert run_db.run_notes_payload('{"endpoint": "quick"}') == {
        "endpoint": "quick"
    }
    assert run_db.run_notes_payload("quick") == {}
    assert run_db.run_notes_payload("[1,2,3]") == {}
    assert run_db.run_notes_payload(None) == {}


def test_loadtest_run_meta_reads_signature():
    run_id = run_db.start_run("loadtest", notes=json.dumps({
        "endpoint": "quick",
        "latency_signature": "sig-1",
    }))
    meta = run_db.loadtest_run_meta()
    assert meta[run_id]["endpoint"] == "quick"
    assert meta[run_id]["latency_signature"] == "sig-1"


def test_loadtest_run_meta_legacy_prose_notes_yield_empty_meta():
    run_id = run_db.start_run("loadtest", notes="quick")
    meta = run_db.loadtest_run_meta()
    assert meta[run_id]["endpoint"] == ""
    assert meta[run_id]["latency_signature"] == ""


# ---------------------------------------------------------------
# Health-Check-Metadaten

def test_health_check_meta_reads_collection_and_fingerprint():
    run_id = run_db.start_run(
        "health_check",
        collection_name="col-a",
        collection_fingerprint="fp-1",
        notes="/tmp/health_check_x.json",
    )
    run_db.record_health_check(
        run_id,
        report={"status": "PASS"},
        fingerprint="fp-1",
        n_docs=49,
        collection_name="col-a",
    )
    meta = run_db.health_check_meta()
    assert meta[run_id]["collection_name"] == "col-a"
    assert meta[run_id]["collection_fingerprint"] == "fp-1"
    assert meta[run_id]["n_docs"] == 49
    assert meta[run_id]["status"] == "PASS"
    assert meta[run_id]["report_path"] == "/tmp/health_check_x.json"


# ---------------------------------------------------------------
# Report-Assoziation: matched / unverified / missing

RESULTS_COLUMNS = [
    "category", "score", "margin", "chroma_top_score", "chroma_margin",
    "reranker_top_score", "reranker_margin", "gate_reranker_confidence",
    "chroma_top_3", "chroma_top_5", "chroma_top_10", "retrieval_verdict",
    "reranker_verdict", "gate_reranker_verdict", "gate_chroma_verdict",
    "overall_verdict", "gate_reranker_reason",
]


def _results_row(**overrides):
    row = {c: "" for c in RESULTS_COLUMNS}
    row.update({
        "category": "positiv",
        "score": "1.0",
        "margin": "0.2",
        "retrieval_verdict": "ok",
        "reranker_verdict": "ok",
        "gate_reranker_verdict": "ok",
        "gate_chroma_verdict": "ok",
        "overall_verdict": "ok",
        "gate_reranker_reason": "ok",
        "chroma_top_3": "true",
        "chroma_top_5": "true",
        "chroma_top_10": "true",
        "chroma_top_score": "1.0",
        "chroma_margin": "0.2",
        "reranker_top_score": "1.0",
        "reranker_margin": "0.2",
        "gate_reranker_confidence": "0.9",
    })
    row.update(overrides)
    return row


def _write_results(dir_path: Path, name: str = "results_x.csv") -> Path:
    import csv

    path = dir_path / name
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RESULTS_COLUMNS)
        writer.writeheader()
        writer.writerow(_results_row())
        writer.writerow(_results_row(category="negativ",
                                     overall_verdict="ok"))
    return path


@pytest.fixture()
def no_live_kb(monkeypatch: pytest.MonkeyPatch):
    """KB-Fingerprint-Live-Bestimmung durch Stub ersetzen (kein Chroma)."""
    holder: dict = {"collection": "col-a", "fingerprint": "fp-live"}
    monkeypatch.setattr(
        calculate_kpis, "live_kb_fingerprint",
        lambda: (holder["collection"], holder["fingerprint"]),
    )
    return holder


def test_report_kb_missing_without_any_health_check(
    tmp_path, monkeypatch, no_live_kb
):
    _write_results(tmp_path)
    monkeypatch.setattr(run_db, "latency_signature", lambda: "sig-x")
    report = calculate_kpis.generate_kpi_report(tmp_path)
    assert report["kb_association"]["status"] == "missing"
    assert report["knowledge_base"] == {}
    assert any("Keine assoziierbaren KB-Daten" in w
               for w in report["warnings"])


def test_report_kb_matched_by_fingerprint_not_mtime(
    tmp_path, monkeypatch, no_live_kb
):
    _write_results(tmp_path)
    # Neueste Datei (höhere mtime) gehört zur Kandidaten-KB (fremd) —
    # der ältere Check mit passendem Fingerprint muss gewinnen.
    foreign = tmp_path / "health_check_new.json"
    foreign.write_text(json.dumps({"status": "PASS"}), encoding="utf-8")
    matched = tmp_path / "health_check_old.json"
    matched.write_text(json.dumps({"status": "FAIL"}), encoding="utf-8")
    import os

    os.utime(foreign, (2000000000, 2000000000))
    os.utime(matched, (1000000000, 1000000000))

    hc_run = run_db.start_run(
        "health_check", collection_name="col-a",
        collection_fingerprint="fp-live", notes=str(matched),
    )
    run_db.record_health_check(
        hc_run, report={"status": "FAIL",
                        "source_matches_last_import": False},
        fingerprint="fp-live", n_docs=49, collection_name="col-a",
    )
    monkeypatch.setattr(run_db, "latency_signature", lambda: "sig-x")

    report = calculate_kpis.generate_kpi_report(tmp_path)
    assoc = report["kb_association"]
    assert assoc["status"] == "matched"
    assert assoc["healthcheck_run_id"] == hc_run
    assert assoc["actual_fingerprint"] == "fp-live"
    assert report["files_analyzed"]["health_check"] == matched.name
    assert report["knowledge_base"]["status"] == "FAIL"
    # FAIL-Status und Quelle-Mismatch müssen beide warnen:
    assert any("FAIL" in w for w in report["warnings"])
    assert any("source_matches_last_import=false" in w
               for w in report["warnings"])


def test_report_kb_unverified_for_legacy_check(tmp_path, monkeypatch,
                                               no_live_kb):
    _write_results(tmp_path)
    legacy = tmp_path / "health_check_legacy.json"
    legacy.write_text(json.dumps({"status": "PASS"}), encoding="utf-8")
    monkeypatch.setattr(run_db, "latency_signature", lambda: "sig-x")

    report = calculate_kpis.generate_kpi_report(tmp_path)
    assert report["kb_association"]["status"] == "unverified"
    assert report["knowledge_base"]["status"] == "PASS"
    assert any("unverifiziert" in w for w in report["warnings"])


def test_report_kb_foreign_fingerprint_is_not_used(
    tmp_path, monkeypatch, no_live_kb
):
    """Health-Gate-Fall: Check gegen Kandidaten-KB (anderer Fingerprint)
    gewinnt trotz mtime NICHT — KB-KPIs entfallen."""
    _write_results(tmp_path)
    candidate = tmp_path / "health_check_candidate.json"
    candidate.write_text(json.dumps({"status": "PASS"}), encoding="utf-8")
    import os

    os.utime(candidate, (2000000000, 2000000000))
    hc_run = run_db.start_run(
        "health_check", collection_name="col-a",
        collection_fingerprint="fp-candidate", notes=str(candidate),
    )
    run_db.record_health_check(
        hc_run, report={"status": "PASS"},
        fingerprint="fp-candidate", n_docs=64, collection_name="col-a",
    )
    monkeypatch.setattr(run_db, "latency_signature", lambda: "sig-x")

    report = calculate_kpis.generate_kpi_report(tmp_path)
    assert report["kb_association"]["status"] == "missing"
    assert report["knowledge_base"] == {}
    assert report["files_analyzed"]["health_check"] is None


def test_report_latency_missing_leaves_latency_kpis_empty(
    tmp_path, monkeypatch, no_live_kb
):
    """Ohne passenden Quick-Loadtest: Latenz-KPIs leer, Composite auf
    70 Punkte reskaliert, Assoziation status=missing."""
    _write_results(tmp_path)
    monkeypatch.setattr(run_db, "latency_signature", lambda: "sig-x")
    monkeypatch.setattr(run_db, "loadtest_run_meta", lambda: {})

    report = calculate_kpis.generate_kpi_report(tmp_path)
    assert report["latency_association"]["status"] == "missing"
    assert report["latency"] == {}
    assert report["files_analyzed"]["load_test"] is None
    assert report["composite_health_score"] <= 100.0


def test_report_latency_matched_by_signature(tmp_path, monkeypatch,
                                             no_live_kb):
    """Passender Quick-Loadtest wird per Signatur gewählt, nicht per
    mtime — der neuere fremd-signierte Loadtest darf nicht gewinnen."""
    _write_results(tmp_path)
    import csv
    import os

    old_path = tmp_path / "load-test-quick-runold.csv"
    with old_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["Duration (ms)", "Elapsed Time (s)", "status_code"]
        )
        writer.writeheader()
        writer.writerow({"Duration (ms)": "100", "Elapsed Time (s)": "1",
                         "status_code": "200"})
    newer_path = tmp_path / "load-test-quick-runnew.csv"
    with newer_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["Duration (ms)", "Elapsed Time (s)", "status_code"]
        )
        writer.writeheader()
        writer.writerow({"Duration (ms)": "999", "Elapsed Time (s)": "1",
                         "status_code": "200"})
    os.utime(old_path, (1000000000, 1000000000))
    os.utime(newer_path, (2000000000, 2000000000))

    def _meta():
        return {
            "runold": {"endpoint": "quick", "latency_signature": "sig-x",
                       "status": "done"},
            "runnew": {"endpoint": "quick", "latency_signature": "other",
                       "status": "done"},
        }

    monkeypatch.setattr(run_db, "latency_signature", lambda: "sig-x")
    monkeypatch.setattr(run_db, "loadtest_run_meta", _meta)

    report = calculate_kpis.generate_kpi_report(tmp_path)
    assoc = report["latency_association"]
    assert assoc["status"] == "matched"
    assert assoc["loadtest_run_id"] == "runold"
    assert report["files_analyzed"]["load_test"] == old_path.name
    assert report["latency"]["avg_response_time_ms"] == 100


def test_legacy_loadtest_fallback_picks_newest_and_keeps_resources(
    tmp_path, monkeypatch, no_live_kb,
):
    """Regression (02.12.): Der Legacy-Fallback wählte den ÄLTESTEN
    signaturlosen Loadtest (mtime-aufsteigende Schleife) — die zugehörigen
    Resources-Dateien des neueren Loadtests fielen dann unter den
    Same-Run-Guard weg. Der Fallback muss den NEUESTEN Legacy-Loadtest
    nehmen; dessen Resources müssen im Report landen.
    """
    import csv
    import os

    _write_results(tmp_path)

    def _write_load(name: str, duration: str) -> Path:
        path = tmp_path / name
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(
                f, fieldnames=["Duration (ms)", "Elapsed Time (s)",
                               "status_code"]
            )
            writer.writeheader()
            writer.writerow({"Duration (ms)": duration,
                             "Elapsed Time (s)": "1", "status_code": "200"})
        return path

    old_path = _write_load("load-test-quick-runold.csv", "100")
    new_path = _write_load("load-test-quick-runnew.csv", "500")
    os.utime(old_path, (1000000000, 1000000000))
    os.utime(new_path, (2000000000, 2000000000))

    resources = tmp_path / "load-test-quick-runnew-resources.csv"
    with resources.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "Resource", "CPU (%)", "Memory (MB)", "Memory (%)",
        ])
        writer.writeheader()
        writer.writerow({"Resource": "chatbot.exe", "CPU (%)": "42.0",
                         "Memory (MB)": "500", "Memory (%)": "30"})
    os.utime(resources, (2000000000, 2000000000))

    # Beide Loadtests Legacy (ohne Signatur) in der Run-DB.
    monkeypatch.setattr(run_db, "latency_signature", lambda: "sig-x")
    monkeypatch.setattr(run_db, "loadtest_run_meta", lambda: {})

    report = calculate_kpis.generate_kpi_report(tmp_path)
    assoc = report["latency_association"]
    assert assoc["status"] == "unverified"
    assert assoc["loadtest_run_id"] == "runnew"
    assert report["files_analyzed"]["load_test"] == new_path.name
    assert report["latency"]["avg_response_time_ms"] == 500
    # Resources desselben Runs dürfen nicht mehr weggefiltert werden:
    assert report["files_analyzed"]["resources"] == resources.name
    assert report["resources"]["chatbot_exe_avg_cpu"] == pytest.approx(42.0)
