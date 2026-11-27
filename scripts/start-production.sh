#!/bin/sh
set -eu
export PRAKRIYA_DATA_DIR="${PRAKRIYA_DATA_DIR:-/var/lib/prakriya}"
if [ "$(id -u)" -eq 0 ]; then
  install -d -m 750 -o 10001 -g 10001 "$PRAKRIYA_DATA_DIR"
  exec gosu 10001:10001 "$0"
fi
exec python -m uvicorn prakriya.api.production:create_production_app --factory \
  --host 0.0.0.0 --port "${PORT:-8080}" --workers 1 --no-proxy-headers \
  --limit-concurrency 32 --timeout-graceful-shutdown 25
