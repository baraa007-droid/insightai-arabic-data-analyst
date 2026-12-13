"""InsightAI — Arabic Data Analyst API (FastAPI, zero-cost, no API keys)."""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .analysis import analyze, answer_question, build_report, parse_upload, sample_dataset

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 8 * 1024 * 1024  # 8 MB

app = FastAPI(title="InsightAI — محلل البيانات العربي", version="1.0.0")

# In-memory dataset store (demo-friendly; data never leaves the server
# and is forgotten on restart — no database, no cost).
DATASETS: dict[str, tuple[list[str], list[dict]]] = {}


def _store(columns, records) -> str:
    dataset_id = uuid.uuid4().hex[:12]
    if len(DATASETS) > 40:  # keep memory bounded
        DATASETS.pop(next(iter(DATASETS)))
    DATASETS[dataset_id] = (columns, records)
    return dataset_id


def _get(dataset_id: str):
    if dataset_id not in DATASETS:
        raise HTTPException(404, "البيانات غير موجودة — ارفع الملف من جديد")
    return DATASETS[dataset_id]


class QueryIn(BaseModel):
    dataset_id: str
    question: str


@app.get("/health")
def health():
    return {"status": "ok", "service": "InsightAI Arabic Data Analyst",
            "version": "1.0.0", "api_keys_required": False, "cost": "free",
            "supported_formats": ["csv", "xlsx", "xls"]}


@app.get("/api/sample")
def sample():
    columns, records = sample_dataset()
    dataset_id = _store(columns, records)
    return {"dataset_id": dataset_id, "name": "بيانات تجريبية — مبيعات متجر إلكتروني",
            "analysis": analyze(columns, records)}


@app.post("/api/analyze")
async def analyze_upload(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "الملف أكبر من 8MB")
    if not raw:
        raise HTTPException(400, "الملف فارغ")
    try:
        columns, records = parse_upload(raw, file.filename or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    dataset_id = _store(columns, records)
    return {"dataset_id": dataset_id, "name": file.filename or "data.csv",
            "fingerprint": hashlib.sha256(raw).hexdigest()[:12],
            "analysis": analyze(columns, records)}


@app.post("/api/query")
def query(body: QueryIn):
    columns, records = _get(body.dataset_id)
    if not body.question.strip():
        raise HTTPException(400, "اكتب سؤالك أولاً")
    return answer_question(body.question, columns, records)


@app.get("/api/report/{dataset_id}")
def report(dataset_id: str, format: str = "md"):
    columns, records = _get(dataset_id)
    if format == "html":
        return HTMLResponse(build_report(columns, records, "html"))
    return PlainTextResponse(
        build_report(columns, records, "md"), media_type="text/markdown",
        headers={"Content-Disposition": "attachment; filename=insightai-report.md"})


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
