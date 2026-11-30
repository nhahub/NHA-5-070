# SouqSmart — Final Integrated Build

This package integrates the SouqSmart application, the existing RAG/recommendation pipeline, the commercial-isolation and multi-turn regression tests, and the independent merchant-page verification workflow.

## Commercial data policy

- Waffari is a discovery source only. A Waffari record is not a commercial offer merely because it has a recent timestamp or reports `available`.
- A commercial offer is eligible only after a direct product page provides structured Product/Offer evidence, matching product identity and specifications, EGP price, and explicit in-stock status.
- Aggregator URLs (`Waffari`, `PriceTeq`, `KolaSaar`) cannot produce `verified` status.
- If a page blocks access, has no structured offer data, has incomplete specifications, or cannot confirm availability, the offer remains pending/unverified.
- When a direct merchant page is verified, its observed price, stock status, and verification timestamp replace the discovery snapshot for recommendation eligibility. The original Waffari source remains identifiable in the audit.
- Existing catalog verification rules and freshness limits are unchanged.

## One-command final data evaluation

From the project root, with the project environment active:

```powershell
python scripts/evaluate_budget_recommendations.py
```

The evaluation now refreshes all identity-matched Waffari product URLs against merchant pages before loading the recommendation dataset. It writes:

- `data/processed/merchant_verification_audit.csv` — independent merchant evidence and reasons for pending/rejected offers.
- `outputs/final_budget_offer_diagnostics.csv` — row-level commercial eligibility diagnostics.
- `outputs/final_budget_evaluation.csv` — aggregate recommendation evaluation or `BLOCKED_NO_ELIGIBLE_DATA`.

To evaluate using the last saved merchant audit without making network requests:

```powershell
python scripts/evaluate_budget_recommendations.py --skip-merchant-refresh
```

## Run the application

Dashboard:

```powershell
streamlit run frontend/app.py
```

API:

```powershell
uvicorn souqsmart.api.main:app --app-dir src --reload
```

Set `GEMINI_API_KEY` in `.env` before using Gemini-powered features. `.env.example` is included; secrets are not included in this package.

## Tests

```powershell
pytest -q
```

The merchant verification tests use deterministic local HTML fixtures and do not require internet access. Full RAG/agent tests require the dependencies in `requirements.txt`.
