
import json
from pathlib import Path

import chromadb
from google.genai import types

from souqsmart.core.config import (
    GEMINI_API_KEY,
    validate_settings,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]

CHUNKS_PATH = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "product_chunks.jsonl"
)

VECTOR_DB_PATH = PROJECT_ROOT / "data" / "vector_store"

COLLECTION_NAME = "souqsmart_products"
EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIMENSIONS = 3072
BATCH_SIZE = 10


validate_settings()

from google import genai

gemini_client = genai.Client(api_key=GEMINI_API_KEY)

chroma_client = chromadb.PersistentClient(
    path=str(VECTOR_DB_PATH)
)

collection = chroma_client.get_or_create_collection(
    name=COLLECTION_NAME,
    metadata={"hnsw:space": "cosine"},
)


def load_chunks() -> list[dict]:
    if not CHUNKS_PATH.exists():
        raise FileNotFoundError(
            f"Chunks file not found: {CHUNKS_PATH}"
        )

    with CHUNKS_PATH.open("r", encoding="utf-8") as file:
        chunks = [
            json.loads(line)
            for line in file
            if line.strip()
        ]

    if not chunks:
        raise ValueError("No chunks found.")

    return chunks


def generate_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate document embeddings in batches."""

    response = gemini_client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=texts,
        config=types.EmbedContentConfig(
            task_type="RETRIEVAL_DOCUMENT",
            output_dimensionality=EMBEDDING_DIMENSIONS,
        ),
    )

    if not response.embeddings:
        raise RuntimeError("Gemini returned no embeddings.")

    embeddings = [
        item.values for item in response.embeddings
    ]

    if len(embeddings) != len(texts):
        raise RuntimeError(
            "Embedding count does not match input count."
        )

    for embedding in embeddings:
        if len(embedding) != EMBEDDING_DIMENSIONS:
            raise ValueError(
                "Unexpected embedding dimensions."
            )

    return embeddings


def build_vector_store() -> int:
    chunks = load_chunks()

    total_added = 0

    for start in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[start:start + BATCH_SIZE]

        texts = [item["text"] for item in batch]
        embeddings = generate_embeddings(texts)

        collection.upsert(
            ids=[item["chunk_id"] for item in batch],
            documents=texts,
            metadatas=[
                item["metadata"] for item in batch
            ],
            embeddings=embeddings,
        )

        total_added += len(batch)

        print(
            f"Indexed {total_added}/{len(chunks)} chunks"
        )

    return total_added


def main():
    total = build_vector_store()

    print("\nVector store generation completed.")
    print(f"Embedding model: {EMBEDDING_MODEL}")
    print(f"Embedding dimensions: {EMBEDDING_DIMENSIONS}")
    print(f"Chunks indexed: {total}")
    print(f"Collection count: {collection.count()}")
    print(f"Database path: {VECTOR_DB_PATH}")


if __name__ == "__main__":
    main()
