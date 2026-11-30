
import json
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from souqsmart.retrieval import (
    document_builder,
    chunking,
    vector_store,
    retriever,
)


EMBEDDING_DIMENSIONS = vector_store.EMBEDDING_DIMENSIONS


def make_catalog(product_count=12):
    """Create a deterministic catalog with verified offers."""

    rows = []

    for index in range(product_count):
        product_id = f"PHN-{index + 1:03d}"

        rows.append({
            "canonical_product_id": product_id,
            "name": f"Samsung Galaxy Test {index + 1}",
            "brand": "Samsung",
            "category": "smartphones",
            "description": (
                f"Samsung smartphone model {index + 1}"
            ),
            "ram_gb": 8,
            "storage_gb": 256,
            "network": "5G",
            "price": 14000 + index * 100,
            "final_verification_status": "verified",
        })

    return pd.DataFrame(rows)


class FakeCollection:
    """In-memory ChromaDB substitute for integration testing."""

    def __init__(self):
        self.records = {}
        self.upsert_calls = []
        self.query_calls = []

    def upsert(
        self,
        ids,
        documents,
        metadatas,
        embeddings,
    ):
        self.upsert_calls.append({
            "ids": list(ids),
            "documents": list(documents),
            "metadatas": list(metadatas),
            "embeddings": list(embeddings),
        })

        for product_id, text, metadata, embedding in zip(
            ids,
            documents,
            metadatas,
            embeddings,
        ):
            self.records[product_id] = {
                "document": text,
                "metadata": metadata,
                "embedding": embedding,
            }

    def count(self):
        return len(self.records)

    def query(
        self,
        query_embeddings,
        n_results,
        where,
        include,
    ):
        self.query_calls.append({
            "query_embeddings": query_embeddings,
            "n_results": n_results,
            "where": where,
            "include": include,
        })

        query_vector = np.array(
            query_embeddings[0],
            dtype=float,
        )

        candidates = []

        for chunk_id, record in self.records.items():
            metadata = record["metadata"]

            if not self._matches(metadata, where):
                continue

            document_vector = np.array(
                record["embedding"],
                dtype=float,
            )

            distance = float(
                np.linalg.norm(
                    query_vector - document_vector
                )
            )

            candidates.append((
                distance,
                chunk_id,
                record,
            ))

        candidates.sort(key=lambda item: item[0])
        candidates = candidates[:n_results]

        return {
            "ids": [[item[1] for item in candidates]],
            "documents": [
                [item[2]["document"] for item in candidates]
            ],
            "metadatas": [
                [item[2]["metadata"] for item in candidates]
            ],
            "distances": [
                [item[0] for item in candidates]
            ],
        }

    @staticmethod
    def _matches(metadata, where):
        if where is None:
            return True

        if "$and" in where:
            return all(
                FakeCollection._matches(metadata, condition)
                for condition in where["$and"]
            )

        for field, condition in where.items():
            operator, expected = next(iter(condition.items()))
            actual = metadata.get(field)

            if operator == "$eq" and actual != expected:
                return False

            if operator == "$gte":
                if actual is None or actual < expected:
                    return False

            if operator == "$lte":
                if actual is None or actual > expected:
                    return False

        return True


def make_fake_embedding(text):
    """Generate deterministic 3072-dimensional vectors."""

    vector = [0.0] * EMBEDDING_DIMENSIONS

    vector[0] = float(len(text) % 100) / 100
    vector[1] = float(sum(text.encode("utf-8")) % 100) / 100

    return vector


@pytest.fixture
def fake_collection(monkeypatch):
    collection = FakeCollection()

    monkeypatch.setattr(
        vector_store,
        "collection",
        collection,
    )

    monkeypatch.setattr(
        retriever,
        "collection",
        collection,
    )

    return collection


@pytest.fixture
def fake_gemini(monkeypatch):
    calls = []

    def fake_embed_content(
        model,
        contents,
        config,
    ):
        calls.append({
            "model": model,
            "contents": contents,
            "config": config,
        })

        if isinstance(contents, str):
            texts = [contents]
        else:
            texts = list(contents)

        embeddings = [
            SimpleNamespace(
                values=make_fake_embedding(text)
            )
            for text in texts
        ]

        return SimpleNamespace(
            embeddings=embeddings
        )

    client = Mock()

    client.models.embed_content.side_effect = (
        fake_embed_content
    )

    monkeypatch.setattr(
        vector_store,
        "gemini_client",
        client,
    )

    monkeypatch.setattr(
        retriever,
        "gemini_client",
        client,
    )

    return calls


