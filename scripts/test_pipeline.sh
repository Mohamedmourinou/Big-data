#!/usr/bin/env bash
# Pipeline tests inside the Spark image, for machines without Java (CI runs them with uv + a JDK).
set -euo pipefail
cd "$(dirname "$0")/.."
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD":/app:ro -w /app \
  -v /etc/passwd:/etc/passwd:ro -v /etc/group:/etc/group:ro \
  --entrypoint bash apache/spark:4.1.4-java21-python3 -c '
    pip install -q --target /tmp/pylib pytest 2>/dev/null
    export PYTHONPATH=/tmp/pylib:/opt/spark/python:$(ls /opt/spark/python/lib/py4j-*.zip):pipeline:pipeline/tests
    python3 -m pytest -p no:cacheprovider -c /dev/null --rootdir /app pipeline/tests "$@"' -- "$@"
