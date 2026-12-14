#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
echo "[render/build] cwd=$PWD commit=${RENDER_GIT_COMMIT:-local}"
stage="sync Python dependencies"
trap 'rc=$?; echo "[render/build] FAILED stage=$stage exit=$rc" >&2; exit "$rc"' ERR
uv sync --locked --no-dev
stage="install Screenward"
bash scripts/install-screenward.sh
stage="verify Screenward MCP"
uv run --no-sync python -m scripts.check_screenward
stage="build Expo web"
npx --yes pnpm@11.25.0 install --frozen-lockfile
npx --yes pnpm@11.25.0 run build:web
