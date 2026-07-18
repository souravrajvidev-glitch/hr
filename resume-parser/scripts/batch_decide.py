#!/usr/bin/env python3
"""Run decider on all extracted JSONs in a batch folder."""

import json
import sys
from pathlib import Path

# Allow running from resume-parser/scripts/ — put the project root on the path
# so the sibling core modules (decider, db, llm_client) import cleanly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decider import decide_resume


def run_batch(batch_dir, role_config_path, log=print):
    batch = Path(batch_dir)
    extracted_dir = batch / "extracted"
    decisions_dir = batch / "decisions"
    decisions_dir.mkdir(exist_ok=True)

    role_config = json.loads(Path(role_config_path).read_text())
    jsons = sorted(extracted_dir.glob("*.json"))
    log(f"Found {len(jsons)} extracted resumes")

    for jf in jsons:
        out_file = decisions_dir / jf.name
        if out_file.exists():
            log(f"  Skipping {jf.stem} (already decided)")
            continue
        try:
            resume = json.loads(jf.read_text())
            decision = decide_resume(resume, role_config, log=log)
            out_file.write_text(json.dumps(decision, indent=2))
            log(f"  ✓ {jf.stem} → {decision.get('tier')} ({decision.get('score')}/10)")
        except Exception as e:
            log(f"  ✗ {jf.stem}: {e}")

    log("Decision complete.")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 batch_decide.py <batch_dir> <role_config.json>")
        sys.exit(1)
    run_batch(sys.argv[1], sys.argv[2])
