import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .adapters import DATA, ReplayProvider, default_notifier
from .store import Store
from .worker import run_job

store: Store
tasks: dict[int, asyncio.Task] = {}


def start(job_id):
    provider = ReplayProvider(store.job(job_id)["match_id"])
    tasks[job_id] = asyncio.create_task(run_job(store, provider, default_notifier(), job_id))


@asynccontextmanager
async def lifespan(app):
    global store
    store = Store(os.getenv("DB_PATH", "alerts.db"))
    for job_id in store.job_ids("running"):
        start(job_id)  # resume after a restart
    yield
    for task in tasks.values():
        task.cancel()
    await asyncio.gather(*tasks.values(), return_exceptions=True)


app = FastAPI(title="Cricket change alerts", lifespan=lifespan)


class RulesIn(BaseModel):
    alert_on: Literal["either", "both"] = "either"
    bowler_rule: Literal["every_over", "first_spell"] = "every_over"
    confirm_polls: int = Field(2, ge=1, le=5)


class JobIn(BaseModel):
    match_id: str = Field("sample_match", pattern=r"^[a-z0-9_]+$")
    interval: float = Field(1, ge=0.05, le=60)
    rules: RulesIn = RulesIn()


@app.post("/jobs", status_code=201)
async def create_job(body: JobIn):
    if not (DATA / f"{body.match_id}.json").exists():
        raise HTTPException(404, "Unknown match")
    job_id = store.create_job(body.match_id, body.model_dump(include={"interval", "rules"}))
    start(job_id)
    return {"id": job_id}


@app.get("/jobs")
async def list_jobs():
    return [{k: j[k] for k in ("id", "match_id", "status", "polls", "error")}
            for j in map(store.job, store.job_ids())]


@app.get("/jobs/{job_id}")
async def get_job(job_id: int):
    job = store.job(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return {**job, "events": store.events(job_id)}


@app.delete("/jobs/{job_id}")
async def stop_job(job_id: int):
    if not store.job(job_id):
        raise HTTPException(404, "Unknown job")
    if task := tasks.pop(job_id, None):
        task.cancel()
    if store.job(job_id)["status"] == "running":
        store.set_status(job_id, "stopped")
    return {"status": store.job(job_id)["status"]}


@app.get("/", include_in_schema=False)
async def demo():
    return FileResponse(Path(__file__).parent / "demo.html")
