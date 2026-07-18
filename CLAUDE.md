# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Is

Automated resume screening pipeline for Planys hiring. PDFs are uploaded to a folder, processed by **Groq cloud LLMs** (extraction → decision), and results are visible in a web dashboard. No manual resume reading needed.

---

## Infrastructure

### Local Machine (`/home/sourav/Desktop/HR`)
- Source of truth for role config JSONs (`roles/`)
- **Resume parser code:** `resume-parser/` — deploy to VM when ready
- Google service account key: `resume-parser-500311-5378bd1c4001.json` — never commit this
- Groq API key: `resume-parser/.env` — never commit this
- Proxy: `http://10.0.4.1:8080` (required for internet access on VM)

### VM (where processing runs in production)
- **Host:** `se-aarunya@10.0.4.89`
- **OS:** Ubuntu 24.04.4 LTS
- **Proxy required** for Groq API calls

### SSH into the VM
```bash
sshpass -p 'Aarunya@2026' ssh -o StrictHostKeyChecking=no se-aarunya@10.0.4.89
```

### Proxy on VM
Always set before any outbound network call:
```bash
export https_proxy=http://10.0.4.1:8080
export http_proxy=http://10.0.4.1:8080
```

---

## LLM Setup (Cloud APIs — Groq primary)

**Fallback chain:** Groq → Cerebras → NVIDIA (Ollama optional last resort)

| Provider | Extract model | Decide model |
|---|---|---|
| Groq | `llama-3.1-8b-instant` | `llama-3.3-70b-versatile` |
| Cerebras | `llama-3.1-8b` | `llama-3.3-70b` |
| NVIDIA | `meta/llama-3.1-8b-instruct` | `meta/llama-3.3-70b-instruct` |

- **API keys:** set in `resume-parser/.env` — never commit
- If Groq hits rate limits (429), automatically tries Cerebras, then NVIDIA
- **Ollama fallback:** disabled by default. Set `OLLAMA_FALLBACK=true` only if all cloud providers fail

### Speed comparison
| | Old (Ollama local) | New (Groq) |
|---|---|---|
| Extraction | ~80 sec/resume | ~5–10 sec/resume |
| Decision | ~50 sec/resume | ~5–15 sec/resume |

---

## Project Layout

```
resume-parser/
├── .env                  # API keys (never commit)
├── app.py                # Flask app — HR dashboard + public careers + referrals (port 5001)
├── db.py                 # SQLite data model (jobs, applications, stage_events)
├── portal.db             # SQLite database (source of truth for jobs/candidates)
├── llm_client.py         # Multi-provider LLM client (Groq/Cerebras/NVIDIA, Ollama fallback)
├── extractor.py          # Phase 1 — PDF → extracted JSON
├── decider.py            # Phase 2 — extracted JSON → decision JSON
├── start.sh              # Start script (loads .env)
├── config/               # common_filters.json (+ legacy role JSONs used by scripts/)
├── scripts/              # One-off / CLI utilities (not imported by the app)
│   ├── migrate.py        # One-time flat-file → SQLite importer (already run)
│   └── batch_decide.py   # CLI: run decider over a batch folder of extracted JSONs
├── templates/            # dashboard.html, careers.html, career_job.html, refer*.html
├── resumes/
│   └── <slug>/<date>/    # uploaded PDFs (careers/ + referrals/ subfolders for public sources)
└── logs/
```

> Project root also has `_archive/` — files moved out during a 2026-07-03 cleanup
> (raw resume dump, orphan duplicates, the unused service-account key). See
> `_archive/README.md`. Nothing there is used by the running app.

---

## Web Dashboard

Running at **`http://10.0.4.89:5001`** (VM) or **`http://localhost:5001`** (local)

### Start dashboard
```bash
cd resume-parser
./start.sh
```

### Features
- **Sidebar** — all batches (role + date) with counts
- **Stats cards** — Strong Shortlist / Shortlist / Borderline / Reject / Pending
- **Resume table** — name, email, experience, location, score, tier, flags
- **Extract button** — runs Phase 1 on all PDFs, live log at bottom
- **Decide button** — runs Phase 2 on all extracted JSONs
- **Click any row** — modal with full extracted + decision JSON
- ⚠ = authenticity flags, ✈ = relocation required

