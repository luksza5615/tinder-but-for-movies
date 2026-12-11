#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
revision=ab6aaa05670b4edd8b4cfb9b6fc82470978d7323
runtime="$root/.cache/screenward"

node --version
npm --version
node -e 'const [major, minor] = process.versions.node.split(".").map(Number); if (major < 22 || (major === 22 && minor < 12)) throw Error("Screenward requires Node.js >=22.12.0")'

# Build in a fresh checkout so a warm cache or local source edits cannot change the result.
source_dir="$(mktemp -d)"
trap 'rm -rf -- "$source_dir"' EXIT
echo "Building Screenward at $revision"
git -C "$source_dir" init --quiet
git -C "$source_dir" fetch --quiet --depth=1 https://github.com/Laksh-star/screenward.git "$revision"
git -C "$source_dir" checkout --quiet --detach "$revision"
cd "$source_dir"
npm ci --include=dev --ignore-scripts --no-audit --no-fund
npm run build

# Install the same locked production dependencies as upstream's stdio container.
mkdir -p "$runtime"
cp docker/package.json docker/package-lock.json "$runtime/"
npm --prefix "$runtime" ci --omit=dev --ignore-scripts --no-audit --no-fund
cp -R dist "$runtime/"
echo "Installed Screenward at $runtime/dist/index.js"
