
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from souqsmart.retrieval import retriever


@pytest.fixture(autouse=True)
def clear_retriever_caches():
    retriever._cached_query_embedding.cache_clear()
    retriever._load_catalog_product_names.cache_clear()
    yield
    retriever._cached_query_embedding.cache_clear()
    retriever._load_catalog_product_names.cache_clear()


@pytest.fixture
def mock_collection(monkeypatch):
    collection = Mock()

    collection.count.return_value = 3

    collection.query.return_value = {
        "documents": [
            [
                "Samsung Galaxy A17",
                "Samsung Galaxy A37",
            ]
        ],
        "metadatas": [
            [
                {"name": "Samsung Galaxy A17", "ram_gb": 8},
                {"name": "Samsung Galaxy A37", "ram_gb": 12},
            ]
        ],
        "distances": [
            [0.15, 0.22]
        ],
    }

    monkeypatch.setattr(
        retriever,
        "collection",
        collection,
    )

    monkeypatch.setattr(
        retriever,
        "embed_query",
        Mock(return_value=[0.1] * retriever.EMBEDDING_DIMENSIONS),
    )

    return collection


@pytest.fixture
def mock_embedding_client(monkeypatch):
    client = Mock()

    monkeypatch.setattr(
        retriever,
        "gemini_client",
        client,
    )

    return client


# --------------------------------------------------
# embed_query tests
# --------------------------------------------------

def test_embed_query_generates_embedding(
    mock_embedding_client,
):
    expected_vector = [
        0.1
    ] * retriever.EMBEDDING_DIMENSIONS

    mock_embedding_client.models.embed_content.return_value = (
        SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=expected_vector)
            ]
        )
    )

    result = retriever.embed_query("Samsung smartphone")

    assert result == expected_vector

    mock_embedding_client.models.embed_content.assert_called_once()

    call_args = (
        mock_embedding_client.models.embed_content.call_args
    )

    assert call_args.kwargs["model"] == retriever.EMBEDDING_MODEL
    assert call_args.kwargs["contents"] == "Samsung smartphone"


def test_embed_query_reuses_cached_embedding_for_normalized_query(
    mock_embedding_client,
):
    expected_vector = [0.2] * retriever.EMBEDDING_DIMENSIONS
    mock_embedding_client.models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=expected_vector)]
    )

    first = retriever.embed_query("Samsung smartphone")
    second = retriever.embed_query("  Samsung   smartphone  ")

    assert first == expected_vector
    assert second == expected_vector
    mock_embedding_client.models.embed_content.assert_called_once()


def test_inferred_product_names_are_loaded_once_per_process(
    mock_collection,
):
    mock_collection.get.return_value = {
        "metadatas": [{"name": "Samsung Galaxy A17"}]
    }

    retriever._infer_exact_product_name("Samsung Galaxy A17")
    retriever._infer_exact_product_name("Please compare Samsung Galaxy A17")

    mock_collection.get.assert_called_once_with(include=["metadatas"])


@pytest.mark.parametrize(
    "query",
    ["", "   ", "\n"],
)
def test_embed_query_rejects_empty_query(query):
    with pytest.raises(
        ValueError,
        match="Query cannot be empty",
    ):
        retriever.embed_query(query)


def test_embed_query_rejects_missing_embedding(
    mock_embedding_client,
):
    mock_embedding_client.models.embed_content.return_value = (
        SimpleNamespace(embeddings=[])
    )

    with pytest.raises(
        RuntimeError,
        match="Query embedding was not generated",
    ):
        retriever.embed_query("Samsung smartphone")


def test_embed_query_rejects_wrong_dimensions(
    mock_embedding_client,
):
    wrong_vector = [0.1] * 10

    mock_embedding_client.models.embed_content.return_value = (
        SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=wrong_vector)
            ]
        )
    )

    with pytest.raises(
        ValueError,
        match="Unexpected query embedding dimensions",
    ):
        retriever.embed_query("Samsung smartphone")


# --------------------------------------------------
# retrieve_products input validation
# --------------------------------------------------

