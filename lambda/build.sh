#!/usr/bin/env bash
# Build the detokenize Lambda package for the python3.12 x86_64 runtime (works from a Mac).
# boto3/botocore are NOT bundled: the Lambda runtime provides them.
set -euo pipefail
OUT=build/detokenize
rm -rf "$OUT" && mkdir -p "$OUT"
python -m pip install --quiet --target "$OUT" --platform manylinux2014_x86_64 --implementation cp \
  --python-version 3.12 --only-binary=:all: requests PyYAML
python -m pip install --quiet --target "$OUT" --upgrade --no-deps protegrity-ai-developer-python==1.2.2
cp lambda/detokenize/handler.py "$OUT/"
find "$OUT" -name "__pycache__" -type d -prune -exec rm -rf {} +
echo "built $OUT: $(find "$OUT" -type f | wc -l | tr -d ' ') files, $(du -sh "$OUT" | cut -f1)"
