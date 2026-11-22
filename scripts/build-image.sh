#!/usr/bin/env bash
# Build the linux/amd64 image (Synology DS220+) and export it for Container Manager import.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dist
docker buildx build --platform linux/amd64 -t invstr:latest --load .
docker save invstr:latest | gzip > dist/invstr-image.tar.gz
echo "wrote dist/invstr-image.tar.gz"