@pytest.mark.parametrize(
    "query",
    ["", "   ", "\n"],
)
def test_retrieve_products_rejects_empty_query(
    mock_collection,
    query,
):
    with pytest.raises(
        ValueError,
        match="Query cannot be empty",
    ):
        retriever.retrieve_products(query)


@pytest.mark.parametrize(
    "top_k",
    [0, -1, 1.5, True, "5"],
)
def test_retrieve_products_rejects_invalid_top_k(
    mock_collection,
    top_k,
):
    with pytest.raises(
        ValueError,
        match="top_k must be a positive integer",
    ):
        retriever.retrieve_products(
            query="smartphone",
            top_k=top_k,
        )


@pytest.mark.parametrize(
    "field,value,error",
    [
        ("brand", "   ", "Brand cannot be empty"),
        ("model", "   ", "Model cannot be empty"),
        ("category", "   ", "Category cannot be empty"),
        ("network", "6G", "Network must be either"),
        ("network", "", "Network must be either"),
        ("min_ram_gb", -1, "Minimum RAM cannot be negative"),
        ("exact_ram_gb", 0, "Exact RAM must be greater than zero"),
        ("min_storage_gb", -1, "Minimum storage cannot be negative"),
        ("exact_storage_gb", 0, "Exact storage must be greater than zero"),
        ("min_price_egp", -1, "Minimum price cannot be negative"),
        ("max_price_egp", 0, "Maximum price must be greater than zero"),
    ],
)
def test_retrieve_products_rejects_invalid_filters(
    mock_collection,
    field,
    value,
    error,
):
    with pytest.raises(ValueError, match=error):
        retriever.retrieve_products(
            query="smartphone",
            **{field: value},
        )


@pytest.mark.parametrize(
    "filters,error",
    [
        (
            {"min_ram_gb": 12, "exact_ram_gb": 8},
            "Minimum RAM cannot exceed exact RAM",
        ),
        (
            {"min_storage_gb": 512, "exact_storage_gb": 256},
            "Minimum storage cannot exceed exact storage",
        ),
        (
            {"min_price_egp": 10000, "max_price_egp": 5000},
            "Minimum price cannot exceed maximum price",
        ),
    ],
)
def test_retrieve_products_rejects_conflicting_filters(
    mock_collection,
    filters,
    error,
):
    with pytest.raises(ValueError, match=error):
        retriever.retrieve_products(
            query="smartphone",
            **filters,
        )


# --------------------------------------------------
# Empty vector store
# --------------------------------------------------

def test_retrieve_products_returns_empty_for_empty_store(
    mock_collection,
    monkeypatch,
):
    mock_collection.count.return_value = 0

    embedding_mock = Mock()

    monkeypatch.setattr(
        retriever,
        "embed_query",
        embedding_mock,
    )

    result = retriever.retrieve_products(
        query="Samsung smartphone"
    )

    assert result == []

    embedding_mock.assert_not_called()
    mock_collection.query.assert_not_called()


# --------------------------------------------------
# Metadata filter construction
# --------------------------------------------------

def test_retrieve_products_without_filters(
    mock_collection,
):
    result = retriever.retrieve_products(
        query="Samsung smartphone",
        top_k=5,
    )

    assert len(result) == 2

    mock_collection.query.assert_called_once()

    query_args = mock_collection.query.call_args.kwargs

    assert query_args["where"] is None
    assert query_args["n_results"] == 3
    assert query_args["include"] == [
        "documents",
        "metadatas",
        "distances",
    ]


def test_retrieve_products_uses_single_filter(
    mock_collection,
):
    retriever.retrieve_products(
        query="Samsung smartphone",
        brand="Samsung",
    )

    query_args = mock_collection.query.call_args.kwargs

    assert query_args["where"] == {
        "brand": {"$eq": "Samsung"}
    }


