#!/usr/bin/env python3
"""Phase 2 — extracted JSON → hire/reject decision via Groq."""

import json
from difflib import SequenceMatcher
from pathlib import Path

from llm_client import decide_call, extract_json

COMMON_FILTERS_PATH = Path(__file__).parent / "config" / "common_filters.json"


def load_common_filters():
    if COMMON_FILTERS_PATH.exists():
        return json.loads(COMMON_FILTERS_PATH.read_text())
    return {}


def check_authenticity(resume):
    flags = []
    experience = resume.get("experience", [])
    skills = [s.lower() for s in resume.get("skills", [])]

    # Copy-paste detection across jobs
    for i, job_a in enumerate(experience):
        resp_a = " ".join(job_a.get("responsibilities", []))
        for j, job_b in enumerate(experience):
            if i >= j:
                continue
            resp_b = " ".join(job_b.get("responsibilities", []))
            if resp_a and resp_b:
                ratio = SequenceMatcher(None, resp_a.lower(), resp_b.lower()).ratio()
                if ratio > 0.75:
                    flags.append(f"Copy-paste responsibilities between {job_a.get('company')} and {job_b.get('company')}")

    # Date overlap
    for i, job_a in enumerate(experience):
        for j, job_b in enumerate(experience):
            if i >= j:
                continue
            a_start, a_end = job_a.get("year_start"), job_a.get("year_end") or 2026
            b_start, b_end = job_b.get("year_start"), job_b.get("year_end") or 2026
            if a_start and b_start and a_start <= b_end and b_start <= a_end:
                flags.append(f"Overlapping dates: {job_a.get('company')} & {job_b.get('company')}")

    # Ghost skills
    all_tech = set()
    for job in experience:
        for t in job.get("tech_used", []):
            all_tech.add(t.lower())
    for skill in skills:
        if skill and skill not in all_tech and len(skill) > 2:
            # Only flag if skill looks technical and never mentioned in jobs
            if not any(skill in t or t in skill for t in all_tech):
                flags.append(f"Ghost skill: '{skill}' not found in any job's tech_used")

    return flags


def enforce_hard_reject(hard_rules):
    """Hard reject enforced in code — model's hard_reject field is NOT trusted."""
    return (
        not hard_rules.get("location_eligible", True)
        or not hard_rules.get("degree_accepted", True)
        or not hard_rules.get("experience_in_range", True)
    )


def assign_tier(score, hard_reject):
    if hard_reject:
        return "Reject"
    if score >= 8:
        return "Strong Shortlist"
    if score >= 6:
        return "Shortlist"
    if score >= 4:
        return "Borderline"
    return "Reject"


