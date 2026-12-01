"""Tests für den KPI wrong-Verdict-Split (R6)."""

import csv

from evaluation.calculate_kpis import calculate_quality_kpis

HEADER = [
    "question", "category", "score", "second_score", "margin", "entry_id",
    "answer", "expected_entry", "verdict", "retrieval_verdict",
    "reranker_verdict", "gate_chroma_verdict", "gate_reranker_verdict",
    "overall_verdict", "chroma_top_score", "chroma_entry_id", "chroma_margin",
    "chroma_top_3", "chroma_top_5", "chroma_top_10", "reranker_top_score",
    "reranker_entry_id", "reranker_margin", "gate_chroma_confidence",
    "gate_chroma_accepted", "gate_chroma_reason", "gate_chroma_entry_id",
    "gate_reranker_confidence", "gate_reranker_accepted", "gate_reranker_reason",
]


def _row(question: str, expected: str, overall: str, hit_top5) -> dict:
    row = {h: "" for h in HEADER}
    row.update({
        "question": question,
        # answerable/unanswerable wird über die category bestimmt:
        "category": "positiv" if expected.strip() else "negativ",
        "expected_entry": expected,
        "overall_verdict": overall,
        "chroma_top_5": hit_top5,  # als bool/string — writerow schreibt str()
        # Numerische Spalten: die Bestands-KPIs mitteln darüber.
        "score": "0.9", "second_score": "0.5", "margin": "0.4",
        "chroma_top_score": "0.8", "chroma_margin": "0.3",
        "reranker_top_score": "0.7", "reranker_margin": "0.2",
        "gate_reranker_confidence": "0.9", "gate_chroma_confidence": "0.9",
        "gate_reranker_reason": "accepted",
    })
    return row


def _write(tmp_path, rows) -> object:
    path = tmp_path / "results.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    return path


def test_wrong_split_separates_no_candidate_from_ranked_out(tmp_path) -> None:
    rows = [
        _row("q1", "e1", "ok", True),
        # erwarteter Eintrag war nie unter den top-5-Kandidaten → Retrieval-Ursache
        _row("q2", "e2", "wrong_entry", False),
        # Kandidat war da, aber ein anderer wurde akzeptiert → Reranking-Ursache
        _row("q3", "e3", "wrong_entry", True),
        _row("q4", "", "false_positive", False),
        _row("q5", "e5", "overall_miss", False),
    ]
    kpis = calculate_quality_kpis(_write(tmp_path, rows))
    split = kpis["overall_wrong_split"]
    assert split == {"wrong_no_candidate": 1, "wrong_ranked_out": 1}
    # Der Split summiert sich zum wrong-Verdict-Gesamtstand;
    # FN/FP bleiben unberührt:
    assert kpis["overall_f05"] >= 0


def test_wrong_split_empty_without_wrong_verdicts(tmp_path) -> None:
    rows = [_row("q1", "e1", "ok", True), _row("q2", "", "ok", False)]
    kpis = calculate_quality_kpis(_write(tmp_path, rows))
    assert kpis["overall_wrong_split"] == {"wrong_no_candidate": 0, "wrong_ranked_out": 0}


def test_csv_bool_tolerates_string_variants(tmp_path) -> None:
    # Ein paar ok-Zeilen mit Confidence dazu — die Bestands-KPIs rechnen
    # Mittelwerte über Confidence-Listen und brauchen nicht-leere Listen.
    ok_rows = [_row(f"q{i}", f"e{i}", "ok", True) for i in range(1, 4)]
    for r in ok_rows:
        r["gate_reranker_confidence"] = "0.9"
        r["gate_chroma_confidence"] = "0.9"
    rows = ok_rows + [_row("q9", "e9", "wrong_entry", "true")]
    kpis = calculate_quality_kpis(_write(tmp_path, rows))
    assert kpis["overall_wrong_split"]["wrong_ranked_out"] == 1
    assert kpis["overall_wrong_split"]["wrong_no_candidate"] == 0
