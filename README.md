# Replay Forge Engine (backend starter)

This is the first backend component for Replay Forge. It provides:

- a FastAPI service suitable for Render or another Docker host;
- `/health` for deployment health checks;
- `/score` to submit a Beat Saber map ZIP and `.bsor` for SimSaber scoring;
- a training-job API contract that explicitly reports that optimization is blocked until a real candidate generator is connected.

## Important limitations

This is **not yet the complete self-learning bot**. The training endpoint deliberately does not fabricate attempts or scores. Replay Forge's existing browser-side BSOR generator must be connected through a tested candidate-generation adapter, and the SimSaber import/scoring path must be validated against a real map and replay. SimSaber documents scoring a map and BSOR with `create_map`, `make_bsor`, and `calculate_score_assuming_valid_times`.

A `.bsr` BeatSaver map key is not itself a map archive. The scoring endpoint expects the actual downloaded map ZIP and the `.bsor` replay.

## Deploy

1. Create a GitHub repository and upload all files in this folder.
2. In Render, create a new Blueprint and select that repository (or create a Docker Web Service).
3. Wait for the build. Open `https://YOUR-SERVICE.onrender.com/health`; it should return `{"status":"ok"}`.
4. Open `/docs` to inspect the API.

The included Render plan is `starter` to avoid a sleeping free instance during long training. Change it only if you understand the host's sleep and storage limits. The default `/tmp` storage is ephemeral; production training needs persistent object storage/database before long-running jobs are used.

## Local run

```bash
pip install -r requirements.txt
git clone https://github.com/MetaGuard/SimSaber.git /opt/simsaber
export PYTHONPATH=/opt/simsaber:$PYTHONPATH
uvicorn server:app --reload
```

## API

`POST /score` multipart fields:
- `map_file`: Beat Saber map `.zip`
- `replay_file`: `.bsor`

`POST /training/jobs` multipart fields:
- `map_file`: Beat Saber map `.zip`
- `seed_replay`: starting `.bsor`
- `trials`: integer, 1–5000

At this stage the training job returns `status: blocked` until the optimizer is integrated. This prevents misleading “best score” claims.
