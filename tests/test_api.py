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
