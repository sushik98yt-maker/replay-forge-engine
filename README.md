# Replay Forge Engine

FastAPI backend for Replay Forge.

## Current capabilities

- `GET /health`: deployment health check.
- `POST /score`: parses a map archive and BSOR, then runs SimSaber's score reconstruction routine.
- `POST /training/jobs`: accepts a map ZIP and seed BSOR and creates a job record.
- `GET /training/jobs/{job_id}`: reports job status.
- `GET /training/jobs/{job_id}/best`: serves a best replay only if a future generator has produced one.

## Important: what is not implemented yet

Replay Forge does **not** currently generate new valid gameplay attempts, simulate saber-to-note collisions, or optimize a score. Training jobs therefore return `status: blocked`. No candidate scores or "best" replays are fabricated.

The current SimSaber integration calls `calculate_score_assuming_valid_times`. This reconstructs swing/accuracy scoring from cut events already recorded in a replay, assuming their event times are valid. It is **not** a complete independent collision validator: it does not discover new note hits, prove misses, or validate that every recorded cut physically occurred at the correct time. The API response now states this validation scope and compares the reconstructed score with the score recorded in the BSOR.

The bundled SimSaber map parser is for legacy map data and has not been verified against modern Beat Saber v3/v4 map formats. Do not treat a successful parse as proof of full compatibility.

## Deploy

The included Dockerfile installs SimSaber and the Python dependencies. Render uses `render.yaml` and `/health` as its health check.

Training jobs are currently held in process memory and files are stored under `DATA_DIR` (default `/tmp/replay-forge`). Render restarts or ephemeral storage can erase them. Durable storage and a persistent job queue are required before long-running training is production-ready.

## Local run

```bash
pip install -r requirements.txt
git clone --depth 1 https://github.com/MetaGuard/SimSaber.git /opt/simsaber
export PYTHONPATH=/opt/simsaber:$PYTHONPATH
uvicorn server:app --reload
```

## API

`POST /score` multipart fields:
- `map_file`: Beat Saber map ZIP archive
- `replay_file`: `.bsor` replay

`POST /training/jobs` multipart fields:
- `map_file`: Beat Saber map ZIP archive
- `seed_replay`: starting `.bsor` replay
- `trials`: integer from 1 to 5000

The training endpoint is an API shell until a genuine candidate generator and independent gameplay validation pipeline are integrated.
