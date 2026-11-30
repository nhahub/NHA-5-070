
from google import genai

from souqsmart.core.config import (
    GEMINI_API_KEY,
    validate_settings,
)


EMBEDDING_MODEL = "gemini-embedding-001"

validate_settings()

client = genai.Client(api_key=GEMINI_API_KEY)


def generate_embedding(text: str) -> list[float]:
    """Generate an embedding vector for a text input."""

    if not text.strip():
        raise ValueError("Text cannot be empty.")

    response = client.models.embed_content(
        model=EMBEDDING_MODEL,
        contents=text,
    )

    if not response.embeddings:
        raise RuntimeError("Gemini returned no embeddings.")

    values = response.embeddings[0].values

    if not values:
        raise RuntimeError("Embedding vector is empty.")

    return values


def main():
    sample_text = (
        "Samsung Galaxy S26 Ultra, "
        "12GB RAM, 256GB storage, 5G smartphone."
    )

    vector = generate_embedding(sample_text)

    print("Embedding test successful.")
    print(f"Model: {EMBEDDING_MODEL}")
    print(f"Vector dimensions: {len(vector)}")
    print(f"First 5 values: {vector[:5]}")


if __name__ == "__main__":
    main()
