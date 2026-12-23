#!/usr/bin/env bash
set -euo pipefail
export PATH="$HOME/.bun/bin:$HOME/.local/bin:$PATH"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

trap 'kill 0 2>/dev/null || true' EXIT

echo "Starting API server on http://127.0.0.1:8000 ..."
uv run uvicorn scanner.server:app --host 127.0.0.1 --port 8000 &

echo "Starting shadcn/ui frontend on http://127.0.0.1:5173 ..."
(cd apps/web-shadcn && bun run dev -- --host 127.0.0.1 --port 5173) &

wait
