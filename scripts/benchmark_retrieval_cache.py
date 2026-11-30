"""Measure cold vs warm retrieval latency for SouqSmart's query-embedding cache.

Run from the repository root after activating the project virtual environment:
    python scripts/benchmark_retrieval_cache.py
    python scripts/benchmark_retrieval_cache.py --query "Samsung Galaxy A17 4GB 128GB" --runs 7

This benchmarks retrieval only. It does not cache or benchmark live offer prices.
"""
from __future__ import annotations

import argparse
import statistics
import time

from souqsmart.retrieval import retriever


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--query",
        default="Samsung smartphone with 5G, 8GB RAM and 256GB storage",
        help="Exact query to repeat for cold/warm comparison.",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=5,
        help="Number of warm repeated retrieval runs (default: 5).",
    )
    args = parser.parse_args()

    if args.runs < 2:
        parser.error("--runs must be at least 2")

    # Start from a known cold-cache state for a reproducible measurement.
    retriever._cached_query_embedding.cache_clear()
    retriever._load_catalog_product_names.cache_clear()

    print("SouqSmart retrieval cache benchmark")
    print(f"Query: {args.query}")
    print(f"Warm runs: {args.runs}")
    print("=" * 52)

    start = time.perf_counter()
    cold_results = retriever.retrieve_products(query=args.query, top_k=5)
    cold_seconds = time.perf_counter() - start
    print(f"Cold retrieval: {cold_seconds:.3f} sec | {len(cold_results)} results")

    warm_times: list[float] = []
    for index in range(args.runs):
        start = time.perf_counter()
        results = retriever.retrieve_products(query=args.query, top_k=5)
        elapsed = time.perf_counter() - start
        warm_times.append(elapsed)
        print(f"Warm run {index + 1}: {elapsed:.3f} sec | {len(results)} results")

    warm_median = statistics.median(warm_times)
    improvement = (
        ((cold_seconds - warm_median) / cold_seconds) * 100
        if cold_seconds > 0
        else 0.0
    )
    speedup = cold_seconds / warm_median if warm_median > 0 else float("inf")
    cache_info = retriever._cached_query_embedding.cache_info()

    print("=" * 52)
    print(f"Warm median: {warm_median:.3f} sec")
    print(f"Latency reduction vs cold: {improvement:.1f}%")
    print(f"Cold/warm speed ratio: {speedup:.2f}x")
    print(
        "Embedding cache: "
        f"hits={cache_info.hits}, misses={cache_info.misses}, "
        f"size={cache_info.currsize}/{cache_info.maxsize}"
    )
    print("Note: cold includes first-time catalog-name loading and embedding;")
    print("      warm repeats still query ChromaDB. Live prices are not cached.")


if __name__ == "__main__":
    main()