def test_rag_pipeline_end_to_end(
    tmp_path,
    monkeypatch,
    fake_collection,
    fake_gemini,
):
    """
    Test catalog -> documents -> chunks ->
    embeddings -> vector store -> retrieval.
    """

    # --------------------------------------------------
    # 1. Catalog -> Product documents
    # --------------------------------------------------

    catalog = make_catalog(product_count=12)

    monkeypatch.setattr(
        document_builder,
        "load_recommendation_data",
        lambda: catalog,
    )

    documents = (
        document_builder.build_product_documents()
    )

    assert len(documents) == 12

    documents_path = tmp_path / "documents.jsonl"

    document_builder.save_product_documents(
        documents,
        documents_path,
    )

    assert documents_path.exists()

    # --------------------------------------------------
    # 2. Product documents -> Chunks
    # --------------------------------------------------

    monkeypatch.setattr(
        chunking,
        "INPUT_PATH",
        documents_path,
    )

    loaded_documents = chunking.load_documents()

    assert len(loaded_documents) == 12

    chunks = chunking.build_chunks()

    assert len(chunks) == 12

    chunks_path = tmp_path / "chunks.jsonl"

    # Important: redirect save_chunks to the temporary path.
    monkeypatch.setattr(
        chunking,
        "OUTPUT_PATH",
        chunks_path,
    )

    chunking.save_chunks(chunks)

    assert chunks_path.exists()

    saved_chunks = [
        json.loads(line)
        for line in chunks_path.read_text(
            encoding="utf-8"
        ).splitlines()
        if line.strip()
    ]

    assert saved_chunks == chunks

    # --------------------------------------------------
    # 3. Chunks -> Embeddings -> Vector store
    # --------------------------------------------------

    monkeypatch.setattr(
        vector_store,
        "CHUNKS_PATH",
        chunks_path,
    )

    indexed_count = vector_store.build_vector_store()

    assert indexed_count == 12
    assert fake_collection.count() == 12

    # 12 chunks with batch size 10 => 2 upserts.
    assert len(fake_collection.upsert_calls) == 2

    assert [
        len(call["ids"])
        for call in fake_collection.upsert_calls
    ] == [10, 2]

    stored_ids = set(fake_collection.records)

    expected_ids = {
        chunk["chunk_id"]
        for chunk in chunks
    }

    assert stored_ids == expected_ids

    # --------------------------------------------------
    # 4. Query -> Query embedding -> Retrieval
    # --------------------------------------------------

    results = retriever.retrieve_products(
        query=(
            "Samsung smartphone with 8GB RAM "
            "and 256GB storage"
        ),
        top_k=5,
        brand="Samsung",
        network="5G",
        exact_ram_gb=8,
        exact_storage_gb=256,
    )

    assert len(results) == 5

    assert all(
        result["metadata"]["brand"] == "Samsung"
        for result in results
    )

    assert all(
        result["metadata"]["network"] == "5G"
        for result in results
    )

    assert all(
        result["metadata"]["ram_gb"] == 8
        for result in results
    )

    assert all(
        result["metadata"]["storage_gb"] == 256
        for result in results
    )

    # --------------------------------------------------
    # 5. Verify embedding task types
    # --------------------------------------------------

    assert len(fake_gemini) == 3

    assert [
        call["config"].task_type
        for call in fake_gemini
    ] == [
        "RETRIEVAL_DOCUMENT",
        "RETRIEVAL_DOCUMENT",
        "RETRIEVAL_QUERY",
    ]

    assert all(
        call["config"].output_dimensionality
        == EMBEDDING_DIMENSIONS
        for call in fake_gemini
    )

    # --------------------------------------------------
    # 6. Verify query reached the same collection
    # --------------------------------------------------

    assert len(fake_collection.query_calls) == 1

    query_call = fake_collection.query_calls[0]

    assert query_call["n_results"] == 5

    assert query_call["where"] == {
        "$and": [
            {"brand": {"$eq": "Samsung"}},
            {"network": {"$eq": "5G"}},
            {"ram_gb": {"$eq": 8}},
            {"storage_gb": {"$eq": 256}},
        ]
    }

    assert len(
        query_call["query_embeddings"][0]
    ) == EMBEDDING_DIMENSIONS
