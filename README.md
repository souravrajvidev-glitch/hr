# OpenHire

Open-source AI hiring portal for any HR team. Upload résumés, extract structured
data with LLMs, score against a job description, and triage candidates in one place.

Not tied to any company — brand it as yours via `config/org.json`.

## Features

- **Full hiring pipeline** — New → Screened → Shortlisted → Interview → Offer → Hired (or Rejected)
- **AI extract & decide** — PDF → structured fields → JD match score + tier
- **Phone-screen checklist** — configurable questions, answers saved per candidate
- **Offer & landing** — offer amount/currency/start date; mark Hired with actual start; auto-fill job when headcount met
- **Public careers + referrals** — candidates and employees feed the same pipeline
- **Company-agnostic branding** — `config/org.json` / `OPENHIRE_*` env vars
- **Multi-provider LLMs** — Groq → Cerebras → NVIDIA (optional Ollama)

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python3 scripts/seed_demo.py   # optional demo jobs
./start.sh
```

Open **http://localhost:5001** → **Setup**:

1. Paste a Groq / Cerebras / NVIDIA API key  
2. Set your company name  
3. Create a job → upload résumés → **Extract** → **Screen** → hire through Offer → Hired  

No `.env` editing required for day-to-day use (keys save to `config/secrets.json`, gitignored).

### Pipeline (resume → landed)

1. Create a job (or use demo seed)
2. Upload résumés (or receive via Careers / Referrals)
3. **Extract** → **Screen** (AI)
4. Triage stages in the candidate drawer; fill phone-screen answers
5. Schedule interview → record feedback in notes
6. Move to **Offer** (comp + proposed start) → **Hired** (actual start date)

When hired count reaches the job’s vacancy target, the job is marked **filled**.

### Brand your org

Edit `config/org.json` (or set `OPENHIRE_*` env vars):

| Field | Purpose |
|--------|---------|
| `product_name` | App name in the HR dashboard |
| `org_name` | Full company name on careers / referrals |
| `org_short_name` | Short name in titles / share links |
| `logo_letter` | Letter in the nav logo square |
| `careers_blurb` | Subtitle on the public careers page |

### Screening filters

`config/common_filters.json` applies to all roles unless a job overrides them:

- `location_eligible_states` — empty `[]` means **no location hard-filter**
- Phone-screen prompts live in `config/screening_questions.json`

See `config/common_filters.example.json` for a location-restricted example.

## Project layout

```
app.py              Flask app (dashboard + careers + referrals)
db.py               SQLite model (jobs, applications, stage_events)
extractor.py        Phase 1 — PDF → extracted JSON
decider.py          Phase 2 — extracted JSON → decision
llm_client.py       Multi-provider LLM client
settings.py         Org branding loader
config/             org + common filter settings
examples/jobs/      Sample role JSONs for the CLI
scripts/            migrate.py, batch_decide.py
templates/          HTML UI
resumes/            Uploaded PDFs (gitignored)
portal.db           Local SQLite DB (gitignored)
```

## Pipeline

1. **Extract** (`extractor.py`) — 5 focused prompts → structured JSON  
2. **Decide** (`decider.py`) — authenticity (code) → hard rules → skills → soft signals → tier  

Tiers: Strong Shortlist / Shortlist / Borderline / Reject

## CLI (optional)

```bash
python3 extractor.py resumes/<slug>/<date>/
python3 scripts/batch_decide.py resumes/<slug>/<date>/ examples/jobs/<role>.json
```

## Privacy

- Never commit `.env`, `portal.db`, or `resumes/` (candidate PII)
- Rotate API keys if they were ever shared

## License

MIT — see [LICENSE](LICENSE).
