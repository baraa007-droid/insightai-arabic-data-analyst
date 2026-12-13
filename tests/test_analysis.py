import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.analysis import (analyze, answer_question, build_report, parse_csv,
                          pearson, sample_dataset)

CSV = """التاريخ,المدينة,المبيعات,الربح
2025-01-01,غزة,100,20
2025-02-01,غزة,200,45
2025-03-01,نابلس,300,70
2025-04-01,نابلس,400,95
2025-05-01,الخليل,500,120
2025-06-01,الخليل,600,150
2025-07-01,غزة,700,180
2025-08-01,نابلس,99999,9000
""".encode()


def test_parse_and_types():
    cols, rows = parse_csv(CSV)
    assert cols == ["التاريخ", "المدينة", "المبيعات", "الربح"]
    result = analyze(cols, rows)
    assert result["types"]["المبيعات"] == "numeric"
    assert result["types"]["التاريخ"] == "date"
    assert result["rows"] == 8


def test_semicolon_and_arabic_digits():
    cols, rows = parse_csv("a;b\n١٢;٣\n٤;٥\n".encode())
    assert analyze(cols, rows)["types"]["a"] == "numeric"


def test_correlation_and_anomaly():
    cols, rows = parse_csv(CSV)
    result = analyze(cols, rows)
    assert result["correlations"]["strongest"][0]["r"] > 0.9
    assert any(a["value"] == 99999 for a in result["anomalies"])
    assert pearson([1, 2, 3], [2, 4, 6]) == 1.0


def test_forecast():
    cols, rows = parse_csv(CSV)
    fc = analyze(cols, rows)["forecast"]
    assert fc and len(fc["forecast"]) == 6 and fc["r2"] is not None


def test_arabic_questions():
    cols, rows = sample_dataset()
    top = answer_question("شو أعلى مدينة بالمبيعات؟", cols, rows)
    assert "الأعلى" in top["answer"] and top["data"]
    avg = answer_question("ما متوسط الربح؟", cols, rows)
    assert "متوسط" in avg["answer"]
    fc = answer_question("توقع الشهر القادم", cols, rows)
    assert "المتوقع" in fc["answer"]
    en = answer_question("how many rows?", cols, rows)
    assert "240" in en["answer"]


def test_sample_and_report():
    cols, rows = sample_dataset()
    result = analyze(cols, rows)
    assert result["rows"] == 240
    assert result["insights"]
    assert result["charts"]["bar"]["data"]
    md = build_report(cols, rows, "md")
    assert "تقرير InsightAI" in md
    assert "<html" in build_report(cols, rows, "html")


def test_bad_csv():
    try:
        parse_csv(b"only-header\n")
        raise AssertionError("should raise")
    except ValueError:
        pass
