# Live Retailer Discovery & Comparison Fix

## Problems addressed

1. The bundled `integrations/egypt-price-scraper` source was already present in the project ZIP, but `setup_free_price_provider.sh` attempted to clone the repository into that non-empty directory because the ZIP does not include `.git`. Git rejects that operation, so the documented provider setup could fail before dependencies were installed.
2. `compare_products` treated a comparison containing any `LIVE-*` ID as an all-live comparison. If a customer selected one live discovery and one catalog product, the catalog ID was incorrectly looked up in the short-lived live registry and the comparison failed as if the discovery had expired.

## Changes

- Provider setup now uses the bundled scraper source when `src/cli.ts` and `package.json` are present.
- It uses `npm ci` when a lockfile exists, preserving reproducible dependency installation.
- It clones the scraper only when the bundled source is absent; it refuses to overwrite an incomplete, non-empty integration directory.
- Comparison now resolves `LIVE-*` discoveries and canonical catalog products independently, then returns rows in the exact order requested.
- Unverified discovery prices remain in `comparison_price`; the verified `price` field remains `None` for live discoveries. Catalog offer eligibility and value scoring remain unchanged.
- Added a regression test for mixed live-discovery/catalog comparison.

## Validation

- `python -m compileall -q src frontend scripts tests main.py waffari_normalizer.py`: PASS.
- Provider normalization tests plus live-only and mixed comparison regression tests: 6 passed.
- The broader search-tool tests could not be collected in this build environment because `google.genai` is not installed. Full-project validation must be rerun in the project's configured virtual environment.
- No live retailer search was run during this code validation; retailer access, current prices, stock, and checkout totals remain unverified.
