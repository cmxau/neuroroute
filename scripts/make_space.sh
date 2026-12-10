#!/bin/bash
# Build a Hugging Face Space bundle (read-only demo, no API keys) from the committed tree.
# Usage: scripts/make_space.sh <output-dir>   then push that directory to the Space's git repo.
set -euo pipefail
OUT="${1:?output dir}"; rm -rf "$OUT"; mkdir -p "$OUT"
git archive HEAD | tar -x -C "$OUT"
{ printf -- '---\ntitle: NeuroRoute\nemoji: 🧭\ncolorFrom: blue\ncolorTo: gray\nsdk: docker\napp_port: 8000\npinned: false\nshort_description: Adaptive AI inference router, read-only demo\n---\n\n'; cat "$OUT/README.md"; } > "$OUT/README.tmp" && mv "$OUT/README.tmp" "$OUT/README.md"
sed -i.bak 's|^EXPOSE 8000|ENV NEUROROUTE_READ_ONLY=true NEUROROUTE_DB_PATH=/app/data/demo/traces.sqlite3\nEXPOSE 8000|' "$OUT/Dockerfile" && rm "$OUT/Dockerfile.bak"
echo "Space bundle in $OUT"
