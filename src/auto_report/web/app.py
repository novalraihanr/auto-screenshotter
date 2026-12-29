"""FastAPI Local Web UI and API for Auto Report Screenshotter."""

from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from auto_report.browser import LoginSessionManager, has_session
from auto_report.dates import parse_month_year_range
from auto_report.models import Platform, ScrapeTarget
from auto_report.runner import run_scrape_job

OUTPUT_DIR = Path("output")
STATIC_DIR = Path(__file__).parent / "static"

login_manager = LoginSessionManager()


@dataclass
class JobState:
    job_id: str
    status: str = "running"  # running | done | error
    logs: list[str] = field(default_factory=list)
    report_path: Path | None = None
    post_count: int = 0
    error: str | None = None
    notify: asyncio.Event = field(default_factory=asyncio.Event)


JOBS: dict[str, JobState] = {}


class CreateJobRequest(BaseModel):
    start_month_year: str = Field(examples=["01-2026"])
    end_month_year: str | None = Field(default=None, examples=["03-2026"])
    targets: list[ScrapeTarget] = Field(min_length=1)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await login_manager.close_all()


app = FastAPI(title="Auto Report Screenshotter", lifespan=lifespan)


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/api/sessions")
async def get_sessions() -> dict[str, dict[str, bool]]:
    return {
        p.value: {
            "logged_in": has_session(p),
            "login_open": login_manager.is_login_open(p),
        }
        for p in Platform
    }


@app.post("/api/sessions/{platform}/login")
async def start_platform_login(platform: Platform) -> dict[str, str]:
    await login_manager.start_login(platform)
    return {"status": "opened", "platform": platform.value}


@app.post("/api/sessions/{platform}/save")
async def save_platform_login(platform: Platform) -> dict[str, str]:
    try:
        dest = await login_manager.save_and_close(platform)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "saved", "path": str(dest)}


@app.post("/api/jobs")
async def create_job(req: CreateJobRequest) -> dict[str, str]:
    try:
        start, end = parse_month_year_range(req.start_month_year, req.end_month_year)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    job_id = uuid.uuid4().hex[:10]
    job = JobState(job_id=job_id)
    JOBS[job_id] = job
    job_dir = OUTPUT_DIR / job_id

    async def _progress(msg: str) -> None:
        job.logs.append(msg)
        job.notify.set()

    async def _run() -> None:
        try:
            report_path, posts = await run_scrape_job(
                targets=req.targets,
                start=start,
                end=end,
                job_dir=job_dir,
                progress_cb=_progress,
            )
            job.report_path = report_path
            job.post_count = len(posts)
            job.status = "done"
        except Exception as exc:  # noqa: BLE001
            job.error = str(exc)
            job.logs.append(f"Fatal error: {exc}")
            job.status = "error"
        finally:
            job.notify.set()

    asyncio.create_task(_run())
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}/events")
async def stream_job_events(job_id: str) -> StreamingResponse:
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    async def _event_stream():
        sent = 0
        while True:
            while sent < len(job.logs):
                payload = json.dumps({"type": "log", "message": job.logs[sent]})
                yield f"data: {payload}\n\n"
                sent += 1

            if job.status in ("done", "error"):
                payload = json.dumps(
                    {
                        "type": job.status,
                        "post_count": job.post_count,
                        "error": job.error,
                    }
                )
                yield f"data: {payload}\n\n"
                break

            job.notify.clear()
            await job.notify.wait()

    return StreamingResponse(_event_stream(), media_type="text/event-stream")


@app.get("/api/jobs/{job_id}/download")
async def download_report(job_id: str) -> FileResponse:
    job = JOBS.get(job_id)
    if job is None or job.report_path is None or not job.report_path.is_file():
        raise HTTPException(status_code=404, detail="Report not ready or not found")
    return FileResponse(
        path=job.report_path,
        filename=f"social_report_{job_id}.docx",
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
