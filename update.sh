#!/usr/bin/env bash
# Regenerate the site from the log files; commit + push only if the output changed.
set -euo pipefail
cd "$(dirname "$0")"
python3 generate.py "$@"
git add -A site generate.py README.md update.sh .gitignore 2>/dev/null || true
if git diff --cached --quiet; then
  echo "No changes in site output; nothing to commit."
  exit 0
fi
git commit -q -m "Update site $(TZ=America/Chicago date '+%Y-%m-%d')"
git push -q origin main
echo "Pushed updated site."
