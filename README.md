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

```bash
python scripts/evaluate_budget_recommendations.py
```

The evaluation now refreshes all identity-matched Waffari product URLs against merchant pages before loading the recommendation dataset. It writes:

- `data/processed/merchant_verification_audit.csv` — independent merchant evidence and reasons for pending/rejected offers.
- `outputs/final_budget_offer_diagnostics.csv` — row-level commercial eligibility diagnostics.
- `outputs/final_budget_evaluation.csv` — aggregate recommendation evaluation or `BLOCKED_NO_ELIGIBLE_DATA`.

To evaluate using the last saved merchant audit without making network requests:

```bash
python scripts/evaluate_budget_recommendations.py --skip-merchant-refresh
```

## Run the application

Run on Linux / WSL from the project root (Python 3.11+):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # then add GEMINI_API_KEY to .env
export PYTHONPATH="$PWD/src"
```

Start the API in terminal 1:

```bash
python -m uvicorn souqsmart.api.main:app --host 127.0.0.1 --port 8000
```

Start the dashboard in terminal 2:

```bash
source .venv/bin/activate
export PYTHONPATH="$PWD/src"
streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Open `http://localhost:8501` (dashboard) and `http://localhost:8000/docs` (API docs).

Set `GEMINI_API_KEY` in `.env` before using Gemini-powered features. `.env.example` is included; secrets are not included in this package.

## Tests

```bash
pytest -q
```

The merchant verification tests use deterministic local HTML fixtures and do not require internet access. Full RAG/agent tests require the dependencies in `requirements.txt`.

## Multi-agent architecture

The API now uses three isolated Gemini chats per active session:

- **Search Agent** — can call only `search_products`.
- **Comparison Agent** — can call only `compare_products`.
- **Supervisor Agent** — routes requests to a specialist and synthesizes the final response from exact tool outputs.

A compare request without previously selected products triggers a Search → Comparison sequence. Only canonical product IDs returned by the catalog search are passed to the comparison specialist.

See [MULTI_AGENT_ARCHITECTURE.md](MULTI_AGENT_ARCHITECTURE.md).

## User feedback

Each assistant response can receive `good`, `partial`, or `bad` feedback and a reason (`relevance`, `price_accuracy`, `comparison_quality`, or `other`). The default selected reason is relevance. Feedback is stored in SQLite at `data/feedback.sqlite3`, linked to session, request, specialist agent, and product IDs. The Analytics page reports ratings, reasons, agent breakdown, positive rate, and good-relevance rate.

Feedback is a user signal; it does not automatically retrain or change recommendation weights.

## Evaluation matrix

Run the judged retrieval evaluation:

```bash
python scripts/evaluation/run_evaluation_matrix.py
```

It reports Precision@K, Recall@K, HitRate@K, and MRR using `tests/rag_test_cases.json`. See [EVALUATION_MATRIX.md](EVALUATION_MATRIX.md) and `outputs/evaluation_matrix_template.csv` for the full objective and subjective evaluation framework.

## Docker deployment

1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`.
2. From the project root run:

```powershell
docker compose up --build
```

3. Open the Streamlit UI at `http://localhost:8501` and API docs at `http://localhost:8000/docs`.

The `data` directory is mounted persistently, including ChromaDB data and the feedback database. Never commit `.env` or include it in a project archive.

## Alternatives workflow fix (December 2026)

Alternative requests that also ask for comparison now run a fresh Search Agent pass first. Previously shown products are excluded from that discovery pass, and the Comparison Agent receives only the newly discovered canonical product IDs. If fewer than two new alternatives are found, the application returns the search result instead of calling the comparison tool with an invalid one-product list.

## Free Egyptian retailer price discovery (no paid API)

SouqSmart includes an optional adapter for the MIT-licensed
[egypt-price-scraper](https://github.com/ahmedoshelmy/egypt-price-scraper).
It searches public retailer listings and returns EGP price discoveries. It is
not a paid API and requires Node.js 20+, npm, and internet access on the machine
running SouqSmart.

### Install (Ubuntu / WSL)

```bash
bash scripts/setup_free_price_provider.sh
```

The setup script clones the upstream repository into
`integrations/egypt-price-scraper`, installs its dependencies, and runs its
typecheck and offline tests. The checkout is ignored by SouqSmart Git and is
not bundled in this ZIP; the setup script retrieves the upstream MIT project.

Optional `.env` settings:

```dotenv
SOUQSMART_PRICE_SHOPS=btech,noon,amazon,jumia,compumarts,dream2000,raya,raneen,hyperone,kimostore,elnekhely,elbadr,maximumhardware,egyptlaptop
SOUQSMART_PRICE_SCRAPER_DIR=
```

The adapter calls the CLI with `--json --no-pricena`, so aggregator-relayed
Pricena listings are excluded. A 15-minute in-process cache reduces repeated
requests. The provider is called once per product search, not in a crawl loop.

### Important price-truthfulness boundary

Results are attached to each product under `market_price_discovery`. They are
**unverified retailer-page discoveries**, separate from `price` and from the
verified catalog. They do not affect budget filtering, recommendation scoring,
or verified comparison calculations. Users should open the retailer URL and
confirm the exact variant, seller, stock, delivery fees, and checkout price.
Blocked/rate-limited sources are reported as unavailable; the scraper does not
bypass CAPTCHAs, authentication, or access controls. Review each retailer's
terms and robots policy and stop if a source denies access. Source availability
can change without notice.

### Troubleshooting

- `provider_not_installed`: run the setup script.
- `provider_error` / `provider_timeout`: inspect retailer access and network;
  blocked stores are not retried as if they were valid empty results.
- `no_direct_listings`: no direct retailer listing passed validation for the query.

## UI duplicate-card handling

Retailer discovery rows for the same product variant are grouped into one result card, with distinct retailer listings shown together. Different RAM/storage/network/color variants remain separate. This is a presentation-only change; search, ranking, commercial eligibility, and unverified-price labels are unchanged.
