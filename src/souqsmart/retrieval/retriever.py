
from functools import lru_cache

from google.genai import types

from souqsmart.retrieval.vector_store import (
    collection,
    gemini_client,
    EMBEDDING_MODEL,
    EMBEDDING_DIMENSIONS,
)


def _normalize_product_name(value: str) -> str:
    """Normalize product names for conservative exact-name detection."""
    import re

    value = str(value or "").lower()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


@lru_cache(maxsize=1)
def _load_catalog_product_names() -> tuple[str, ...] | None:
    """Load catalog names once per process; the vector index is static at runtime."""
    try:
        catalog = collection.get(include=["metadatas"])
    except Exception:
        return None

    if not isinstance(catalog, dict):
        return None

    metadatas = catalog.get("metadatas")
    if not isinstance(metadatas, list):
        return None

    names = {
        str(metadata.get("name", "")).strip()
        for metadata in metadatas
        if isinstance(metadata, dict) and metadata.get("name")
    }
    return tuple(sorted(names))


def _infer_exact_product_name(query: str) -> str | None:
    """Infer an exact catalog product name from cached vector metadata."""
    query_normalized = _normalize_product_name(query)
    if not query_normalized:
        return None

    names = _load_catalog_product_names()
    if names is None:
        return None

    matches = [
        name for name in names
        if _normalize_product_name(name)
        and _normalize_product_name(name) in query_normalized
    ]

    # No exact catalog-name match is normal for descriptive/semantic queries.
    # In that case, keep retrieval semantic instead of indexing an empty list.
    if not matches:
        return None

    # Prefer the most specific/longest exact catalog name.
    matches.sort(
        key=lambda name: len(_normalize_product_name(name)),
        reverse=True,
    )

    return matches[0]


@lru_cache(maxsize=256)
def _cached_query_embedding(normalized_query: str) -> tuple[float, ...]:
    """Cache query vectors only; live offer prices are never cached here."""
    response = gemini_client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=normalized_query,
        config=types.EmbedContentConfig(
            task_type="RETRIEVAL_QUERY",
            output_dimensionality=EMBEDDING_DIMENSIONS,
        ),
    )

    if not response.embeddings:
        raise RuntimeError("Query embedding was not generated.")

    vector = response.embeddings[0].values
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise ValueError("Unexpected query embedding dimensions.")

    return tuple(vector)


def embed_query(query: str) -> list[float]:
    """Convert a user query into a cached retrieval embedding."""
    if not query or not query.strip():
        raise ValueError("Query cannot be empty.")

    normalized_query = " ".join(query.split())
    return list(_cached_query_embedding(normalized_query))


