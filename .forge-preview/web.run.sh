#!/usr/bin/env bash
set -euo pipefail
export PYTHONUNBUFFERED=1
export HOST=0.0.0.0
export PORT=8096
cd frontend
exec npm run start -- --host 0.0.0.0 --port 8096 --strictPort
