#!/bin/bash
# Start the Planys Resume Screener dashboard
cd "$(dirname "$0")"

# Load env
if [ -f .env ]; then
  set -a; source .env; set +a
fi

# Proxy (VM only — uncomment if needed)
# export https_proxy=http://10.0.4.1:8080
# export http_proxy=http://10.0.4.1:8080

pip3 install -q -r requirements.txt 2>/dev/null
.venv/bin/python app.py 2>/dev/null || python3 app.py
