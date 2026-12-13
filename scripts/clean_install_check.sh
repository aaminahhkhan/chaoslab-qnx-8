#!/usr/bin/env bash
# Prove a fresh machine can reach the host suite: clone into an empty folder, run preflight, run the tests.
# Usage: scripts/clean_install_check.sh [REPO_URL_OR_PATH]   (default: this repository)
set -euo pipefail
src=${1:-$(cd "$(dirname "$0")/.." && pwd)}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git clone --quiet "$src" "$work/clone"
cd "$work/clone"
python3 host/preflight.py || echo "preflight reported missing items (the host suite needs only Python)"
cd host && python3 -m unittest discover -s tests 2>&1 | grep -E "^(Ran|OK|FAILED)"
