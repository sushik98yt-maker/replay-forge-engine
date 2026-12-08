"""Replay Forge scoring/training API.

This service scores uploaded BSOR files against uploaded Beat Saber map archives
using SimSaber. It deliberately does not invent scores or claim an optimizer is
working until a real candidate generator is connected.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

APP_DIR = Path(os.getenv("DATA_DIR", "/tmp/replay-forge"))
APP_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = int(os.getenv("MAX_UPLOAD_BYTES", str(100 * 1024 * 1024)))

app = FastAPI(title="Replay Forge Engine", version="0.1.0")
allowed = [x.strip() for x in os.getenv("CORS_ORIGINS", "*").split(",") if x.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"]
)

jobs: dict[str, dict[str, Any]] = {}


def _save_upload(upload: UploadFile, destination: Path) -> None:
    total = 0
    with destination.open("wb") as out:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_UPLOAD:
                destination.unlink(missing_ok=True)
                raise HTTPException(413, f"Upload exceeds {MAX_UPLOAD} bytes")
            out.write(chunk)


def _score_with_simsaber(map_archive: Path, replay_file: Path) -> dict[str, Any]:
    """Run the documented SimSaber API; import errors are surfaced, not hidden."""
    try:
        from main import calculate_score_assuming_valid_times  # type: ignore
        from bsor.Bsor import make_bsor  # type: ignore
        from interpretMapFiles import create_map  # type: ignore
    except Exception as exc:
        raise RuntimeError(
            "SimSaber is not installed or its imports are unavailable. "
            "See the setup instructions in README.md."
        ) from exc

    with tempfile.TemporaryDirectory(prefix="rf-map-") as tmp:
        map_dir = Path(tmp)
        shutil.unpack_archive(str(map_archive), str(map_dir))
        map_obj = create_map(str(map_dir))
        with replay_file.open("rb") as stream:
            replay_obj = make_bsor(stream)
        result = calculate_score_assuming_valid_times(map_obj, replay_obj)
    # Keep the simulator's native result as a string too, since its return type
    # can change between revisions and should not be misrepresented as pp.
    return {"simulator": "SimSaber", "score_result": str(result)}


@app.get("/")
def root() -> dict[str, str]:
    return {"service": "Replay Forge Engine", "status": "online", "docs": "/docs"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/score")
async def score_replay(
    map_file: UploadFile = File(...),
    replay_file: UploadFile = File(...),
) -> dict[str, Any]:
    if not map_file.filename or not map_file.filename.lower().endswith((".zip", ".bplist")):
        raise HTTPException(400, "Map must be a Beat Saber ZIP archive")
    if not replay_file.filename or not replay_file.filename.lower().endswith(".bsor"):
        raise HTTPException(400, "Replay must be a .bsor file")

    with tempfile.TemporaryDirectory(prefix="rf-score-") as tmp:
        folder = Path(tmp)
        map_path, replay_path = folder / "map.zip", folder / "replay.bsor"
        _save_upload(map_file, map_path)
        _save_upload(replay_file, replay_path)
        try:
            result = await asyncio.to_thread(_score_with_simsaber, map_path, replay_path)
        except Exception as exc:
            raise HTTPException(422, f"Scoring failed: {exc}") from exc
    return {"verified_by": "SimSaber", **result}


@app.post("/training/jobs")
async def create_training_job(
    map_file: UploadFile = File(...),
    seed_replay: UploadFile = File(...),
    trials: int = 100,
) -> dict[str, Any]:
    """Create a job shell. Real training waits for candidate-generation adapter."""
    if trials < 1 or trials > 5000:
        raise HTTPException(400, "trials must be between 1 and 5000")
    if not map_file.filename or not map_file.filename.lower().endswith(".zip"):
        raise HTTPException(400, "Map must be a .zip archive")
    if not seed_replay.filename or not seed_replay.filename.lower().endswith(".bsor"):
        raise HTTPException(400, "Seed replay must be a .bsor file")

    job_id = str(uuid.uuid4())
    job_dir = APP_DIR / job_id
    job_dir.mkdir(parents=True)
    _save_upload(map_file, job_dir / "map.zip")
    _save_upload(seed_replay, job_dir / "seed.bsor")
    jobs[job_id] = {
        "id": job_id,
        "status": "blocked",
        "trials_requested": trials,
        "trials_completed": 0,
        "best_replay": None,
        "message": (
            "Scoring endpoint is ready to wire up, but candidate generation is "
            "not connected. No trial scores have been fabricated."
        ),
    }
    return jobs[job_id]


@app.get("/training/jobs/{job_id}")
def get_training_job(job_id: str) -> dict[str, Any]:
    if job_id not in jobs:
        raise HTTPException(404, "Training job not found")
    return jobs[job_id]


@app.get("/training/jobs/{job_id}/best")
def get_best_replay(job_id: str) -> FileResponse:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Training job not found")
    best = job.get("best_replay")
    if not best or not Path(best).is_file():
        raise HTTPException(404, "No best replay has been produced yet")
    return FileResponse(best, media_type="application/octet-stream", filename="replay-forge-best.bsor")