---

## Pipeline — Phase 1: Extraction (`extractor.py`)

**Model:** llama-3.1-8b-instant via Groq | **Output:** `extracted/<filename>.json`

Runs 5 focused prompts per resume, then post-processes in code:

| Prompt | Extracts |
|---|---|
| 1 — Personal | name, email, phone, location, LinkedIn, GitHub, coding profile URLs |
| 2 — Education | all degrees, colleges, years, grades |
| 3 — Experience | all jobs — company, role, dates, responsibilities, tech used |
| 4 — Projects | only from dedicated Projects section |
| 5 — Skills | all technical skills and certifications |

**Post-processing in code:**
- `total_experience_years` — calculated from job dates
- `coding_profiles` — only actual URLs kept
- LinkedIn/GitHub — validated

### Run extraction manually
```bash
cd resume-parser
python3 extractor.py resumes/sr_eng_mern/2026-06-24/
```

---

## Pipeline — Phase 2: Decision (`batch_decide.py` → `decider.py`)

**Model:** llama-3.3-70b-versatile via Groq | **Output:** `decisions/<filename>.json`

**Step 0 — Authenticity (pure code):** copy-paste, date overlap, ghost skills
**Step 1 — Hard rules (Groq):** location, degree, experience — enforced in code
**Step 2 — Skills match:** must-have / nice-to-have scoring
**Step 3 — Soft signals:** coding activity, college tier, dev contributions
**Step 4 — Final decision:** score /10, tier assigned in code

### Run decision manually
```bash
python3 batch_decide.py resumes/sr_eng_mern/2026-06-24/ config/2026-06-24_sr_eng_mern.json
```

---

## Deploy to VM

```bash
# Sync code + config to VM
sshpass -p 'Aarunya@2026' scp -r -o StrictHostKeyChecking=no \
  resume-parser/ se-aarunya@10.0.4.89:/home/se-aarunya/

# SSH in and start
sshpass -p 'Aarunya@2026' ssh se-aarunya@10.0.4.89 '
export https_proxy=http://10.0.4.1:8080
export http_proxy=http://10.0.4.1:8080
cd /home/se-aarunya/resume-parser && ./start.sh > logs/dashboard.log 2>&1 &'
```

---

## Role Config System

Jobs are now managed in the **SQLite DB** (`portal.db`) and edited through the
dashboard UI (`POST/PATCH /api/jobs`). At decision time, `db.job_to_config()`
builds the role_config dict the decider expects directly from the job row — no
JSON files involved.

The legacy `config/*.json` role files remain only for the CLI path
(`scripts/batch_decide.py`) and were the source the one-time `scripts/migrate.py`
imported into the DB. The old top-level `roles/` folder (a byte-identical copy)
was archived to `_archive/roles/` on 2026-07-03.

### Legacy roles (imported into the DB)

| File | Job Title | Experience |
|---|---|---|
| `2026-06-24_sr_eng_mern.json` | Senior Software Engineer - Full Stack (MERN) | 4–10 yrs |
| `2026-06-05_sr_eng_embedded.json` | Senior Software Engineer - Embedded Systems | 3–8 yrs |
| `2026-06-24_fullstack_intern.json` | Software Engineering Intern - Full Stack | 0–1 yr |
| `2026-06-24_devops_intern.json` | DevOps Engineering Intern | 0–1 yr |

---

## Hard Rules (always enforced in code)

| Rule | Detail |
|---|---|
| Location | Tamil Nadu, Karnataka, or Telangana |
| Degree | BE/BTech in CS-related field. Reject MCA and BCA |
| Experience | Role-specific min/max, calculated from job dates |
| Authenticity | Copy-paste and ghost skills flagged, not auto-reject |

---

## Known Issues / Quirks

- **Groq rate limits** — free tier is 30 RPM; batch processing has built-in retry/backoff
- **Experience years are code-calculated** — model is unreliable for arithmetic
- **Hard reject enforced in code** — model's `hard_reject` field is ignored
- **Dashboard needs manual start after VM reboot** — no systemd service yet
- **API key security** — never commit `.env`; rotate if exposed
