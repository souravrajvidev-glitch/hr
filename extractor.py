#!/usr/bin/env python3
"""Phase 1 — PDF → structured JSON via Groq."""

import json
import re
import sys
from datetime import datetime
from pathlib import Path

import fitz  # pymupdf

from llm_client import extract_call, extract_json

PROMPTS = {
    "personal": """Extract personal/contact info from this resume text. Return JSON only:
{"name":"","email":"","phone":"","location_city":"","location_state":"","linkedin":"","github":"","coding_profiles":[]}
coding_profiles must be full URLs only (leetcode.com, hackerrank.com, codechef.com, etc). Use null for missing fields.""",

    "education": """Extract all education entries from this resume. Return JSON only:
{"education":[{"degree":"","field":"","college":"","year_start":null,"year_end":null,"grade":""}]}
Use integer years. Include all degrees.""",

    "experience": """Extract all work experience from this resume. Return JSON only:
{"experience":[{"company":"","role":"","year_start":null,"year_end":null,"current":false,"tech_used":[],"responsibilities":[],"achievements":[],"team_size":null,"managed_people":false}]}
year_end null if current job. Be thorough with responsibilities and tech_used.""",

    "projects": """Extract projects ONLY from a dedicated Projects section (not work experience). Return JSON only:
{"projects":[{"name":"","description":"","what_they_built":"","tech":[],"github":null,"live":null,"type":"personal"}]}
type is "personal" or "academic" or "work". Empty array if no projects section.""",

    "skills": """Extract all technical skills and certifications from this resume. Return JSON only:
{"skills":[],"certifications":[]}""",
}


def pdf_to_text(pdf_path):
    doc = fitz.open(pdf_path)
    text = "\n".join(page.get_text() for page in doc)
    doc.close()
    return text


def to_year(val):
    """Coerce a year to int. The model often returns strings ('2021', 'Present',
    'Jan 2021'); pull the first 4-digit year, else None."""
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val)
    if isinstance(val, str):
        m = re.search(r"(19|20)\d{2}", val)
        if m:
            return int(m.group())
    return None


def normalize_experience_years(experience):
    """Rewrite year_start/year_end to ints (or None) in place, so downstream
    arithmetic and comparisons never hit str vs int."""
    for job in experience:
        job["year_start"] = to_year(job.get("year_start"))
        job["year_end"] = to_year(job.get("year_end"))
    return experience


def calc_experience_years(experience):
    total = 0
    for job in experience:
        start = to_year(job.get("year_start"))
        if not start:
            continue
        end = to_year(job.get("year_end"))
        end_year = end if end else datetime.now().year
        total += max(0, end_year - start)
    return round(total, 1)


def clean_coding_profiles(profiles):
    if not profiles:
        return []
    return [p for p in profiles if isinstance(p, str) and ("." in p and p.startswith("http"))]


def clean_url(val):
    if val and isinstance(val, str) and "." in val:
        return val
    return None


def extract_resume(pdf_path, log=print):
    name = Path(pdf_path).stem
    log(f"  Extracting: {name}")
    text = pdf_to_text(pdf_path)

    result = {}
    for section, prompt in PROMPTS.items():
        log(f"    → {section}")
        messages = [
            {"role": "system", "content": "You extract structured data from resumes. Return valid JSON only."},
            {"role": "user", "content": f"{prompt}\n\n--- RESUME ---\n{text[:12000]}"},
        ]
        raw = extract_call(messages)
        data = extract_json(raw)
        result.update(data)

    result["coding_profiles"] = clean_coding_profiles(result.get("coding_profiles", []))
    result["linkedin"] = clean_url(result.get("linkedin"))
    result["github"] = clean_url(result.get("github"))
    normalize_experience_years(result.get("experience", []))
    result["total_experience_years"] = calc_experience_years(result.get("experience", []))

    return result


def run_batch(batch_dir, log=print):
    batch = Path(batch_dir)
    pdf_dir = batch
    out_dir = batch / "extracted"
    out_dir.mkdir(exist_ok=True)

    pdfs = sorted(pdf_dir.glob("*.pdf"))
    log(f"Found {len(pdfs)} PDFs in {batch}")

    for pdf in pdfs:
        out_file = out_dir / f"{pdf.stem}.json"
        if out_file.exists():
            log(f"  Skipping {pdf.stem} (already extracted)")
            continue
        try:
            data = extract_resume(pdf, log=log)
            out_file.write_text(json.dumps(data, indent=2))
            log(f"  ✓ {pdf.stem}")
        except Exception as e:
            log(f"  ✗ {pdf.stem}: {e}")

    log("Extraction complete.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 extractor.py <batch_dir>")
        sys.exit(1)
    run_batch(sys.argv[1])
