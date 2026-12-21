"""FastAPI app: JSON API under /api and the static frontend at /."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import __version__
from .config import get_settings
from .csv_io import CSVError, parse_leads, to_csv
from .jobs import JobStore
from .llm.base import ConfigError, LLMProvider
from .llm.factory import get_provider
from .models import ICP, Lead
from .pipeline import analyze_lead, run_job
from .scraper.fetcher import make_client

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
MAX_UPLOAD_BYTES = 5_000_000


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    app.state.settings = settings
    app.state.client = make_client(settings)  # shared HTTP client (connection pooling)
    app.state.semaphore = asyncio.Semaphore(settings.concurrency)  # global cap across all jobs
    app.state.jobs = JobStore(settings.max_jobs_kept)
    app.state.provider = None  # created lazily so the UI can start without an API key
    app.state.tasks = set()  # keeps references to background jobs
    yield
    await app.state.client.aclose()


app = FastAPI(title="LeadPulse", version=__version__, lifespan=lifespan)


# ----------------------------------------------------------------------------- helpers
def _provider(request: Request) -> LLMProvider:
    state = request.app.state
    if state.provider is None:
        try:
            state.provider = get_provider(state.settings)
        except ConfigError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
    return state.provider


def _parse_icp(raw: str) -> ICP:
    try:
        return ICP.model_validate_json(raw or "{}")
    except ValidationError:
        raise HTTPException(status_code=400, detail="ICP fields are invalid (max 1000 characters each).")


class AnalyzeRequest(BaseModel):
    url: str = Field(min_length=3, max_length=2048)
    company_name: str = Field("", max_length=200)
    contact_name: str = Field("", max_length=200)
    role: str = Field("", max_length=200)
    icp: ICP = Field(default_factory=ICP)


# ----------------------------------------------------------------------------- routes
@app.get("/api/health")
async def health(request: Request):
    s = request.app.state.settings
    return {
        "status": "ok",
        "version": __version__,
        "provider": s.llm_provider,
        "model": s.model_name,
        "configured": bool(s.api_key),
    }


@app.get("/api/sample.csv")
async def sample_csv():
    return FileResponse(BASE_DIR / "leads_sample.csv", media_type="text/csv", filename="leads_sample.csv")


@app.post("/api/jobs", status_code=202)
async def create_job(request: Request, file: UploadFile = File(...), icp: str = Form("{}")):
    """Upload a CSV and start analyzing it in the background."""
    provider = _provider(request)
    icp_model = _parse_icp(icp)

    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="CSV is larger than 5 MB.")
    try:
        leads, warnings = parse_leads(data, request.app.state.settings.max_leads)
    except CSVError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    state = request.app.state
    job = state.jobs.create(total=len(leads), warnings=warnings)
    task = asyncio.create_task(
        run_job(job, leads, icp_model, provider, state.client, state.settings, state.semaphore)
    )
    state.tasks.add(task)
    task.add_done_callback(state.tasks.discard)
    return {"job_id": job.id, "total": job.total, "warnings": warnings}


@app.post("/api/analyze")
async def analyze_single(request: Request, body: AnalyzeRequest):
    """Analyze one website right away. Stored as a finished job so it can be exported too."""
    provider = _provider(request)
    state = request.app.state
    lead = Lead(
        company_name=body.company_name.strip(),
        website_url=body.url.strip(),
        contact_name=body.contact_name.strip(),
        role=body.role.strip(),
    )
    async with state.semaphore:
        result = await analyze_lead(lead, body.icp, provider, state.client, state.settings)
    job = state.jobs.create(total=1)
    job.add_result(0, result)
    job.status = "done"
    return job.view()


@app.get("/api/jobs/{job_id}")
async def get_job(request: Request, job_id: str):
    job = request.app.state.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found. It may have expired after a restart.")
    return job.view()


@app.get("/api/jobs/{job_id}/export.csv")
async def export_job(request: Request, job_id: str, min_score: int = Query(1, ge=1, le=10)):
    job = request.app.state.jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return Response(
        content=to_csv(job.ordered_results(), min_score),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="leadpulse_enriched.csv"'},
    )


# Mounted last so /api/* wins. html=True serves index.html at "/".
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
