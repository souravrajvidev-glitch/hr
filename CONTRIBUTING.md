# Contributing to OpenHire

Thanks for helping make this useful for any HR team.

## Ground rules

- Keep the product **company-agnostic** — no hard-coded employer names, internal hosts, or secrets
- Prefer config (`config/org.json`, `common_filters.json`, env vars) over code for org-specific behavior
- Do not commit `.env`, `portal.db`, résumés, or API keys

## Dev setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
cp config/org.example.json config/org.json
./start.sh
```

## Pull requests

- Small, focused changes
- Match existing Python / template style
- Update README if you change setup or config shape

## Ideas welcome

Inbox/board triage UX, better analytics, rejection templates, HM dashboards, auth —
open an issue before a large redesign so we can align on scope.
