#!/usr/bin/env python3
"""SQLite data model for the HR portal.

Jobs (open reqs) -< Applications (candidates) with pipeline state, and a
stage_events history. PDFs live on disk; everything else lives here so we can
track per-candidate state (stage, interview date, notes) that flat files can't.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "portal.db"

# Standard ATS flow. Reject is terminal and reachable from any stage.
STAGES = [
    "New", "Screened", "Shortlisted", "Interview Scheduled",
    "Interviewed", "Offer", "Hired", "Rejected",
]

JOB_MIGRATIONS = [
    ("department", "TEXT NOT NULL DEFAULT ''"),
    ("grade", "TEXT NOT NULL DEFAULT ''"),
    ("branch", "TEXT NOT NULL DEFAULT ''"),
    ("location_city", "TEXT NOT NULL DEFAULT ''"),
    ("hire_by_date", "TEXT NOT NULL DEFAULT ''"),
    ("vacancy_type", "TEXT NOT NULL DEFAULT 'fresh'"),
    ("replacement_name", "TEXT NOT NULL DEFAULT ''"),
    ("requirements", "TEXT NOT NULL DEFAULT ''"),
    ("job_description", "TEXT NOT NULL DEFAULT ''"),
    ("approval_status", "TEXT NOT NULL DEFAULT 'approved'"),
    ("approver_email", "TEXT NOT NULL DEFAULT ''"),
    ("is_final_approver", "INTEGER NOT NULL DEFAULT 1"),
    ("position_code", "TEXT NOT NULL DEFAULT ''"),
]

APPROVAL_STATUSES = ("draft", "pending", "approved", "rejected")
VACANCY_TYPES = ("fresh", "replacement")

APPLICATION_MIGRATIONS = [
    ("source", "TEXT NOT NULL DEFAULT 'hr'"),
    ("referrer_name", "TEXT NOT NULL DEFAULT ''"),
    ("referrer_email", "TEXT NOT NULL DEFAULT ''"),
    ("referral_relationship", "TEXT NOT NULL DEFAULT ''"),
    ("screening_json", "TEXT"),  # JSON: [{question, answer}]
    ("reject_reason", "TEXT NOT NULL DEFAULT ''"),
    ("offer_amount", "TEXT NOT NULL DEFAULT ''"),
    ("offer_currency", "TEXT NOT NULL DEFAULT 'USD'"),
    ("offer_start_date", "TEXT NOT NULL DEFAULT ''"),
    ("offer_notes", "TEXT NOT NULL DEFAULT ''"),
    ("start_date", "TEXT NOT NULL DEFAULT ''"),  # actual start when Hired
]

PUBLIC_JOB_FIELDS = (
    "id", "title", "slug", "position_code", "department", "grade", "branch",
    "location_city", "location_states", "experience_min", "experience_max",
    "degree_rule", "must_have", "nice_to_have", "requirements", "job_description",
    "target_hires", "hire_by_date", "vacancy_type", "created_at",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    title          TEXT NOT NULL,
    slug           TEXT UNIQUE NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open',   -- open | closed | filled
    experience_min REAL NOT NULL DEFAULT 0,
    experience_max REAL NOT NULL DEFAULT 100,
    degree_rule    TEXT NOT NULL DEFAULT '',
    location_states TEXT NOT NULL DEFAULT '[]',     -- JSON array of lowercased states
    must_have      TEXT NOT NULL DEFAULT '[]',      -- JSON array
    nice_to_have   TEXT NOT NULL DEFAULT '[]',      -- JSON array
    reject_if      TEXT NOT NULL DEFAULT '[]',      -- JSON array
    target_hires   INTEGER NOT NULL DEFAULT 1,
    notes          TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id         INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    filename       TEXT NOT NULL,
    pdf_path       TEXT,
    extracted_json TEXT,
    decision_json  TEXT,
    name           TEXT,
    email          TEXT,
    experience     REAL,
    location       TEXT,
    score          REAL,
    tier           TEXT,
    stage          TEXT NOT NULL DEFAULT 'New',
    interview_date TEXT,
    interviewer    TEXT,
    notes          TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    UNIQUE(job_id, filename)
);

CREATE TABLE IF NOT EXISTS stage_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    from_stage     TEXT,
    to_stage       TEXT NOT NULL,
    note           TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_app_job ON applications(job_id);
CREATE INDEX IF NOT EXISTS idx_event_app ON stage_events(application_id);
"""


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _conn():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _migrate_jobs(c):
    existing = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
    for col, typedef in JOB_MIGRATIONS:
        if col not in existing:
            c.execute(f"ALTER TABLE jobs ADD COLUMN {col} {typedef}")
    # backfill position codes for legacy rows
    rows = c.execute(
        "SELECT id, title, department, location_city, created_at, position_code FROM jobs WHERE position_code=''"
    ).fetchall()
    for row in rows:
        code = _position_code(row["title"], row["department"], row["location_city"], row["id"], row["created_at"])
        c.execute("UPDATE jobs SET position_code=? WHERE id=?", (code, row["id"]))


