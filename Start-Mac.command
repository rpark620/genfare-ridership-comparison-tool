#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  if command -v python3.12 >/dev/null; then python3.12 -m venv .venv; else python3 -m venv .venv; fi
fi
if [ ! -f .venv/ready ]; then
 .venv/bin/python -m pip install -r requirements.txt
 touch .venv/ready
fi
exec .venv/bin/python -m streamlit run app.py --server.address=127.0.0.1 --browser.serverAddress=localhost --server.headless=false