def test_retrieve_products_combines_multiple_filters(
    mock_collection,
):
    retriever.retrieve_products(
        query="Samsung smartphone",
        brand="Samsung",
        network="5g",
        min_ram_gb=8,
        min_storage_gb=256,
    )

    query_args = mock_collection.query.call_args.kwargs

    assert query_args["where"] == {
        "$and": [
            {"brand": {"$eq": "Samsung"}},
            {"network": {"$eq": "5G"}},
            {"ram_gb": {"$gte": 8}},
            {"storage_gb": {"$gte": 256}},
        ]
    }


def test_retrieve_products_applies_all_filter_types(
    mock_collection,
):
    retriever.retrieve_products(
        query="Samsung Galaxy A17",
        brand="Samsung",
        model="Samsung Galaxy A17",
        category="smartphones",
        network="5G",
        min_ram_gb=8,
        exact_ram_gb=12,
        min_storage_gb=128,
        exact_storage_gb=256,
        min_price_egp=10000,
        max_price_egp=20000,
    )

    query_args = mock_collection.query.call_args.kwargs

    expected_conditions = [
        {"brand": {"$eq": "Samsung"}},
        {"name": {"$eq": "Samsung Galaxy A17"}},
        {"category": {"$eq": "smartphones"}},
        {"network": {"$eq": "5G"}},
        {"ram_gb": {"$gte": 8}},
        {"ram_gb": {"$eq": 12}},
        {"storage_gb": {"$gte": 128}},
        {"storage_gb": {"$eq": 256}},
        {"max_verified_price_egp": {"$gte": 10000}},
        {"min_verified_price_egp": {"$lte": 20000}},
    ]

    assert query_args["where"] == {
        "$and": expected_conditions
    }


def test_retrieve_products_normalizes_text_filters(
    mock_collection,
):
    retriever.retrieve_products(
        query="Samsung smartphone",
        brand=" Samsung ",
        model=" Samsung Galaxy A17 ",
        category=" smartphones ",
        network="5g",
    )

    query_args = mock_collection.query.call_args.kwargs

    assert query_args["where"] == {
        "$and": [
            {"brand": {"$eq": "Samsung"}},
            {"name": {"$eq": "Samsung Galaxy A17"}},
            {"category": {"$eq": "smartphones"}},
            {"network": {"$eq": "5G"}},
        ]
    }


# --------------------------------------------------
# ChromaDB query and result processing
# --------------------------------------------------

def test_retrieve_products_limits_requested_results(
    mock_collection,
):
    retriever.retrieve_products(
        query="smartphone",
        top_k=10,
    )

    query_args = mock_collection.query.call_args.kwargs

    # Only three documents exist in the mocked collection.
    assert query_args["n_results"] == 3


def test_retrieve_products_respects_top_k(
    mock_collection,
):
    retriever.retrieve_products(
        query="smartphone",
        top_k=2,
    )

    query_args = mock_collection.query.call_args.kwargs

    assert query_args["n_results"] == 2


def test_retrieve_products_returns_expected_structure(
    mock_collection,
):
    result = retriever.retrieve_products(
        query="Samsung smartphone",
    )

    assert len(result) == 2

    assert result[0] == {
        "text": "Samsung Galaxy A17",
        "metadata": {
            "name": "Samsung Galaxy A17",
            "ram_gb": 8,
        },
        "distance": 0.15,
    }

    assert result[1]["text"] == "Samsung Galaxy A37"
    assert result[1]["distance"] == 0.22


def test_retrieve_products_returns_empty_when_no_matches(
    mock_collection,
):
    mock_collection.query.return_value = {
        "documents": [[]],
        "metadatas": [[]],
        "distances": [[]],
    }

    result = retriever.retrieve_products(
        query="nonexistent product",
    )

    assert result == []


def test_infer_exact_product_name_returns_none_for_non_exact_query(monkeypatch):
    monkeypatch.setattr(
        retriever,
        "_load_catalog_product_names",
        lambda: ("Samsung Galaxy A17", "Samsung Galaxy A37"),
    )

    assert retriever._infer_exact_product_name(
        "Samsung smartphone with 5G, 8GB RAM and 256GB storage"
    ) is None
