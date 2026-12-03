#!/bin/sh
set -eu
# A failed migration prevents the HTTP server from starting.
python -m alembic upgrade head
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
