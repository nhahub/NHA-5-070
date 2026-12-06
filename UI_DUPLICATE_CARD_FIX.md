# UI duplicate-card fix

- Groups repeated retailer search cards for the same product variant.
- Combines unique retailer discovery offers under the grouped card.
- Keeps color, RAM, storage, and network variants separate.
- Leaves offer verification status and pricing eligibility untouched.
- Includes deterministic unit tests in `tests/test_frontend_product_grouping.py`.

The uploaded archive's original `.env` and local virtual environments/caches were intentionally excluded. Copy `.env.example` to `.env` and supply your own Gemini API key.