def _migrate_applications(c):
    existing = {r[1] for r in c.execute("PRAGMA table_info(applications)")}
    for col, typedef in APPLICATION_MIGRATIONS:
        if col not in existing:
            c.execute(f"ALTER TABLE applications ADD COLUMN {col} {typedef}")


def init_db():
    with _conn() as c:
        c.executescript(SCHEMA)
        _migrate_jobs(c)
        _migrate_applications(c)


# ---------- serialization ----------

_JSON_COLS = {"location_states", "must_have", "nice_to_have", "reject_if"}


def _job_row(row):
    d = dict(row)
    for k in _JSON_COLS:
        d[k] = json.loads(d.get(k) or "[]")
    return d


def _app_row(row):
    d = dict(row)
    d["extracted"] = json.loads(d.pop("extracted_json")) if d.get("extracted_json") else None
    d["decision"] = json.loads(d.pop("decision_json")) if d.get("decision_json") else None
    raw_screen = d.pop("screening_json", None)
    d["screening"] = json.loads(raw_screen) if raw_screen else []
    return d


# ---------- jobs ----------

def _word_abbr(text, length=3):
    if not text:
        return "Gen"
    word = text.strip().split()[0]
    return (word[:length] or "X").capitalize()


def _position_code(title, department, location_city, job_id, created_at=None):
    date = (created_at or _now())[:10]
    return f"{_word_abbr(title)}-{_word_abbr(department or title)}-{_word_abbr(location_city or 'Remote')}-{date}-{job_id}"


def _slugify(title):
    base = "".join(ch.lower() if ch.isalnum() else "_" for ch in title)
    base = "_".join(filter(None, base.split("_"))) or "job"
    with _conn() as c:
        slug, i = base, 2
        while c.execute("SELECT 1 FROM jobs WHERE slug=?", (slug,)).fetchone():
            slug = f"{base}_{i}"
            i += 1
    return slug


def _approval_status(data):
    status = (data.get("approval_status") or "approved").strip().lower()
    return status if status in APPROVAL_STATUSES else "approved"


def _vacancy_type(data):
    vtype = (data.get("vacancy_type") or "fresh").strip().lower()
    return vtype if vtype in VACANCY_TYPES else "fresh"


def create_job(data):
    slug = data.get("slug") or _slugify(data.get("title", "job"))
    created = _now()
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO jobs (title, slug, status, experience_min, experience_max,
               degree_rule, location_states, must_have, nice_to_have, reject_if,
               target_hires, notes, created_at,
               department, grade, branch, location_city, hire_by_date, vacancy_type,
               replacement_name, requirements, job_description, approval_status,
               approver_email, is_final_approver, position_code)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                data.get("title", "Untitled Job"),
                slug,
                data.get("status", "open"),
                float(data.get("experience_min", 0) or 0),
                float(data.get("experience_max", 100) or 100),
                data.get("degree_rule", ""),
                json.dumps([s.strip().lower() for s in data.get("location_states", []) if s.strip()]),
                json.dumps([s for s in data.get("must_have", []) if s]),
                json.dumps([s for s in data.get("nice_to_have", []) if s]),
                json.dumps([s for s in data.get("reject_if", []) if s]),
                int(data.get("target_hires", 1) or 1),
                data.get("notes", ""),
                created,
                data.get("department", ""),
                data.get("grade", ""),
                data.get("branch", ""),
                data.get("location_city", ""),
                data.get("hire_by_date", ""),
                _vacancy_type(data),
                data.get("replacement_name", "") if _vacancy_type(data) == "replacement" else "",
                data.get("requirements", ""),
                data.get("job_description", ""),
                _approval_status(data),
                data.get("approver_email", ""),
                1 if data.get("is_final_approver", True) else 0,
                "",
            ),
        )
        job_id = cur.lastrowid
        code = data.get("position_code") or _position_code(
            data.get("title", "Untitled Job"),
            data.get("department", ""),
            data.get("location_city", ""),
            job_id,
            created,
        )
        c.execute("UPDATE jobs SET position_code=? WHERE id=?", (code, job_id))
        return job_id


