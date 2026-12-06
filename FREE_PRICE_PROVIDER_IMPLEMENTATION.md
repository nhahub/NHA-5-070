# Free price provider integration

## What changed

- Added `souqsmart.data.free_price_provider`, a local CLI adapter for the MIT-licensed `ahmedoshelmy/egypt-price-scraper` project.
- Added `scripts/setup_free_price_provider.sh` to clone/install the upstream project and run its own typecheck and offline test suite.
- Search and comparison tools attach direct-retailer discoveries under `market_price_discovery`.
- The adapter passes `--no-pricena`; aggregator-relayed offers are also filtered from the normalized output.
- Direct retailer discoveries remain `unverified_discovery`. They do not populate the verified `price` field, do not affect budget compliance or value scoring, and do not enter verified commercial comparison.
- A 15-minute in-process cache reduces repeated requests. No scheduled crawler or repeated background polling was added.

## Validation performed in this build environment

- Python syntax compilation passed for the changed modules.
- Four focused tests passed for direct listing normalization, aggregator exclusion, invalid price/URL exclusion, and CLI JSON extraction.
- Provider availability check correctly returned `provider_not_installed` because the external GitHub project could not be cloned from this build environment.
- Full project pytest collection remains blocked in this environment by missing `google-genai` and `chromadb`; no full-suite pass is claimed.
- No live retailer prices have been fetched or verified in this build environment.

## Install on the user's WSL machine

```bash
cd /path/to/SouqSmart
source ~/.venvs/souqsmart/bin/activate
bash scripts/setup_free_price_provider.sh
```

Then restart the API and Streamlit processes. The first live search will query the selected retailers. Review retailer terms and robots policies; do not bypass CAPTCHAs, login walls, or access restrictions. Stop on 403/429 or other access-denied responses.
