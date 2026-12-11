#!/usr/bin/env bash
# One-time setup: create the git repo, commit, and (optionally) push to GitHub.
# Usage: scripts/init-repo.sh [git@github.com:YOU/odoo-sizer.git]
set -euo pipefail
cd "$(dirname "$0")/.."

[ -d .git ] || git init -b main
git add -A
git commit -m "Initial release of odoo-sizer" || echo "Nothing new to commit."

if [ "${1:-}" != "" ]; then
  git remote add origin "$1" 2>/dev/null || git remote set-url origin "$1"
  git push -u origin main
  echo "Pushed. To publish: set up PyPI trusted publishing (see README 'Releasing'), then:"
  echo "  git tag v0.1.0 && git push origin v0.1.0"
else
  echo "Repo ready. Add a remote with: scripts/init-repo.sh git@github.com:YOU/odoo-sizer.git"
fi
