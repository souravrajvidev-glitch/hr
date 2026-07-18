#!/bin/bash
# Start the OpenHire dashboard (http://localhost:5001)
cd "$(dirname "$0")"

if [ -f .env ]; then
  set -a; source .env; set +a
fi

# Optional HTTP(S) proxy for restricted networks:
# export https_proxy=http://proxy.example.com:8080
# export http_proxy=http://proxy.example.com:8080

if [ -x .venv/bin/python ]; then
  .venv/bin/python app.py
else
  python3 app.py
fi
