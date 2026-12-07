#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="$ROOT/integrations/egypt-price-scraper"

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Node.js 20+ and npm are required. Install Node.js, then rerun this script."
  exit 1
fi

# The scraper source is included in the SouqSmart ZIP. Prefer that bundled
# copy; cloning into the already-populated directory would fail because Git
# refuses to clone into a non-empty destination without .git metadata.
if [ ! -f "$TARGET/src/cli.ts" ] || [ ! -f "$TARGET/package.json" ]; then
  if [ -e "$TARGET" ] && [ "$(find "$TARGET" -mindepth 1 -maxdepth 1 2>/dev/null | wc -l)" -gt 0 ]; then
    echo "Scraper source is incomplete in $TARGET; refusing to overwrite existing files." >&2
    exit 1
  fi
  mkdir -p "$(dirname "$TARGET")"
  git clone --depth 1 https://github.com/ahmedoshelmy/egypt-price-scraper.git "$TARGET"
else
  echo "Using bundled scraper source: $TARGET"
fi

cd "$TARGET"
if [ -f package-lock.json ]; then
  npm ci
else
  npm install
fi
npm run typecheck
npm test

echo "Free price provider installed. SouqSmart will call the local CLI with --no-pricena."
echo "Review each retailer's terms and stop if access is denied or rate-limited."
