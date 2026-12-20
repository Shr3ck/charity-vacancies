#!/usr/bin/env bash
# Run the scraper, then push today's results to GitHub.
set -euo pipefail
cd "$(dirname "$0")"

./venv/bin/python scraper.py

git add output/
git diff --cached --quiet || git commit -m "Scrape $(date +%F)"
git push