def retrieve_products(
    query: str,
    top_k: int = 5,
    brand: str | None = None,
    model: str | None = None,
    category: str | None = None,
    network: str | None = None,
    min_ram_gb: float | None = None,
    exact_ram_gb: float | None = None,
    min_storage_gb: float | None = None,
    exact_storage_gb: float | None = None,
    min_price_egp: float | None = None,
    max_price_egp: float | None = None,
) -> list[dict]:
    """
    Retrieve semantically relevant products from ChromaDB.

    Supports metadata filtering by:
    - Brand
    - Exact product model/name
    - Category
    - Network (exact match: 4G or 5G)
    - Minimum RAM
    - Exact RAM
    - Minimum storage
    - Exact storage
    - Minimum price
    - Maximum price

    Price filters use verified price metadata only.
    Final price validation must be performed against
    the structured product catalog.
    """

    if not query or not query.strip():
        raise ValueError("Query cannot be empty.")

    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
        raise ValueError("top_k must be a positive integer.")

    # Normalize text filters
    if brand is not None:
        brand = brand.strip()
        if not brand:
            raise ValueError("Brand cannot be empty.")

    if model is not None:
        model = model.strip()
        if not model:
            raise ValueError("Model cannot be empty.")

    if category is not None:
        category = category.strip()
        if not category:
            raise ValueError("Category cannot be empty.")

    # Normalize and validate network
    if network is not None:
        network = network.strip().upper()

        if network not in {"4G", "5G"}:
            raise ValueError("Network must be either '4G' or '5G'.")

    # Validate RAM filters
    if min_ram_gb is not None and min_ram_gb < 0:
        raise ValueError("Minimum RAM cannot be negative.")

    if exact_ram_gb is not None and exact_ram_gb <= 0:
        raise ValueError("Exact RAM must be greater than zero.")

    if (
        min_ram_gb is not None
        and exact_ram_gb is not None
        and min_ram_gb > exact_ram_gb
    ):
        raise ValueError("Minimum RAM cannot exceed exact RAM.")

    # Validate storage filters
    if min_storage_gb is not None and min_storage_gb < 0:
        raise ValueError("Minimum storage cannot be negative.")

    if exact_storage_gb is not None and exact_storage_gb <= 0:
        raise ValueError("Exact storage must be greater than zero.")

    if (
        min_storage_gb is not None
        and exact_storage_gb is not None
        and min_storage_gb > exact_storage_gb
    ):
        raise ValueError("Minimum storage cannot exceed exact storage.")

    # Validate price filters
    if min_price_egp is not None and min_price_egp < 0:
        raise ValueError("Minimum price cannot be negative.")

    if max_price_egp is not None and max_price_egp <= 0:
        raise ValueError("Maximum price must be greater than zero.")

    if (
        min_price_egp is not None
        and max_price_egp is not None
        and min_price_egp > max_price_egp
    ):
        raise ValueError("Minimum price cannot exceed maximum price.")

    # Check vector store
    total_documents = collection.count()

    if total_documents == 0:
        return []

    # Generate query embedding
    query_vector = embed_query(query)

    # Build metadata filters
    conditions = []

    if brand is not None:
        conditions.append({
            "brand": {"$eq": brand}
        })

    # Explicit model takes precedence.
    # Otherwise, infer an exact product name when possible.
    exact_product_name = model or _infer_exact_product_name(query)

    if exact_product_name is not None:
        conditions.append({
            "name": {"$eq": exact_product_name}
        })

    if category is not None:
        conditions.append({
            "category": {"$eq": category}
        })

    if network is not None:
        conditions.append({
            "network": {"$eq": network}
        })

    if min_ram_gb is not None:
        conditions.append({
            "ram_gb": {"$gte": min_ram_gb}
        })

    if exact_ram_gb is not None:
        conditions.append({
            "ram_gb": {"$eq": exact_ram_gb}
        })

    if min_storage_gb is not None:
        conditions.append({
            "storage_gb": {"$gte": min_storage_gb}
        })

    if exact_storage_gb is not None:
        conditions.append({
            "storage_gb": {"$eq": exact_storage_gb}
        })

    if min_price_egp is not None:
        conditions.append({
            "max_verified_price_egp": {
                "$gte": min_price_egp
            }
        })

    if max_price_egp is not None:
        conditions.append({
            "min_verified_price_egp": {
                "$lte": max_price_egp
            }
        })

    # Combine metadata conditions
    where = None

    if len(conditions) == 1:
        where = conditions[0]

    elif len(conditions) > 1:
        where = {
            "$and": conditions
        }

    # Query ChromaDB
    results = collection.query(
        query_embeddings=[query_vector],
        n_results=min(top_k, total_documents),
        where=where,
        include=[
            "documents",
            "metadatas",
            "distances",
        ],
    )

    retrieved = []

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    distances = results.get("distances", [[]])[0]

    for document, metadata, distance in zip(
        documents,
        metadatas,
        distances,
    ):
        retrieved.append({
            "text": document,
            "metadata": metadata,
            "distance": distance,
        })

    return retrieved


def main():
    query = (
        "I need a Samsung smartphone with 5G, "
        "8GB RAM and 256GB storage."
    )

    results = retrieve_products(
        query=query,
        top_k=10,
        brand="Samsung",
        network="5G",
        exact_ram_gb=8,
        exact_storage_gb=256,
    )

    print(f"Query: {query}")
    print(f"Retrieved products: {len(results)}")

    for index, item in enumerate(results, start=1):
        metadata = item["metadata"]

        print(f"\nResult {index}")
        print(f"Product: {metadata['name']}")
        print(f"Brand: {metadata['brand']}")
        print(f"RAM: {metadata.get('ram_gb', 'Unknown')} GB")
        print(f"Storage: {metadata.get('storage_gb', 'Unknown')} GB")
        print(f"Network: {metadata.get('network', 'Unknown')}")
        print(
            "Verified minimum price: "
            f"{metadata.get('min_verified_price_egp', 'Not available')}"
        )
        print(f"Distance: {item['distance']:.4f}")


if __name__ == "__main__":
    main()
