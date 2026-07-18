#!/usr/bin/env python3
"""One-time (idempotent) import of the old filesystem data into SQLite.

config/*.json  -> jobs
resumes/<slug>/<date>/*.pdf (+ extracted/ + decisions/) -> applications
"""

import json
import re
import sqlite3
import sys
from pathlib import Path

# Allow running from scripts/ — put the project root on the path
# so `import db` resolves and BASE points at the project root, not scripts/.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db

BASE = Path(__file__).resolve().parent.parent
CONFIG = BASE / "examples" / "jobs"
RESUMES = BASE / "resumes"


def _slug_from_config(stem):
    # "2026-06-24_sr_eng_mern" -> "sr_eng_mern"
    return re.sub(r"^\d{4}-\d{2}-\d{2}_", "", stem)


def _job_exists(slug):
    with db._conn() as c:
        return c.execute("SELECT id FROM jobs WHERE slug=?", (slug,)).fetchone()


def migrate():
    db.init_db()
    if not CONFIG.exists():
        print("no examples/jobs/ dir; nothing to migrate")
        return

    for cfg_file in sorted(CONFIG.glob("*.json")):
        if cfg_file.name == "common_filters.json":
            continue
        cfg = json.loads(cfg_file.read_text())
        slug = _slug_from_config(cfg_file.stem)

        existing = _job_exists(slug)
        if existing:
            job_id = existing["id"]
            print(f"job '{slug}' exists (id={job_id}) — reusing")
        else:
            exp = cfg.get("experience_years", {}) or {}
            ov = cfg.get("override_common_filters", {}) or {}
            job_id = db.create_job({
                "title": cfg.get("job_title", slug),
                "slug": slug,
                "experience_min": exp.get("min", 0),
                "experience_max": exp.get("max", 100),
                "degree_rule": ov.get("degree") or cfg.get("degree", ""),
                "location_states": ov.get("location_eligible_states", []),
                "must_have": cfg.get("must_have", []),
                "nice_to_have": cfg.get("nice_to_have", []),
                "reject_if": cfg.get("reject_if", []),
            })
            print(f"created job '{slug}' (id={job_id}): {cfg.get('job_title')}")

        # import resumes for this slug
        role_dir = RESUMES / slug
        if not role_dir.exists():
            continue
        n_pdf = n_ext = n_dec = 0
        for date_dir in sorted(role_dir.iterdir()):
            if not date_dir.is_dir():
                continue
            for pdf in sorted(date_dir.glob("*.pdf")):
                app_id = db.add_application(job_id, pdf.stem, pdf_path=pdf)
                n_pdf += 1
                ext_file = date_dir / "extracted" / f"{pdf.stem}.json"
                if ext_file.exists():
                    db.save_extraction(app_id, json.loads(ext_file.read_text()))
                    n_ext += 1
                dec_file = date_dir / "decisions" / f"{pdf.stem}.json"
                if dec_file.exists():
                    db.save_decision(app_id, json.loads(dec_file.read_text()))
                    n_dec += 1
        if n_pdf:
            print(f"  imported {n_pdf} resumes ({n_ext} extracted, {n_dec} decided)")


if __name__ == "__main__":
    migrate()
    print("\nmigration complete.")
