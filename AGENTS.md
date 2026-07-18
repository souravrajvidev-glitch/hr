# AGENTS.md

See `CLAUDE.md` and `README.md` for the full product overview, architecture, and pipeline. This file adds environment-specific notes for agents.

## Cursor Cloud specific instructions

### Services

OpenHire is a single Flask app (`app.py`) serving three surfaces on **one process, port 5001**:
- HR dashboard (`/`), public careers (`/careers`), employee referrals (`/refer`).
- Storage is embedded SQLite (`portal.db`, gitignored) — no separate DB process; `db.init_db()` auto-creates/migrates it on startup.

### Run / lint / test / build

- Run (dev): `./start.sh` (serves http://localhost:5001). It sources `.env` if present, then prefers `.venv/bin/python`, else `python3`. Always run inside the virtualenv the update script creates.
- There is **no build step** (server-rendered Jinja templates, no frontend bundler) and **no test suite** in this repo.
- There is **no configured linter**. For a quick syntax check use `.venv/bin/python -m py_compile app.py db.py extractor.py decider.py llm_client.py settings.py secrets_store.py scripts/*.py`.
- Optional demo data: `.venv/bin/python scripts/seed_demo.py` (synthetic only). Reset with `rm -f portal.db portal.db-*` before re-seeding.

### Non-obvious caveats

- **`python3-venv` (apt `python3.12-venv`) is required** to create the virtualenv; the base image ships Python 3.12 but not the venv module. The update script installs it.
- **LLM API keys are NOT set in this environment.** The app runs fully without them, and all ATS features work (create jobs, upload PDFs, move candidates through stages, careers/referrals). Only the AI **Extract** and **Screen** actions need a provider key (Groq / Cerebras / NVIDIA). Add a key at runtime via the **Setup** page (persists to `config/secrets.json`, gitignored) or via env vars — no `.env` edit required.
- After creating a job in the dashboard, the new requisition is persisted immediately (confirmed via `GET /api/jobs`) but the left sidebar list may not visibly refresh until you reload or reselect; this is a UI refresh nuance, not a data-loss issue.
