#!/usr/bin/env bash
# Sync site/ into the gh-pages worktree and push to GitHub Pages.
# Run after 'payments sync'. Usage: scripts/sync_ghpages.sh [worktree-dir]
set -e
WT="${1:-$HOME/venture-00-ghpages}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ -e "$WT/.git" ] || { echo "ERROR: gh-pages worktree not found at $WT"; exit 1; }
# Deploy gate: never push a site that fails the copy/consistency/policy suite.
# (1.6s, offline, uses temp dirs.) Escape hatch for genuine emergencies only:
# SKIP_TESTS=1 bash scripts/sync_ghpages.sh
if [ "${SKIP_TESTS:-0}" != "1" ]; then
  mkdir -p "$ROOT/payments/data"
  if ! (cd "$ROOT" && python3 tests/smoke_test.py >"$ROOT/payments/data/predeploy-test.log" 2>&1); then
    echo "ERROR: tests/smoke_test.py failed — not syncing gh-pages. Last lines:" >&2
    tail -n 6 "$ROOT/payments/data/predeploy-test.log" >&2
    exit 1
  fi
  echo "pre-deploy tests passed: $(tail -n 1 "$ROOT/payments/data/predeploy-test.log")"
fi
if command -v rsync >/dev/null; then
  rsync -a --delete --exclude .git --exclude .nojekyll "$ROOT/site/" "$WT/"
else
  find "$WT" -mindepth 1 -maxdepth 1 ! -name .git ! -name .nojekyll -exec rm -rf {} +
  cp -a "$ROOT/site/." "$WT/"
fi
touch "$WT/.nojekyll"
cd "$WT"
git add -A
if git diff --cached --quiet; then echo "gh-pages already up to date"; exit 0; fi
git commit -qm "sync: site data $(date -u '+%Y-%m-%dT%H:%M:%SZ')"
git push -q origin gh-pages
echo "gh-pages pushed."
