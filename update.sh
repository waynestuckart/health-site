#!/usr/bin/env bash
# Regenerate the site from the log files; commit + push only if the output changed.
set -euo pipefail
cd "$(dirname "$0")"
git config credential.helper >/dev/null || git config credential.helper "!gh auth git-credential"
python3 generate.py "$@"
# docs/ is a mirror of site/ so GitHub Pages (which only serves / or /docs) can preview it
rm -rf docs && mkdir docs && cp site/* docs/
git add -A site docs generate.py README.md update.sh .gitignore 2>/dev/null || true
if git diff --cached --quiet; then
  echo "No changes in site output; nothing to commit."
  exit 0
fi
git commit -q -m "Update site $(TZ=America/Chicago date '+%Y-%m-%d')"
git push -q origin main
echo "Pushed updated site."
