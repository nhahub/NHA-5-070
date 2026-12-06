# SouqSmart Evaluation Matrix

## Evaluation principles

The evaluation separates objective correctness from subjective user feedback. User ratings are not treated as ground truth. Search relevance uses the checked-in judged dataset; comparison correctness and commercial claims use deterministic regression tests; end-to-end behavior uses API integration tests.

## Run

```powershell
python scripts/evaluation/run_evaluation_matrix.py
pytest -q
```

The retrieval runner writes `outputs/evaluation_matrix_results.csv` and `outputs/evaluation_matrix_summary.json`. It reports Precision@K, Recall@K, HitRate@K and MRR per query. It requires the configured Gemini embedding API and existing Chroma vector store.

## Matrix

See `outputs/evaluation_matrix_template.csv` for the component-by-component metric definitions, target thresholds, evaluation methods, and automation status.

## Interpretation

- Never infer that a high feedback score proves price or specification correctness.
- Zero false price claims is a release gate, not an average score.
- Report latency separately for cold and warm retrieval; query-embedding cache timing is not full API response latency.
- Record dataset version, timestamp, and model version with each formal evaluation run.