def decide_resume(resume, role_config, log=print):
    common = load_common_filters()
    overrides = role_config.get("override_common_filters", {})
    eligible_states = overrides.get("location_eligible_states", common.get("location_eligible_states", []))

    auth_flags = check_authenticity(resume)
    name = resume.get("name", "Unknown")
    log(f"  Deciding: {name}")

    # Step 1 — Hard rules
    # Empty eligible_states = no geographic hard-filter (any location OK).
    location_rule = (
        f"ELIGIBLE STATES (must match one): {eligible_states}"
        if eligible_states
        else "ELIGIBLE STATES: none configured — treat location_eligible as true always"
    )
    hard_prompt = f"""Evaluate hard eligibility rules for this candidate against the role.

ROLE: {role_config.get('job_title')}
DEGREE RULE: {role_config.get('degree')}
EXPERIENCE RANGE: {role_config.get('experience_years', {})} years
{location_rule}

CANDIDATE:
- Location: {resume.get('location_city')}, {resume.get('location_state')}
- Education: {json.dumps(resume.get('education', []))}
- Total experience (code-calculated): {resume.get('total_experience_years')} years

Return JSON only:
{{"location_eligible":true,"degree_accepted":true,"experience_in_range":true,"hard_reject_reasons":[]}}"""

    hard_raw = decide_call([
        {"role": "system", "content": "You evaluate hiring eligibility. Return valid JSON only."},
        {"role": "user", "content": hard_prompt},
    ])
    hard_rules = extract_json(hard_raw)
    if not eligible_states:
        hard_rules["location_eligible"] = True
        reasons = hard_rules.get("hard_reject_reasons") or []
        hard_rules["hard_reject_reasons"] = [
            r for r in reasons if "location" not in str(r).lower()
        ]
    hard_reject = enforce_hard_reject(hard_rules)

    decision = {
        "authenticity_flags": auth_flags,
        "hard_rules": hard_rules,
        "hard_reject": hard_reject,
    }

    if hard_reject:
        decision.update({
            "skills_match": None,
            "soft_signals": None,
            "score": 0,
            "tier": "Reject",
            "relocation_required": False,
            "summary": f"Hard reject: {', '.join(hard_rules.get('hard_reject_reasons', ['eligibility failed']))}",
        })
        return decision

    # Step 2 — Skills match
    skills_prompt = f"""Match candidate skills against role requirements.

MUST HAVE: {role_config.get('must_have', [])}
NICE TO HAVE: {role_config.get('nice_to_have', [])}

CANDIDATE SKILLS: {resume.get('skills', [])}
CANDIDATE EXPERIENCE: {json.dumps(resume.get('experience', []), indent=2)}
CANDIDATE PROJECTS: {json.dumps(resume.get('projects', []), indent=2)}

Return JSON only:
{{"must_have_matched":[],"must_have_missing":[],"must_have_score":0,"nice_to_have_found":[]}}
must_have_score is 0-10."""

    skills_raw = decide_call([
        {"role": "system", "content": "You evaluate skill match for hiring. Return valid JSON only."},
        {"role": "user", "content": skills_prompt},
    ])
    skills_match = extract_json(skills_raw)
    decision["skills_match"] = skills_match

    # Step 3 — Soft signals
    soft_prompt = f"""Evaluate soft signals for this candidate.

COLLEGE TIER PREFERENCE: {common.get('college_tier_preference', '')}
CODING ACTIVITY REQUIRED: {common.get('coding_activity_required', False)}

CANDIDATE:
- Education: {json.dumps(resume.get('education', []))}
- GitHub: {resume.get('github')}
- Coding profiles: {resume.get('coding_profiles', [])}
- LinkedIn: {resume.get('linkedin')}
- Managed people: {any(j.get('managed_people') for j in resume.get('experience', []))}
- Projects: {len(resume.get('projects', []))}

Return JSON only:
{{"coding_activity":true,"college_tier":"tier2","dev_contributions":false,"managed_people":false,"soft_notes":""}}"""

    soft_raw = decide_call([
        {"role": "system", "content": "You evaluate soft hiring signals. Return valid JSON only."},
        {"role": "user", "content": soft_prompt},
    ])
    soft_signals = extract_json(soft_raw)
    decision["soft_signals"] = soft_signals

    # Step 4 — Final decision
    final_prompt = f"""Make final hiring decision.

ROLE: {role_config.get('job_title')}
REJECT IF: {role_config.get('reject_if', [])}
SKILLS MATCH: {json.dumps(skills_match)}
SOFT SIGNALS: {json.dumps(soft_signals)}
AUTHENTICITY FLAGS: {auth_flags}
CANDIDATE LOCATION: {resume.get('location_city')}, {resume.get('location_state')}
ELIGIBLE STATES: {eligible_states}

Return JSON only:
{{"score":0,"relocation_required":false,"summary":""}}
score is 0-10 overall. relocation_required=true if candidate is outside eligible states but otherwise good."""

    final_raw = decide_call([
        {"role": "system", "content": "You make final hiring decisions. Return valid JSON only."},
        {"role": "user", "content": final_prompt},
    ])
    final = extract_json(final_raw)

    score = final.get("score", 0)
    decision["score"] = score
    decision["tier"] = assign_tier(score, hard_reject)
    decision["relocation_required"] = final.get("relocation_required", False)
    decision["summary"] = final.get("summary", "")

    return decision
