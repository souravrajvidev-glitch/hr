# CLAUDE.md

Guidance for AI coding agents working in this repository.

## What this project is

**OpenHire** — open-source, company-agnostic AI résumé screening + lightweight ATS.
Any HR team can brand it and use it. PDFs are uploaded, processed by cloud LLMs
(extract → decide), and managed in a web dashboard.

## Layout

```
app.py / db.py / extractor.py / decider.py / llm_client.py / settings.py
config/          org.json (gitignored), org.example.json, common_filters.json
examples/jobs/   sample role configs for CLI only
scripts/         migrate.py, batch_decide.py
templates/       dashboard, careers, refer*
resumes/         uploaded PDFs (gitignored)
portal.db        SQLite (gitignored)
```

## Run locally

```bash
cp .env.example .env          # add LLM API keys
cp config/org.example.json config/org.json
./start.sh                    # http://localhost:5001
```

## LLM providers

Fallback chain (configurable via env): Groq → Cerebras → NVIDIA. Optional Ollama
with `OLLAMA_FALLBACK=true`. Keys live in `.env` — never commit.

## Branding & filters

- Org branding: `settings.load_org()` ← `config/org.json` or `OPENHIRE_*` env
- Hard filters: `config/common_filters.json` — empty `location_eligible_states` = no geo reject
- Jobs live in SQLite; `db.job_to_config()` builds the decider role_config

## Hard rules (enforced in code)

| Rule | Detail |
|------|--------|
| Location | Only if `location_eligible_states` is non-empty |
| Degree / experience | Per-job rules from the DB |
| Authenticity | Copy-paste / ghost skills flagged, not auto-reject |

## Full pipeline

Stages: `New` → `Screened` → `Shortlisted` → `Interview Scheduled` → `Interviewed` → `Offer` → `Hired` | `Rejected`

Per-candidate fields beyond AI: phone-screen answers (`screening_json`), interview date/interviewer, offer amount/currency/start, reject reason, actual start date. Hiring to target auto-marks the job `filled`.

Demo data: `python3 scripts/seed_demo.py` (synthetic only — never commit real résumés).

## Do not

- Commit secrets, DBs, or candidate résumés
- Re-introduce company-specific branding or internal infrastructure into docs/code
- Trust the model's `hard_reject` field — `decider.enforce_hard_reject()` is authoritative
- Re-seed from old employer résumés via `migrate.py` for open-source demos — use `seed_demo.py` instead
