#!/usr/bin/env python3
"""OpenHire — company-agnostic HR portal (jobs, applications, AI screening)."""

import os
import threading
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

from flask import Flask, abort, jsonify, render_template, request
from werkzeug.utils import secure_filename

import db
from extractor import extract_resume
from decider import decide_resume
from settings import load_org, reload_org, ORG_CONFIG_PATH
from secrets_store import load_secrets_into_environ, save_secrets, status_payload

load_secrets_into_environ()

app = Flask(__name__)
BASE = Path(__file__).parent
RESUMES = BASE / "resumes"
RESUMES.mkdir(exist_ok=True)
LOGS = BASE / "logs"
LOGS.mkdir(exist_ok=True)

db.init_db()


@app.context_processor
def inject_org():
    return {"org": load_org()}

job_logs = {}      # job_key -> list[str]
job_status = {}    # job_key -> "running" | "done" | "error" | "idle"


# ---------------------------------------------------------------- helpers

def _run_async(job_key, fn):
    """Run fn(log) in a daemon thread, capturing log lines + status."""
    if job_status.get(job_key) == "running":
        return False
    job_logs[job_key] = []
    job_status[job_key] = "running"

    def _worker():
        def log(msg):
            job_logs[job_key].append(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
        try:
            fn(log)
            job_status[job_key] = "done"
        except Exception as e:  # noqa: BLE001
            log(f"ERROR: {e}")
            job_status[job_key] = "error"

    threading.Thread(target=_worker, daemon=True).start()
    return True


def _extract_job(job_id, log):
    apps = [a for a in db.list_applications(job_id) if not a["extracted"]]
    log(f"{len(apps)} resume(s) to extract")
    for a in apps:
        if not a["pdf_path"] or not Path(a["pdf_path"]).exists():
            log(f"  ✗ {a['filename']}: PDF not found")
            continue
        try:
            ex = extract_resume(Path(a["pdf_path"]), log=log)
            db.save_extraction(a["id"], ex)
            log(f"  ✓ {ex.get('name') or a['filename']}")
        except Exception as e:  # noqa: BLE001
            log(f"  ✗ {a['filename']}: {e}")
    log("Extraction complete.")


def _decide_job(job_id, log):
    job = db.get_job(job_id)
    cfg = db.job_to_config(job)
    apps = [a for a in db.list_applications(job_id) if a["extracted"] and not a["decision"]]
    log(f"{len(apps)} resume(s) to screen for: {job['title']}")
    for a in apps:
        try:
            dec = decide_resume(a["extracted"], cfg, log=log)
            db.save_decision(a["id"], dec)
            log(f"  ✓ {a['name'] or a['filename']} → {dec.get('tier')} ({dec.get('score')}/10)")
        except Exception as e:  # noqa: BLE001
            log(f"  ✗ {a['filename']}: {e}")
    log("Screening complete.")


# ---------------------------------------------------------------- pages

@app.route("/")
def index():
    return render_template("dashboard.html")


# ---------------------------------------------------------------- public careers

@app.route("/careers")
def careers_page():
    return render_template("careers.html")


@app.route("/careers/<int:job_id>")
def career_job_page(job_id):
    job = db.get_public_job(job_id)
    if not job:
        abort(404)
    return render_template("career_job.html", job=job)


@app.route("/api/careers/jobs")
def api_careers_jobs():
    return jsonify(db.list_public_jobs(
        skill=request.args.get("skill", "").strip(),
        department=request.args.get("department", "").strip(),
        location=request.args.get("location", "").strip(),
        q=request.args.get("q", "").strip(),
    ))


@app.route("/api/careers/filters")
def api_careers_filters():
    return jsonify(db.public_job_filters())


@app.route("/api/careers/jobs/<int:job_id>")
def api_careers_job(job_id):
    job = db.get_public_job(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    return jsonify(job)


@app.route("/api/careers/jobs/<int:job_id>/apply", methods=["POST"])
def api_careers_apply(job_id):
    job = db.get_public_job(job_id)
    if not job:
        return jsonify({"error": "This position is no longer accepting applications."}), 404
    f = request.files.get("resume")
    if not f or not f.filename:
        return jsonify({"error": "Please upload your resume (PDF)."}), 400
    if not f.filename.lower().endswith(".pdf"):
        return jsonify({"error": "Only PDF resumes are accepted."}), 400
    name = (request.form.get("name") or "").strip() or None
    email = (request.form.get("email") or "").strip() or None
    safe = secure_filename(f.filename)
    stem = Path(safe).stem
    dest = RESUMES / job["slug"] / "careers" / datetime.now().strftime("%Y-%m-%d")
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / safe
    if path.exists():
        return jsonify({"error": "You have already applied with this file name. Rename and retry."}), 409
    f.save(str(path))
    app_id, created = db.add_application(
        job_id, stem, pdf_path=path, source="careers", name=name, email=email,
    )
    if not created:
        path.unlink(missing_ok=True)
        return jsonify({"error": "You have already applied for this position."}), 409
    return jsonify({"ok": True, "application_id": app_id, "message": "Application received. Our team will review your profile."})


# ---------------------------------------------------------------- employee referrals

@app.route("/refer")
def refer_page():
    return render_template("refer.html")


@app.route("/refer/track")
def refer_track_page():
    return render_template("refer_track.html")


@app.route("/refer/<int:job_id>")
def refer_job_page(job_id):
    job = db.get_public_job(job_id)
    if not job:
        abort(404)
    return render_template("refer_job.html", job=job)


@app.route("/api/refer/my")
def api_refer_my():
    email = request.args.get("email", "").strip()
    if not email or "@" not in email:
        return jsonify({"error": "Enter a valid work email."}), 400
    return jsonify(db.list_referrals_by_employee(email))


@app.route("/api/referrals")
def api_referrals():
    return jsonify(db.list_referrals())


@app.route("/api/refer/jobs/<int:job_id>", methods=["POST"])
def api_refer_submit(job_id):
    job = db.get_public_job(job_id)
    if not job:
        return jsonify({"error": "This position is no longer open for referrals."}), 404
    referrer_name = (request.form.get("referrer_name") or "").strip()
    referrer_email = (request.form.get("referrer_email") or "").strip().lower()
    candidate_name = (request.form.get("candidate_name") or "").strip()
    candidate_email = (request.form.get("candidate_email") or "").strip()
    relationship = (request.form.get("relationship") or "").strip()
    notes = (request.form.get("notes") or "").strip()
    if not referrer_name or not referrer_email:
        return jsonify({"error": "Your name and work email are required."}), 400
    if "@" not in referrer_email:
        return jsonify({"error": "Enter a valid work email."}), 400
    if not candidate_name:
        return jsonify({"error": "Candidate name is required."}), 400
    f = request.files.get("resume")
    if not f or not f.filename:
        return jsonify({"error": "Please upload the candidate's resume (PDF)."}), 400
    if not f.filename.lower().endswith(".pdf"):
        return jsonify({"error": "Only PDF resumes are accepted."}), 400
    safe = secure_filename(f.filename)
    stem = Path(safe).stem
    dest = RESUMES / job["slug"] / "referrals" / datetime.now().strftime("%Y-%m-%d")
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / safe
    if path.exists():
        return jsonify({"error": "This resume was already submitted. Rename the file and retry."}), 409
    f.save(str(path))
    app_id, created = db.add_application(
        job_id, stem, pdf_path=path, source="referral",
        name=candidate_name, email=candidate_email or None,
        referrer_name=referrer_name, referrer_email=referrer_email,
        referral_relationship=relationship, notes=notes,
    )
    if not created:
        path.unlink(missing_ok=True)
        return jsonify({"error": "This candidate was already referred for this position."}), 409
    return jsonify({
        "ok": True,
        "application_id": app_id,
        "message": "Referral submitted. HR will review the candidate and you can track status on the referrals page.",
    })


# ---------------------------------------------------------------- jobs

@app.route("/api/jobs", methods=["GET"])
def api_jobs():
    q = request.args.get("q", "").strip()
    return jsonify(db.list_jobs(q or None))


@app.route("/api/jobs", methods=["POST"])
def api_create_job():
    data = request.get_json(force=True) or {}
    if not data.get("title"):
        return jsonify({"error": "Job title is required"}), 400
    job_id = db.create_job(data)
    job = db.get_job(job_id)
    (RESUMES / job["slug"]).mkdir(parents=True, exist_ok=True)
    return jsonify(job)


@app.route("/api/jobs/<int:job_id>", methods=["GET"])
def api_job_detail(job_id):
    job = db.get_job(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    apps = db.list_applications(job_id)
    return jsonify({"job": job, "applications": apps, "counts": _tier_counts(apps),
                    "stages": db.STAGES})


@app.route("/api/jobs/<int:job_id>", methods=["PATCH"])
def api_update_job(job_id):
    if not db.get_job(job_id):
        return jsonify({"error": "not found"}), 404
    db.update_job(job_id, request.get_json(force=True) or {})
    return jsonify(db.get_job(job_id))


@app.route("/api/jobs/<int:job_id>", methods=["DELETE"])
def api_delete_job(job_id):
    db.delete_job(job_id)
    return jsonify({"ok": True})


@app.route("/api/overview")
def api_overview():
    return jsonify(db.overview_stats())


@app.route("/api/search")
def api_search():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return jsonify([])
    return jsonify(db.search_applications(q))


def _tier_counts(apps):
    counts = {"Strong Shortlist": 0, "Shortlist": 0, "Borderline": 0, "Reject": 0, "Pending": 0}
    for a in apps:
        t = a.get("tier")
        if t in counts:
            counts[t] += 1
        elif a.get("extracted"):
            counts["Pending"] += 1
    return counts


@app.route("/api/jobs/<int:job_id>/upload", methods=["POST"])
def api_upload(job_id):
    job = db.get_job(job_id)
    if not job:
        return jsonify({"error": "not found"}), 404
    files = request.files.getlist("files")
    if not files:
        return jsonify({"error": "no files"}), 400
    dest = RESUMES / job["slug"] / datetime.now().strftime("%Y-%m-%d")
    dest.mkdir(parents=True, exist_ok=True)
    added = 0
    for f in files:
        if not f.filename.lower().endswith(".pdf"):
            continue
        name = secure_filename(f.filename)
        path = dest / name
        f.save(str(path))
        db.add_application(job_id, Path(name).stem, pdf_path=path, source="hr")
        added += 1
    return jsonify({"added": added})


@app.route("/api/jobs/<int:job_id>/extract", methods=["POST"])
def api_extract(job_id):
    key = f"extract-{job_id}"
    if not _run_async(key, lambda log: _extract_job(job_id, log)):
        return jsonify({"error": "Already running"}), 409
    return jsonify({"job_id": key})


@app.route("/api/jobs/<int:job_id>/decide", methods=["POST"])
def api_decide(job_id):
    key = f"decide-{job_id}"
    if not _run_async(key, lambda log: _decide_job(job_id, log)):
        return jsonify({"error": "Already running"}), 409
    return jsonify({"job_id": key})


# ---------------------------------------------------------------- applications

@app.route("/api/application/<int:app_id>", methods=["GET"])
def api_application(app_id):
    a = db.get_application(app_id)
    if not a:
        return jsonify({"error": "not found"}), 404
    a["history"] = db.stage_history(app_id)
    return jsonify(a)


@app.route("/api/application/<int:app_id>/stage", methods=["POST"])
def api_set_stage(app_id):
    data = request.get_json(force=True) or {}
    to_stage = data.get("stage")
    try:
        db.set_stage(
            app_id, to_stage, note=data.get("note", ""),
            interview_date=data.get("interview_date"),
            interviewer=data.get("interviewer"),
            reject_reason=data.get("reject_reason"),
            offer_amount=data.get("offer_amount"),
            offer_currency=data.get("offer_currency"),
            offer_start_date=data.get("offer_start_date"),
            offer_notes=data.get("offer_notes"),
            start_date=data.get("start_date"),
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    app_row = db.get_application(app_id)
    if app_row and to_stage == "Hired":
        db.mark_job_filled_if_complete(app_row["job_id"])
    return jsonify(db.get_application(app_id))


@app.route("/api/application/<int:app_id>", methods=["PATCH"])
def api_update_application(app_id):
    data = request.get_json(force=True) or {}
    db.update_application(app_id, **data)
    return jsonify(db.get_application(app_id))


@app.route("/api/screening-questions")
def api_screening_questions():
    path = BASE / "config" / "screening_questions.json"
    if path.exists():
        import json as _json
        return jsonify(_json.loads(path.read_text()))
    return jsonify({"questions": []})


@app.route("/api/application/<int:app_id>", methods=["DELETE"])
def api_delete_application(app_id):
    db.delete_application(app_id)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- logs / status

@app.route("/api/logs/<path:job_key>")
def api_logs(job_key):
    offset = int(request.args.get("offset", 0))
    lines = job_logs.get(job_key, [])
    return jsonify({
        "lines": lines[offset:],
        "offset": len(lines),
        "status": job_status.get(job_key, "idle"),
    })


@app.route("/api/status")
def api_status():
    from llm_client import (configured_providers, PROVIDERS, EXTRACT_CHAIN,
                            DECIDE_CHAIN, _key_pool, RATE_LIMITS, DEFAULT_LIMIT)
    setup = status_payload()
    return jsonify({
        "ready": setup["ready"],
        "setup": setup,
        "extract": {"chain": [p.strip().lower() for p in EXTRACT_CHAIN],
                    "primary": (configured_providers("extract") or [None])[0]},
        "decide": {"chain": [p.strip().lower() for p in DECIDE_CHAIN],
                   "primary": (configured_providers("decide") or [None])[0]},
        "providers": {
            name: {
                "keys": len(_key_pool(name)),
                "extract_model": cfg["extract_model"],
                "decide_model": cfg["decide_model"],
                "extract_rpm_effective": RATE_LIMITS.get((name, cfg["extract_model"]), DEFAULT_LIMIT)[0] * max(1, len(_key_pool(name))),
            }
            for name, cfg in PROVIDERS.items()
        },
    })


@app.route("/api/setup", methods=["GET"])
def api_setup_get():
    org = load_org()
    return jsonify({
        "keys": status_payload(),
        "org": org,
        "ready": status_payload()["ready"],
    })


@app.route("/api/setup/keys", methods=["POST"])
def api_setup_keys():
    data = request.get_json(force=True) or {}
    # Accept either single key or comma pool per provider
    updates = {}
    mapping = {
        "groq": "GROQ_API_KEY",
        "cerebras": "CEREBRAS_API_KEY",
        "nvidia": "NVIDIA_API_KEY",
        "groq_keys": "GROQ_API_KEYS",
        "cerebras_keys": "CEREBRAS_API_KEYS",
        "nvidia_keys": "NVIDIA_API_KEYS",
    }
    for form_key, env_key in mapping.items():
        if form_key in data:
            updates[env_key] = data[form_key]
    # Also allow raw env names
    for k in ("GROQ_API_KEY", "GROQ_API_KEYS", "CEREBRAS_API_KEY", "CEREBRAS_API_KEYS",
              "NVIDIA_API_KEY", "NVIDIA_API_KEYS"):
        if k in data:
            updates[k] = data[k]
    result = save_secrets(updates)
    return jsonify({"ok": True, **result})


@app.route("/api/setup/org", methods=["POST"])
def api_setup_org():
    import json as _json
    data = request.get_json(force=True) or {}
    allowed = {
        "product_name", "org_name", "org_short_name", "logo_letter",
        "tagline", "careers_blurb", "support_email", "default_location_city",
    }
    current = load_org()
    for k in allowed:
        if k in data and data[k] is not None:
            current[k] = str(data[k]).strip()
    if current.get("org_short_name") and (
        "logo_letter" not in data or not str(data.get("logo_letter") or "").strip()
    ):
        current["logo_letter"] = current["org_short_name"].strip()[:1].upper()
    # Don't persist _comment-style noise
    ORG_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    ORG_CONFIG_PATH.write_text(_json.dumps(
        {k: current[k] for k in allowed if k in current}, indent=2
    ) + "\n")
    org = reload_org()
    return jsonify({"ok": True, "org": org})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=False)