def list_jobs(q=None):
    with _conn() as c:
        if q and len(q.strip()) >= 2:
            jobs = search_jobs(q.strip(), attach_counts=False)
        else:
            jobs = [_job_row(r) for r in c.execute("SELECT * FROM jobs ORDER BY created_at DESC")]
        # attach per-stage counts
        counts = {}
        for r in c.execute("SELECT job_id, stage, COUNT(*) n FROM applications GROUP BY job_id, stage"):
            counts.setdefault(r["job_id"], {})[r["stage"]] = r["n"]
        for j in jobs:
            jc = counts.get(j["id"], {})
            j["applicant_count"] = sum(jc.values())
            j["stage_counts"] = jc
    return jobs


def search_jobs(q, limit=50, attach_counts=True):
    like = f"%{q}%"
    with _conn() as c:
        rows = c.execute(
            """SELECT * FROM jobs
               WHERE title LIKE ? OR department LIKE ? OR location_city LIKE ?
                  OR position_code LIKE ? OR branch LIKE ? OR grade LIKE ?
                  OR notes LIKE ? OR requirements LIKE ? OR job_description LIKE ?
               ORDER BY created_at DESC LIMIT ?""",
            (like, like, like, like, like, like, like, like, like, limit),
        ).fetchall()
        jobs = [_job_row(r) for r in rows]
        if not attach_counts:
            return jobs
        counts = {}
        for r in c.execute("SELECT job_id, stage, COUNT(*) n FROM applications GROUP BY job_id, stage"):
            counts.setdefault(r["job_id"], {})[r["stage"]] = r["n"]
        for j in jobs:
            jc = counts.get(j["id"], {})
            j["applicant_count"] = sum(jc.values())
            j["stage_counts"] = jc
    return jobs


def get_job(job_id):
    with _conn() as c:
        row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return _job_row(row) if row else None


