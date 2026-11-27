#!/usr/bin/env sh
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt; }
. .venv/bin/activate 2>/dev/null || . .venv/Scripts/activate
python -m jobpilot
