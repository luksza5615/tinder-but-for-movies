#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
revision=ab6aaa05670b4edd8b4cfb9b6fc82470978d7323
runtime="$root/vendor/screenward"

step() {
    stage="$1"
    echo "[screenward/install] $stage"
}
trap 'rc=$?; echo "[screenward/install] FAILED stage=$stage line=$LINENO command=$BASH_COMMAND exit=$rc" >&2; exit "$rc"' ERR
step "check toolchain"
echo "[screenward/install] cwd=$PWD root=$root target=$runtime"
command -v node npm git
node --version
npm --version
git --version
node -e 'const [major, minor] = process.versions.node.split(".").map(Number); if (major < 22 || (major === 22 && minor < 12)) throw Error("Screenward requires Node.js >=22.12.0")'

# Build in a fresh checkout so a warm cache or local source edits cannot change the result.
step "fetch Screenward revision=$revision"
source_dir="$(mktemp -d)"
trap 'rm -rf -- "$source_dir"' EXIT
echo "[screenward/install] checkout=$source_dir"
git -C "$source_dir" init --quiet
git -C "$source_dir" fetch --quiet --depth=1 https://github.com/Laksh-star/screenward.git "$revision"
git -C "$source_dir" checkout --quiet --detach "$revision"
cd "$source_dir"
step "install build dependencies (npm ci)"
npm ci --include=dev --ignore-scripts --no-audit --no-fund
step "compile Screenward (npm run build)"
npm run build
test -s dist/index.js

# Install the same locked production dependencies as upstream's stdio container.
step "install production dependencies in $runtime"
mkdir -p "$runtime"
cp docker/package.json docker/package-lock.json "$runtime/"
npm --prefix "$runtime" ci --omit=dev --ignore-scripts --no-audit --no-fund
step "copy compiled server and verify entrypoint"
mkdir -p "$runtime/dist"
cp -R dist/. "$runtime/dist/"
test -s "$runtime/dist/index.js"
echo "[screenward/install] OK entrypoint=$runtime/dist/index.js"
