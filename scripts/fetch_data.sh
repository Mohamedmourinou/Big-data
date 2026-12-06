#!/usr/bin/env bash
# Downloads the Open Food Facts food export (7.8 GB, Parquet, 4.8 M products)
# and the category taxonomy (French names) into data/raw/. Safe to re-run: resumes.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/raw
curl -fL -C - --retry 3 -o data/raw/food.parquet \
  https://huggingface.co/datasets/openfoodfacts/product-database/resolve/main/food.parquet
curl -fL --retry 3 -o data/raw/categories.json \
  https://static.openfoodfacts.org/data/taxonomies/categories.json
ls -lh data/raw
