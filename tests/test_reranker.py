
import pytest

from souqsmart.retrieval.reranker import (
    SEMANTIC_WEIGHT,
    PREFERENCE_WEIGHT,
    validate_constraints,
    calculate_semantic_score,
    calculate_preference_score,
    calculate_reranking_score,
    rerank_products,
)


# ============================================================
# 1. Constraint validation (6 tests)
# ============================================================

def test_valid_constraints_return_true():
    product = {
        "metadata": {
            "network": "5G",
            "ram_gb": 12,
            "storage_gb": 256,
        }
    }

    criteria = {
        "network": "5G",
        "min_ram_gb": 8,
        "min_storage_gb": 128,
    }

    assert validate_constraints(product, criteria) is True


def test_network_mismatch_returns_false():
    product = {
        "metadata": {
            "network": "4G",
        }
    }

    assert validate_constraints(
        product,
        {"network": "5G"},
    ) is False


def test_ram_below_minimum_returns_false():
    product = {
        "metadata": {
            "ram_gb": 4,
        }
    }

    assert validate_constraints(
        product,
        {"min_ram_gb": 8},
    ) is False


def test_storage_below_minimum_returns_false():
    product = {
        "metadata": {
            "storage_gb": 128,
        }
    }

    assert validate_constraints(
        product,
        {"min_storage_gb": 256},
    ) is False


def test_missing_constraint_data_returns_none():
    product = {
        "metadata": {
            "network": "5G",
        }
    }

    assert validate_constraints(
        product,
        {
            "network": "5G",
            "min_ram_gb": 8,
        },
    ) is None


def test_missing_metadata_returns_none():
    product = {}

    assert validate_constraints(
        product,
        {"network": "5G"},
    ) is None


# ============================================================
# 2. Semantic score (3 tests)
# ============================================================

def test_first_rank_gets_highest_semantic_score():
    assert calculate_semantic_score(1, 10) == 1.0


def test_last_rank_gets_zero_semantic_score():
    assert calculate_semantic_score(10, 10) == 0.0


def test_single_candidate_gets_score_one():
    assert calculate_semantic_score(1, 1) == 1.0


# ============================================================
# 3. Preference score (3 tests)
# ============================================================

def test_higher_ram_preference():
    product = {
        "metadata": {
            "ram_gb": 12,
        }
    }

    score = calculate_preference_score(
        product,
        {"ram_gb": "higher"},
    )

    assert score == 1.0


def test_missing_ram_gets_neutral_preference_score():
    product = {
        "metadata": {}
    }

    score = calculate_preference_score(
        product,
        {"ram_gb": "higher"},
    )

    assert score == 0.5


def test_no_preferences_gets_neutral_score():
    product = {
        "metadata": {
            "ram_gb": 12,
            "network": "5G",
        }
    }

    assert calculate_preference_score(product, {}) == 0.5


# ============================================================
# 4. Combined weighted score (1 test)
# ============================================================

def test_reranking_score_uses_configured_weights():
    semantic_score = 0.8
    preference_score = 1.0

    expected = (
        SEMANTIC_WEIGHT * semantic_score
        + PREFERENCE_WEIGHT * preference_score
    )

    assert calculate_reranking_score(
        semantic_score,
        preference_score,
    ) == pytest.approx(expected)


# ============================================================
# 5. Reranker behavior (4 tests)
# ============================================================

def test_reranker_excludes_products_violating_constraints():
    products = [
        {
            "id": "A",
            "distance": 0.1,
            "metadata": {
                "network": "5G",
                "ram_gb": 8,
                "storage_gb": 256,
            },
        },
        {
            "id": "B",
            "distance": 0.2,
            "metadata": {
                "network": "4G",
                "ram_gb": 12,
                "storage_gb": 256,
            },
        },
    ]

    results = rerank_products(
        products,
        criteria={"network": "5G"},
    )

    assert len(results) == 1
    assert results[0]["id"] == "A"


def test_reranker_keeps_unknown_constraint_status():
    products = [
        {
            "id": "A",
            "distance": 0.1,
            "metadata": {
                "network": "5G",
            },
        }
    ]

    results = rerank_products(
        products,
        criteria={
            "network": "5G",
            "min_ram_gb": 8,
        },
    )

    assert len(results) == 1
    assert results[0]["constraint_status"] == "UNKNOWN"


def test_reranker_preserves_semantic_order_without_preferences():
    products = [
        {
            "id": "A",
            "distance": 0.1,
            "metadata": {},
        },
        {
            "id": "B",
            "distance": 0.3,
            "metadata": {},
        },
        {
            "id": "C",
            "distance": 0.2,
            "metadata": {},
        },
    ]

    results = rerank_products(products)

    assert [item["id"] for item in results] == [
        "A",
        "C",
        "B",
    ]


def test_reranker_returns_empty_list_when_all_products_violate():
    products = [
        {
            "id": "A",
            "distance": 0.1,
            "metadata": {
                "network": "4G",
            },
        }
    ]

    results = rerank_products(
        products,
        criteria={"network": "5G"},
    )

    assert results == []


# ============================================================
# 6. Preference changes semantic order (1 test)
# ============================================================

def test_preference_can_change_semantic_order():
    products = [
        {
            "id": "A",
            "distance": 0.1,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "B",
            "distance": 0.2,
            "metadata": {"ram_gb": 12},
        },
        {
            "id": "C",
            "distance": 0.3,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "D",
            "distance": 0.4,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "E",
            "distance": 0.5,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "F",
            "distance": 0.6,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "G",
            "distance": 0.7,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "H",
            "distance": 0.8,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "I",
            "distance": 0.9,
            "metadata": {"ram_gb": 4},
        },
        {
            "id": "J",
            "distance": 1.0,
            "metadata": {"ram_gb": 4},
        },
    ]

    results = rerank_products(
        products,
        preferences={"ram_gb": "higher"},
    )

    assert results[0]["id"] == "B"


# ============================================================
# 7. Network and multiple preference tests (4 tests)
# ============================================================

def test_network_preference_rewards_5g():
    product_5g = {
        "metadata": {
            "network": "5G",
        }
    }

    product_4g = {
        "metadata": {
            "network": "4G",
        }
    }

    score_5g = calculate_preference_score(
        product_5g,
        {"network": "5G"},
    )

    score_4g = calculate_preference_score(
        product_4g,
        {"network": "5G"},
    )

    assert score_5g == 1.0
    assert score_4g == 0.0


def test_missing_network_preference_is_neutral():
    product = {
        "metadata": {}
    }

    score = calculate_preference_score(
        product,
        {"network": "5G"},
    )

    assert score == 0.5


def test_multiple_preferences_are_averaged():
    product = {
        "metadata": {
            "ram_gb": 12,
            "network": "5G",
        }
    }

    score = calculate_preference_score(
        product,
        {
            "ram_gb": "higher",
            "network": "5G",
        },
    )

    assert score == 1.0


def test_multiple_preferences_distinguish_products():
    product_1 = {
        "metadata": {
            "ram_gb": 12,
            "network": "4G",
        }
    }

    product_2 = {
        "metadata": {
            "ram_gb": 8,
            "network": "5G",
        }
    }

    preferences = {
        "ram_gb": "higher",
        "network": "5G",
    }

    score_1 = calculate_preference_score(
        product_1,
        preferences,
    )

    score_2 = calculate_preference_score(
        product_2,
        preferences,
    )

    assert score_1 == pytest.approx(0.5)

    assert score_2 == pytest.approx(
        (8 / 12 + 1.0) / 2
    )

    assert score_2 > score_1
