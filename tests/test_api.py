import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_and_home():
    assert client.get("/health").json()["api_keys_required"] is False
    home = client.get("/")
    assert home.status_code == 200 and "InsightAI" in home.text


def test_sample_query_report_flow():
    data = client.get("/api/sample").json()
    assert data["analysis"]["rows"] == 240
    ds = data["dataset_id"]
    q = client.post("/api/query", json={"dataset_id": ds,
                                        "question": "شو أعلى منتج بالمبيعات؟"})
    assert q.status_code == 200 and q.json()["answer"]
    report = client.get(f"/api/report/{ds}")
    assert report.status_code == 200 and "InsightAI" in report.text


def test_upload_csv():
    csv = "city,sales\nGaza,10\nGaza,20\nNablus,5\n".encode()
    res = client.post("/api/analyze",
                      files={"file": ("data.csv", csv, "text/csv")})
    assert res.status_code == 200
    assert res.json()["analysis"]["rows"] == 3


def test_errors():
    assert client.post("/api/query", json={"dataset_id": "nope",
                                           "question": "hi"}).status_code == 404
    bad = client.post("/api/analyze",
                      files={"file": ("x.csv", b"a\n", "text/csv")})
    assert bad.status_code == 400


def test_upload_xlsx_and_xls():
    import io
    from datetime import date
    from openpyxl import Workbook
    wb = Workbook(); ws = wb.active
    ws.append(["city", "sales", "day"])
    ws.append(["Gaza", 10, date(2026, 1, 1)])
    ws.append(["Gaza", 20, date(2026, 1, 2)])
    ws.append(["Nablus", 5, date(2026, 1, 3)])
    buf = io.BytesIO(); wb.save(buf)
    res = client.post("/api/analyze", files={"file": (
        "data.xlsx", buf.getvalue(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert res.status_code == 200, res.text
    assert res.json()["analysis"]["rows"] == 3
    assert res.json()["analysis"]["columns"] == ["city", "sales", "day"]
    assert res.json()["analysis"]["preview"][0]["day"] == "2026-01-01"

    import xlwt
    book = xlwt.Workbook(); sheet = book.add_sheet("data")
    for r, row in enumerate([["city", "sales"], ["Gaza", 10], ["Nablus", 5]]):
        for c, value in enumerate(row):
            sheet.write(r, c, value)
    buf = io.BytesIO(); book.save(buf)
    res = client.post("/api/analyze", files={"file": (
        "data.xls", buf.getvalue(), "application/vnd.ms-excel")})
    assert res.status_code == 200, res.text
    assert res.json()["analysis"]["rows"] == 2
