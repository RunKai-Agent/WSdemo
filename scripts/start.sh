#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if lsof -nP -iTCP:8765 -sTCP:LISTEN >/dev/null 2>&1; then
  printf '%s\n' '端口 8765 已被占用，请先确认并关闭该服务。' >&2
  exit 1
fi
exec .venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8765
