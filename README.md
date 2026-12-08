# Replay Forge Engine

FastAPI backend for Replay Forge.

## API

- `GET /health`: deployment health check.
- `POST /score`: parses a map archive and BSOR, then runs SimSaber's score reconstruction routine.
- `POST /training/jobs`: accepts a map ZIP and seed BSOR, creates a job, and automatically queues the requested number of experimental motion variations (default 256).
- `POST /training/jobs/{job_id}/generate`: generates experimental motion variations from the seed BSOR. Optional `trials` query parameter, 1–5000.
- `GET /training/jobs/{job_id}`: reports job status.
- `GET /training/jobs/{job_id}/validation`: checks seed replay note events against map notes by time, lane, layer and color (diagnostic only).
- `GET /training/jobs/{job_id}/candidates`: lists generated candidate metadata.
- `GET /training/jobs/{job_id}/candidates/{candidate_id}`: downloads a candidate BSOR.
- `GET /training/jobs/{job_id}/best`: serves a best replay only if a future validated optimizer has produced one.

## Experimental candidate generator

The first generator automatically creates smooth, modest hand-position and hand-rotation variations of a seed replay and writes them as BSOR files. Candidate 0 is an unchanged copy of the seed. Each output is parsed again after writing to catch malformed BSOR serialization.

**These candidates are unscored experiments, not proven gameplay.** The generator preserves the seed's note-event records and score metadata. It does not generate new note hits, detect misses, validate saber-to-note collisions, or calculate a trustworthy new score. Do not submit these variants to BeatLeader as new scored plays. The API intentionally does not label any candidate as "best".

## Map/replay alignment diagnostics\n\nThe `/training/jobs/{job_id}/validation` endpoint parses v2/v3 map note arrays and v4 indexed `colorNotes`/`colorNotesData` entries and compares seed BSOR note events to map notes using timestamp, lane, layer and color. It reports unmatched events and unmatched map notes. This is a useful consistency check, but it is not saber collision physics, cut-direction validation, or score validation. v4 indexed note tables are explicitly rejected rather than guessed.\n\n## Scoring limitations

The current SimSaber integration calls `calculate_score_assuming_valid_times`. This reconstructs swing/accuracy scoring from cut events already recorded in a replay, assuming their event times are valid. It is **not** a complete independent collision validator: it does not discover new note hits, prove misses, or validate that every recorded cut physically occurred at the correct time. The `/score` response states this validation scope and compares the reconstructed score with the score recorded in the BSOR.

The bundled SimSaber map parser targets legacy map data and has not been verified against modern Beat Saber v3/v4 map formats. A successful parse is not proof of full compatibility.

## Deployment and persistence

The included Dockerfile installs SimSaber and the Python dependencies. Render uses `render.yaml` and `/health` as its health check.

Jobs are currently held in process memory and files are stored under `DATA_DIR` (default `/tmp/replay-forge`). Render restarts or ephemeral storage can erase them. Durable storage and a persistent job queue are required before long-running training is production-ready.

## Local run

```bash
pip install -r requirements.txt
git clone --depth 1 https://github.com/MetaGuard/SimSaber.git /opt/simsaber
export PYTHONPATH=/opt/simsaber:$PYTHONPATH
uvicorn server:app --reload
```

## Genuine CyberRamen-style optimizer still required

To turn these experiments into a real optimizer, Replay Forge still needs a map-version-aware note parser, motion synthesis that targets each note's direction and saber assignment, a complete collision/miss/bomb/obstacle simulator, independent score validation, and a search loop that ranks only independently validated candidates. Until that exists, no scores are invented and no automatic BeatLeader submission is enabled.
