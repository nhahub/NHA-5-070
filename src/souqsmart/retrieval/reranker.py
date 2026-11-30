
SEMANTIC_WEIGHT = 0.70
PREFERENCE_WEIGHT = 0.30
RAM_NORMALIZATION_CAP = 12.0


def validate_constraints(product: dict, criteria: dict) -> bool | None:
    """
    Returns:
        True: all hard constraints are satisfied.
        False: at least one known constraint is violated.
        None: required information is missing or invalid.
    """
    metadata = product.get("metadata", {})

    if not isinstance(metadata, dict):
        return None

    unknown = False

    constraints = [
        ("network", criteria.get("network"), "exact"),
        ("ram_gb", criteria.get("min_ram_gb"), "minimum"),
        ("storage_gb", criteria.get("min_storage_gb"), "minimum"),
    ]

    for field, required, constraint_type in constraints:
        if required is None:
            continue

        actual = metadata.get(field)

        if actual is None:
            unknown = True
            continue

        if constraint_type == "exact":
            if str(actual).strip().lower() != str(required).strip().lower():
                return False

        elif constraint_type == "minimum":
            try:
                if float(actual) < float(required):
                    return False
            except (TypeError, ValueError):
                unknown = True

    return None if unknown else True


def calculate_semantic_score(rank: int, candidate_count: int) -> float:
    if candidate_count <= 1:
        return 1.0

    return 1.0 - ((rank - 1) / (candidate_count - 1))


def calculate_preference_score(
    product: dict,
    preferences: dict,
) -> float:
    """
    Supported preferences:
        ram_gb = "higher"
        network = "5G"

    Missing preference data receives a neutral score.
    Multiple preference scores are averaged.
    """
    metadata = product.get("metadata", {})

    if not isinstance(metadata, dict):
        return 0.5

    preference_scores = []

    # RAM preference
    if preferences.get("ram_gb") == "higher":
        actual_ram = metadata.get("ram_gb")

        try:
            ram_value = float(actual_ram)

            if ram_value < 0:
                ram_score = 0.5
            else:
                ram_score = min(
                    ram_value / RAM_NORMALIZATION_CAP,
                    1.0,
                )

        except (TypeError, ValueError):
            ram_score = 0.5

        preference_scores.append(ram_score)

    # Network preference
    preferred_network = preferences.get("network")

    if preferred_network is not None:
        actual_network = metadata.get("network")

        if actual_network is None:
            network_score = 0.5
        elif (
            str(actual_network).strip().lower()
            == str(preferred_network).strip().lower()
        ):
            network_score = 1.0
        else:
            network_score = 0.0

        preference_scores.append(network_score)

    if not preference_scores:
        return 0.5

    return sum(preference_scores) / len(preference_scores)


def calculate_reranking_score(
    semantic_score: float,
    preference_score: float,
) -> float:
    return (
        SEMANTIC_WEIGHT * semantic_score
        + PREFERENCE_WEIGHT * preference_score
    )


def rerank_products(
    products: list[dict],
    criteria: dict | None = None,
    preferences: dict | None = None,
) -> list[dict]:

    criteria = criteria or {}
    preferences = preferences or {}

    semantic_ordered_products = sorted(
        products,
        key=lambda item: (
            item.get("distance")
            if item.get("distance") is not None
            else float("inf")
        ),
    )

    ranked_products = []
    candidate_count = len(semantic_ordered_products)

    for index, product in enumerate(semantic_ordered_products):

        constraint_status = validate_constraints(
            product,
            criteria,
        )

        if constraint_status is False:
            continue

        semantic_score = calculate_semantic_score(
            rank=index + 1,
            candidate_count=candidate_count,
        )

        preference_score = calculate_preference_score(
            product,
            preferences,
        )

        reranking_score = calculate_reranking_score(
            semantic_score,
            preference_score,
        )

        result = {
            **product,
            "constraint_status": (
                "MATCH" if constraint_status is True else "UNKNOWN"
            ),
            "semantic_score": semantic_score,
            "preference_score": preference_score,
            "reranking_score": reranking_score,
        }

        ranked_products.append(result)

    ranked_products.sort(
        key=lambda item: item["reranking_score"],
        reverse=True,
    )

    return ranked_products
