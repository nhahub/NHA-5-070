# SouqSmart Live Retailer Search Patch

## What changed

- Direct retailer discovery is now the primary search path whenever a non-empty query is supplied.
- Live discovery results are returned independently of the catalog and ChromaDB. Catalog/RAG remains a fallback when no usable retailer listings are returned.
- Each retailer listing receives a stable `LIVE-*` `product_id`; `canonical_product_id` remains optional for backward compatibility.
- RAM, storage and 4G/5G are parsed conservatively from retailer titles. If a user states a mandatory spec and the title does not confirm it, that listing is not treated as a match.
- Discovered prices remain separate from the verified `price` field. `price` remains `None`, `budget_compliance` remains `UNVERIFIED_DISCOVERY`, and the UI labels the retailer amount as unverified.
- Live retailer products can be compared using their `product_id` values. The comparison keeps the discovered price in `comparison_price`, not in the verified `price` field.
- Agent orchestration, shown-product deduplication and frontend feedback now accept `product_id` as well as legacy `canonical_product_id`.
- Added regression tests for catalog-independent live search, conservative spec filtering and live-listing comparison.

## Files to copy into the existing project

- `src/souqsmart/tools/search_tool.py`
- `src/souqsmart/tools/compare_tool.py`
- `src/souqsmart/data/discovery_registry.py` (new)
- `src/souqsmart/agent/shopping_agent.py`
- `src/souqsmart/agent/multi_agent.py`
- `frontend/app.py`
- `tests/test_search_tool.py`
- `tests/test_compare_tool.py`

## Important limitations

- Retailer discovery is not price verification. Confirm exact variant, seller, stock and checkout price on the retailer website.
- The current free provider may return retailer listings whose titles omit specifications. Such listings will not satisfy explicit RAM/storage/network constraints unless those details can be parsed from the title.
- Live comparison records are held in a short-lived in-process registry (30 minutes). Keep the API on one worker unless the registry is moved to shared storage.
- This patch does not bypass blocked retailer access (for example, a retailer that rejects the current IP).

## Validation performed in the build environment

- `python -m compileall -q src frontend tests` passed.
- Pytest collection could not run in this build environment because project dependencies `google-genai`, `chromadb` and `streamlit` are not installed here. Run the project's tests in its configured virtual environment after applying the patch.
