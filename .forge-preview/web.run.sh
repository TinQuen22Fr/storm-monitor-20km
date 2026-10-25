#!/usr/bin/env bash
set -euo pipefail
export HOST=0.0.0.0
export PORT=8091
cd frontend
exec npm run start -- --host 0.0.0.0 --port 8091 --strictPort
