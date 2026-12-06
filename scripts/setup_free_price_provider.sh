#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="$ROOT/integrations/egypt-price-scraper"

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Node.js 20+ and npm are required. Install Node.js, then rerun this script."
  exit 1
fi

if [ ! -d "$TARGET/.git" ]; then
  mkdir -p "$(dirname "$TARGET")"
  git clone --depth 1 https://github.com/ahmedoshelmy/egypt-price-scraper.git "$TARGET"
else
  echo "Scraper repository already exists: $TARGET"
fi

cd "$TARGET"
npm install
npm run typecheck
npm test

echo "Free price provider installed. SouqSmart will call the local CLI with --no-pricena."
echo "Review each retailer's terms and stop if access is denied or rate-limited."
