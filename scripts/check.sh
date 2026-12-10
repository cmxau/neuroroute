#!/usr/bin/env bash
# One command for everything that can be verified offline: backend tests, frontend typecheck, production build.
set -euo pipefail
cd "$(dirname "$0")/.."
(cd backend && PYTHONPATH=. .venv/bin/pytest -q -W ignore)
(cd frontend && npx tsc --noEmit && npm test --silent && npm run build >/dev/null && echo "frontend: typecheck + build OK")
