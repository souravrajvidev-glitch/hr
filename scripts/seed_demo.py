#!/usr/bin/env python3
"""Seed a fresh OpenHire DB with generic demo jobs + synthetic candidates.

Usage:
  rm -f portal.db portal.db-*
  python3 scripts/seed_demo.py

Does NOT import real résumés. Safe for open-source demos.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db

DEMO_JOBS = [
    {
        "title": "Senior Full Stack Engineer",
        "slug": "senior_fullstack",
        "department": "Engineering",
        "grade": "L4",
        "location_city": "Remote",
        "location_states": [],
        "experience_min": 4,
        "experience_max": 10,
        "degree_rule": "Bachelor's in Computer Science or equivalent practical experience.",
        "must_have": [
            "React and Node.js (or equivalent modern full-stack stack)",
            "Relational or document databases",
            "Git and code review workflows",
            "REST or GraphQL API design",
        ],
        "nice_to_have": ["TypeScript", "Docker", "Cloud (AWS/GCP/Azure)", "Mentoring"],
        "reject_if": ["Less than 4 years relevant experience"],
        "target_hires": 2,
        "requirements": "Own features end-to-end across frontend and backend.",
        "job_description": "We are hiring a senior full-stack engineer to build product features with a small team.",
        "approval_status": "approved",
        "status": "open",
    },
    {
        "title": "Backend Engineer",
        "slug": "backend_engineer",
        "department": "Engineering",
        "grade": "L3",
        "location_city": "Remote",
        "location_states": [],
        "experience_min": 2,
        "experience_max": 6,
        "degree_rule": "Bachelor's in a technical field or equivalent experience.",
        "must_have": ["Python or Go", "SQL", "API design", "Automated testing"],
        "nice_to_have": ["Kafka or queues", "Kubernetes", "Observability"],
        "reject_if": [],
        "target_hires": 1,
        "requirements": "Build reliable services and APIs.",
        "job_description": "Backend engineer for core platform services.",
        "approval_status": "approved",
        "status": "open",
    },
    {
        "title": "Software Engineering Intern",
        "slug": "swe_intern",
        "department": "Engineering",
        "grade": "Intern",
        "location_city": "Remote",
        "location_states": [],
        "experience_min": 0,
        "experience_max": 1,
        "degree_rule": "Currently pursuing or recently completed a CS-related degree.",
        "must_have": ["One of: Python, JavaScript, Java, or C++", "Git basics"],
        "nice_to_have": ["Personal projects on GitHub", "Coursework in algorithms"],
        "reject_if": [],
        "target_hires": 2,
        "requirements": "3–6 month internship building real product features.",
        "job_description": "Internship for students or recent grads who want product engineering experience.",
        "approval_status": "approved",
        "status": "open",
    },
]

# Synthetic candidates — no real PII. Stages span the full pipeline.
DEMO_CANDIDATES = [
    # job slug, filename, name, email, stage, score, tier, extras
    ("senior_fullstack", "alex_rivera.pdf", "Alex Rivera", "alex.rivera@example.com",
     "Screened", 8.5, "Strong Shortlist", {"experience": 6.0, "location": "Austin, TX"}),
    ("senior_fullstack", "jordan_lee.pdf", "Jordan Lee", "jordan.lee@example.com",
     "Shortlisted", 7.0, "Shortlist", {"experience": 5.0, "location": "Remote"}),
    ("senior_fullstack", "sam_patel.pdf", "Sam Patel", "sam.patel@example.com",
     "Interview Scheduled", 7.5, "Shortlist",
     {"experience": 7.0, "location": "Toronto, ON", "interview_date": "2026-08-01", "interviewer": "Casey Morgan"}),
    ("senior_fullstack", "riley_chen.pdf", "Riley Chen", "riley.chen@example.com",
     "Offer", 9.0, "Strong Shortlist",
     {"experience": 8.0, "location": "Seattle, WA",
      "offer_amount": "165000", "offer_currency": "USD", "offer_start_date": "2026-09-01"}),
    ("backend_engineer", "morgan_diaz.pdf", "Morgan Diaz", "morgan.diaz@example.com",
     "Interviewed", 6.5, "Borderline",
     {"experience": 3.0, "location": "Chicago, IL", "interviewer": "Casey Morgan"}),
    ("backend_engineer", "taylor_nguyen.pdf", "Taylor Nguyen", "taylor.nguyen@example.com",
     "Rejected", 3.0, "Reject",
     {"experience": 1.5, "location": "Remote", "reject_reason": "Below experience range"}),
    ("swe_intern", "jamie_okafor.pdf", "Jamie Okafor", "jamie.okafor@example.com",
     "Hired", 8.0, "Strong Shortlist",
     {"experience": 0.5, "location": "Remote", "start_date": "2026-07-15"}),
    ("swe_intern", "casey_brooks.pdf", "Casey Brooks", "casey.brooks@example.com",
     "New", None, None, {"experience": None, "location": None}),
]


def _fake_extraction(name, email, experience, location):
    city, state = "", ""
    if location and "," in location:
        city, state = [p.strip() for p in location.split(",", 1)]
    elif location:
        city = location
    return {
        "name": name,
        "email": email,
        "phone": "",
        "location_city": city,
        "location_state": state,
        "linkedin": "",
        "github": "",
        "coding_profiles": [],
        "total_experience_years": experience,
        "education": [{"degree": "B.S.", "field": "Computer Science", "college": "Demo University",
                       "year_start": 2016, "year_end": 2020, "grade": ""}],
        "experience": [{
            "company": "Demo Corp", "role": "Software Engineer",
            "year_start": 2020, "year_end": None, "current": True,
            "tech_used": ["Python", "React"], "responsibilities": ["Built product features"],
            "achievements": [], "team_size": 5, "managed_people": False,
        }] if experience else [],
        "projects": [],
        "skills": ["Python", "JavaScript", "Git"],
        "certifications": [],
    }


def _fake_decision(score, tier):
    if score is None:
        return None
    return {
        "authenticity_flags": [],
        "hard_rules": {
            "location_eligible": True,
            "degree_accepted": True,
            "experience_in_range": True,
            "hard_reject_reasons": [],
        },
        "hard_reject": False,
        "skills_match": {
            "must_have_matched": ["Git"],
            "must_have_missing": [],
            "nice_to_have_found": [],
            "must_have_score": score,
        },
        "soft_signals": {
            "coding_activity": True,
            "college_tier": "solid",
            "dev_contributions": True,
            "managed_people": False,
            "soft_notes": "Demo candidate — synthetic data.",
        },
        "score": score,
        "tier": tier,
        "summary": f"Demo decision: {tier} ({score}/10).",
        "relocation_required": False,
    }


def seed():
    db.init_db()
    slug_to_id = {}
    for job in DEMO_JOBS:
        existing = None
        with db._conn() as c:
            row = c.execute("SELECT id FROM jobs WHERE slug=?", (job["slug"],)).fetchone()
            if row:
                existing = row["id"]
        if existing:
            print(f"job '{job['slug']}' already exists (id={existing}) — skipping create")
            slug_to_id[job["slug"]] = existing
        else:
            jid = db.create_job(job)
            slug_to_id[job["slug"]] = jid
            print(f"created job '{job['slug']}' (id={jid})")

    for slug, filename, name, email, stage, score, tier, extras in DEMO_CANDIDATES:
        job_id = slug_to_id[slug]
        app_id, created = db.add_application(job_id, filename, source="hr", name=name, email=email)
        if not created:
            print(f"  skip existing {filename}")
            continue
        exp = extras.get("experience")
        loc = extras.get("location")
        if stage != "New":
            ex = _fake_extraction(name, email, exp, loc)
            db.save_extraction(app_id, ex)
        if score is not None:
            dec = _fake_decision(score, tier)
            db.save_decision(app_id, dec, advance_stage=False)
        # Move to target stage + attach lifecycle fields
        note = "seed demo"
        kwargs = {
            "interview_date": extras.get("interview_date"),
            "interviewer": extras.get("interviewer"),
            "reject_reason": extras.get("reject_reason"),
            "offer_amount": extras.get("offer_amount"),
            "offer_currency": extras.get("offer_currency"),
            "offer_start_date": extras.get("offer_start_date"),
            "start_date": extras.get("start_date"),
        }
        # Filter Nones so we don't overwrite with None incorrectly for optional fields
        kwargs = {k: v for k, v in kwargs.items() if v is not None}
        if stage != "New":
            db.set_stage(app_id, stage, note=note, **kwargs)
        if stage == "Hired":
            db.mark_job_filled_if_complete(job_id)
        print(f"  + {name} → {stage} ({tier or '—'})")

    print("\nDemo seed complete. Start with ./start.sh")


if __name__ == "__main__":
    seed()
