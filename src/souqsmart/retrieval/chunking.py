
import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[3]

INPUT_PATH = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "product_documents.jsonl"
)

OUTPUT_PATH = (
    PROJECT_ROOT
    / "data"
    / "processed"
    / "product_chunks.jsonl"
)


# Category-specific chunking configuration.
# Current smartphone documents are short enough
# to remain as one chunk per product.
CHUNK_CONFIG = {
    "smartphones": {
        "max_chars": 1500,
    },
    "default": {
        "max_chars": 1200,
    },
}


def load_documents() -> list[dict]:
    if not INPUT_PATH.exists():
        raise FileNotFoundError(
            f"Input file not found: {INPUT_PATH}"
        )

    with INPUT_PATH.open("r", encoding="utf-8") as file:
        return [
            json.loads(line)
            for line in file
            if line.strip()
        ]


def chunk_document(document: dict) -> list[dict]:
    """Create chunks while preserving product boundaries."""

    metadata = document["metadata"]
    category = metadata.get("category", "default")

    config = CHUNK_CONFIG.get(
        category,
        CHUNK_CONFIG["default"],
    )

    max_chars = config["max_chars"]
    text = document["text"].strip()

    if not text:
        raise ValueError(
            f"Empty document: {document['document_id']}"
        )

    # Keep the complete product document together
    # when it fits the category-specific limit.
    if len(text) <= max_chars:
        return [{
            "chunk_id": f"{document['document_id']}::chunk-0",
            "parent_document_id": document["document_id"],
            "chunk_index": 0,
            "text": text,
            "metadata": metadata,
        }]

    # Split longer documents by lines without
    # breaking individual specification lines.
    chunks = []
    current_lines = []
    current_length = 0

    for line in text.splitlines():
        if len(line) > max_chars:
            raise ValueError(
                f"Single line exceeds chunk limit: "
                f"{document['document_id']}"
            )

        additional_length = len(line) + (
            1 if current_lines else 0
        )

        if (
            current_lines
            and current_length + additional_length > max_chars
        ):
            chunks.append("\n".join(current_lines))
            current_lines = []
            current_length = 0

        current_lines.append(line)
        current_length += len(line) + (
            1 if len(current_lines) > 1 else 0
        )

    if current_lines:
        chunks.append("\n".join(current_lines))

    return [
        {
            "chunk_id": (
                f"{document['document_id']}::chunk-{index}"
            ),
            "parent_document_id": document["document_id"],
            "chunk_index": index,
            "text": chunk_text,
            "metadata": metadata,
        }
        for index, chunk_text in enumerate(chunks)
    ]


def build_chunks() -> list[dict]:
    documents = load_documents()

    chunks = []

    for document in documents:
        chunks.extend(chunk_document(document))

    chunk_ids = [chunk["chunk_id"] for chunk in chunks]

    if len(chunk_ids) != len(set(chunk_ids)):
        raise ValueError("Duplicate chunk IDs found.")

    return chunks


def save_chunks(chunks: list[dict]) -> None:
    OUTPUT_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with OUTPUT_PATH.open("w", encoding="utf-8") as file:
        for chunk in chunks:
            file.write(
                json.dumps(chunk, ensure_ascii=False)
                + "\n"
            )


def main():
    chunks = build_chunks()
    save_chunks(chunks)

    print("Chunk generation completed.")
    print(f"Documents: {len(load_documents())}")
    print(f"Chunks: {len(chunks)}")
    print(f"Output: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