def update_job(job_id, data):
    cols = {}
    for k in (
        "title", "status", "degree_rule", "notes", "department", "grade", "branch",
        "location_city", "hire_by_date", "replacement_name", "requirements",
        "job_description", "approver_email", "position_code",
    ):
        if k in data:
            cols[k] = data[k] or ""
    for k in ("experience_min", "experience_max"):
        if k in data:
            cols[k] = float(data[k] or 0)
    if "target_hires" in data:
        cols["target_hires"] = int(data["target_hires"] or 1)
    if "approval_status" in data:
        cols["approval_status"] = _approval_status(data)
    if "vacancy_type" in data:
        cols["vacancy_type"] = _vacancy_type(data)
        if cols["vacancy_type"] != "replacement":
            cols["replacement_name"] = ""
    if "is_final_approver" in data:
        cols["is_final_approver"] = 1 if data["is_final_approver"] else 0
    for k in ("location_states", "must_have", "nice_to_have", "reject_if"):
        if k in data:
            v = data[k] or []
            v = [s.strip().lower() for s in v if s.strip()] if k == "location_states" else [s for s in v if s]
            cols[k] = json.dumps(v)
    if not cols:
        return
    sets = ", ".join(f"{k}=?" for k in cols)
    with _conn() as c:
        c.execute(f"UPDATE jobs SET {sets} WHERE id=?", list(cols.values()) + [job_id])
        if any(k in data for k in ("title", "department", "location_city")) and "position_code" not in data:
            row = c.execute("SELECT title, department, location_city, created_at FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row:
                code = _position_code(row["title"], row["department"], row["location_city"], job_id, row["created_at"])
                c.execute("UPDATE jobs SET position_code=? WHERE id=?", (code, job_id))


def delete_job(job_id):
    with _conn() as c:
        c.execute("DELETE FROM jobs WHERE id=?", (job_id,))


def _public_job_view(job):
    return {k: job[k] for k in PUBLIC_JOB_FIELDS if k in job}


def get_public_job(job_id):
    job = get_job(job_id)
    if not job or job["status"] != "open" or job.get("approval_status") != "approved":
        return None
    return _public_job_view(job)


def list_public_jobs(skill="", department="", location="", q="", limit=100):
    clauses = ["status='open'", "approval_status='approved'"]
    params = []
    if skill:
        like = f"%{skill}%"
        clauses.append(
            "(title LIKE ? OR must_have LIKE ? OR nice_to_have LIKE ? OR requirements LIKE ? OR job_description LIKE ?)"
        )
        params.extend([like] * 5)
    if department:
        clauses.append("department LIKE ?")
        params.append(f"%{department}%")
    if location:
        clauses.append("location_city LIKE ?")
        params.append(f"%{location}%")
    if q:
        like = f"%{q}%"
        clauses.append(
            "(title LIKE ? OR department LIKE ? OR location_city LIKE ? OR position_code LIKE ?"
            " OR requirements LIKE ? OR job_description LIKE ?)"
        )
        params.extend([like] * 6)
    sql = f"SELECT * FROM jobs WHERE {' AND '.join(clauses)} ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    with _conn() as c:
        return [_public_job_view(_job_row(r)) for r in c.execute(sql, params)]


def public_job_filters():
    with _conn() as c:
        depts = [
            r["department"]
            for r in c.execute(
                """SELECT DISTINCT department FROM jobs
                   WHERE status='open' AND approval_status='approved' AND department != ''
                   ORDER BY department"""
            )
        ]
        locations = [
            r["location_city"]
            for r in c.execute(
                """SELECT DISTINCT location_city FROM jobs
                   WHERE status='open' AND approval_status='approved' AND location_city != ''
                   ORDER BY location_city"""
            )
        ]
    return {"departments": depts, "locations": locations}


def overview_stats():
    with _conn() as c:
        jobs = c.execute("SELECT id, title, slug, status FROM jobs ORDER BY created_at DESC").fetchall()
        stage_counts = {}
        for r in c.execute("SELECT job_id, stage, COUNT(*) n FROM applications GROUP BY job_id, stage"):
            stage_counts.setdefault(r["job_id"], {})[r["stage"]] = r["n"]
    funnel = {s: 0 for s in STAGES}
    for jc in stage_counts.values():
        for s, n in jc.items():
            funnel[s] = funnel.get(s, 0) + n
    jobs_out = []
    for j in jobs:
        jc = stage_counts.get(j["id"], {})
        jobs_out.append({**dict(j), "total": sum(jc.values()), "stage_counts": jc})
    return {
        "jobs": jobs_out,
        "funnel": funnel,
        "stages": STAGES,
        "total_jobs": len(jobs),
        "open_jobs": sum(1 for j in jobs if j["status"] == "open"),
        "total_candidates": sum(funnel.values()),
    }


def job_to_config(job):
    """Build the role_config dict the decider expects from a job row."""
    return {
        "job_title": job["title"],
        "experience_years": {"min": job["experience_min"], "max": job["experience_max"]},
        "degree": job["degree_rule"],
        "must_have": job["must_have"],
        "nice_to_have": job["nice_to_have"],
        "reject_if": job["reject_if"],
        "override_common_filters": {
            "degree": job["degree_rule"],
            "location_eligible_states": job["location_states"],
        },
    }


# ---------- applications ----------

def add_application(
    job_id, filename, pdf_path=None, source="hr", name=None, email=None,
    referrer_name=None, referrer_email=None, referral_relationship=None, notes="",
):
    """Insert a candidate if not already present for this job. Returns (app_id, created)."""
    with _conn() as c:
        existing = c.execute(
            "SELECT id FROM applications WHERE job_id=? AND filename=?", (job_id, filename)
        ).fetchone()
        if existing:
            return existing["id"], False
        now = _now()
        cur = c.execute(
            """INSERT INTO applications (job_id, filename, pdf_path, name, email, stage,
               source, referrer_name, referrer_email, referral_relationship, notes,
               created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job_id, filename, str(pdf_path) if pdf_path else None,
                name, email, "New", source,
                referrer_name or "", referrer_email or "", referral_relationship or "",
                notes or "", now, now,
            ),
        )
        app_id = cur.lastrowid
        note = f"source: {source}"
        if referrer_email:
            note += f"; referred by {referrer_email}"
        c.execute(
            "INSERT INTO stage_events (application_id, from_stage, to_stage, note, created_at) VALUES (?,?,?,?,?)",
            (app_id, None, "New", note, now),
        )
        return app_id, True


def list_applications(job_id):
    with _conn() as c:
        return [_app_row(r) for r in c.execute(
            "SELECT * FROM applications WHERE job_id=? ORDER BY (score IS NULL), score DESC, filename",
            (job_id,),
        )]


def get_application(app_id):
    with _conn() as c:
        row = c.execute("SELECT * FROM applications WHERE id=?", (app_id,)).fetchone()
        return _app_row(row) if row else None


def delete_application(app_id):
    with _conn() as c:
        c.execute("DELETE FROM applications WHERE id=?", (app_id,))


def search_applications(q, limit=50):
    like = f"%{q}%"
    with _conn() as c:
        rows = c.execute(
            """SELECT a.*, j.title AS job_title, j.id AS job_ref FROM applications a
               JOIN jobs j ON a.job_id = j.id
               WHERE a.name LIKE ? OR a.email LIKE ? OR a.filename LIKE ? OR a.location LIKE ?
                  OR a.referrer_name LIKE ? OR a.referrer_email LIKE ?
               ORDER BY (a.score IS NULL), a.score DESC LIMIT ?""",
            (like, like, like, like, like, like, limit),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        out.append({
            "id": d["id"], "job_id": d["job_id"], "job_title": d["job_title"],
            "name": d["name"], "email": d["email"], "location": d["location"],
            "experience": d["experience"], "score": d["score"], "tier": d["tier"],
            "stage": d["stage"], "filename": d["filename"], "source": d.get("source"),
            "referrer_name": d.get("referrer_name"), "referrer_email": d.get("referrer_email"),
        })
    return out


def _referral_row(row):
    d = dict(row)
    return {
        "id": d["id"], "job_id": d["job_id"], "job_title": d["job_title"],
        "candidate_name": d.get("name") or d.get("filename"),
        "candidate_email": d.get("email"),
        "referrer_name": d.get("referrer_name") or "",
        "referrer_email": d.get("referrer_email") or "",
        "referral_relationship": d.get("referral_relationship") or "",
        "stage": d["stage"], "tier": d.get("tier"), "score": d.get("score"),
        "created_at": d["created_at"], "notes": d.get("notes") or "",
    }


def list_referrals(limit=200):
    with _conn() as c:
        rows = c.execute(
            """SELECT a.*, j.title AS job_title FROM applications a
               JOIN jobs j ON a.job_id = j.id
               WHERE a.source = 'referral'
               ORDER BY a.created_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return [_referral_row(r) for r in rows]


def list_referrals_by_employee(email, limit=50):
    email = (email or "").strip().lower()
    if not email:
        return []
    with _conn() as c:
        rows = c.execute(
            """SELECT a.*, j.title AS job_title FROM applications a
               JOIN jobs j ON a.job_id = j.id
               WHERE a.source = 'referral' AND lower(a.referrer_email) = ?
               ORDER BY a.created_at DESC LIMIT ?""",
            (email, limit),
        ).fetchall()
    return [_referral_row(r) for r in rows]


def save_extraction(app_id, extracted):
    loc = ", ".join(filter(None, [extracted.get("location_city"), extracted.get("location_state")]))
    with _conn() as c:
        c.execute(
            """UPDATE applications SET extracted_json=?, name=?, email=?, experience=?,
               location=?, updated_at=? WHERE id=?""",
            (
                json.dumps(extracted),
                extracted.get("name"),
                extracted.get("email"),
                extracted.get("total_experience_years"),
                loc or None,
                _now(),
                app_id,
            ),
        )


def save_decision(app_id, decision, advance_stage=True):
    """Store the decision and (optionally) nudge the stage to 'Screened'."""
    tier = decision.get("tier")
    with _conn() as c:
        row = c.execute("SELECT stage FROM applications WHERE id=?", (app_id,)).fetchone()
        stage = row["stage"] if row else "New"
        new_stage = stage
        if advance_stage and stage == "New":
            new_stage = "Screened"
        c.execute(
            """UPDATE applications SET decision_json=?, score=?, tier=?, stage=?, updated_at=?
               WHERE id=?""",
            (json.dumps(decision), decision.get("score"), tier, new_stage, _now(), app_id),
        )
        if new_stage != stage:
            c.execute(
                "INSERT INTO stage_events (application_id, from_stage, to_stage, note, created_at) VALUES (?,?,?,?,?)",
                (app_id, stage, new_stage, "auto: screened", _now()),
            )


def set_stage(app_id, to_stage, note="", interview_date=None, interviewer=None,
              reject_reason=None, offer_amount=None, offer_currency=None,
              offer_start_date=None, offer_notes=None, start_date=None):
    if to_stage not in STAGES:
        raise ValueError(f"unknown stage: {to_stage}")
    with _conn() as c:
        row = c.execute("SELECT stage FROM applications WHERE id=?", (app_id,)).fetchone()
        if not row:
            return
        from_stage = row["stage"]
        fields = ["stage=?", "updated_at=?"]
        vals = [to_stage, _now()]
        if interview_date is not None:
            fields.append("interview_date=?"); vals.append(interview_date)
        if interviewer is not None:
            fields.append("interviewer=?"); vals.append(interviewer)
        if reject_reason is not None:
            fields.append("reject_reason=?"); vals.append(reject_reason)
        if offer_amount is not None:
            fields.append("offer_amount=?"); vals.append(offer_amount)
        if offer_currency is not None:
            fields.append("offer_currency=?"); vals.append(offer_currency)
        if offer_start_date is not None:
            fields.append("offer_start_date=?"); vals.append(offer_start_date)
        if offer_notes is not None:
            fields.append("offer_notes=?"); vals.append(offer_notes)
        if start_date is not None:
            fields.append("start_date=?"); vals.append(start_date)
        vals.append(app_id)
        c.execute(f"UPDATE applications SET {', '.join(fields)} WHERE id=?", vals)
        c.execute(
            "INSERT INTO stage_events (application_id, from_stage, to_stage, note, created_at) VALUES (?,?,?,?,?)",
            (app_id, from_stage, to_stage, note, _now()),
        )


def update_application(app_id, **fields):
    allowed = {
        "interview_date", "interviewer", "notes", "reject_reason",
        "offer_amount", "offer_currency", "offer_start_date", "offer_notes",
        "start_date", "screening",
    }
    sets, vals = [], []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "screening":
            sets.append("screening_json=?")
            vals.append(json.dumps(v if isinstance(v, list) else []))
        else:
            sets.append(f"{k}=?")
            vals.append(v)
    if not sets:
        return
    sets.append("updated_at=?"); vals.append(_now()); vals.append(app_id)
    with _conn() as c:
        c.execute(f"UPDATE applications SET {', '.join(sets)} WHERE id=?", vals)


def mark_job_filled_if_complete(job_id):
    """If hired count reaches target_hires, set job status to filled."""
    with _conn() as c:
        job = c.execute("SELECT target_hires, status FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not job or job["status"] != "open":
            return False
        hired = c.execute(
            "SELECT COUNT(*) n FROM applications WHERE job_id=? AND stage='Hired'", (job_id,)
        ).fetchone()["n"]
        if hired >= (job["target_hires"] or 1):
            c.execute("UPDATE jobs SET status='filled' WHERE id=?", (job_id,))
            return True
    return False


def stage_history(app_id):
    with _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM stage_events WHERE application_id=? ORDER BY created_at", (app_id,)
        )]
