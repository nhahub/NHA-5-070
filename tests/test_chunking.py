
import json

import pytest

from souqsmart.retrieval import chunking


@pytest.fixture
def sample_document():
    return {
        "document_id": "product::PHN-001",
        "text": (
            "Product: Samsung Galaxy A17\n"
            "Brand: Samsung\n"
            "Category: smartphones\n"
            "RAM: 8 GB\n"
            "Storage: 256 GB\n"
            "Network: 5G"
        ),
        "metadata": {
            "canonical_product_id": "PHN-001",
            "name": "Samsung Galaxy A17",
            "brand": "Samsung",
            "category": "smartphones",
            "ram_gb": 8,
            "storage_gb": 256,
            "network": "5G",
        },
    }


# --------------------------------------------------
# load_documents tests
# --------------------------------------------------

def test_load_documents_reads_jsonl(tmp_path, monkeypatch):
    input_file = tmp_path / "documents.jsonl"

    documents = [
        {
            "document_id": "product::PHN-001",
            "text": "Product A",
            "metadata": {"category": "smartphones"},
        },
        {
            "document_id": "product::PHN-002",
            "text": "Product B",
            "metadata": {"category": "smartphones"},
        },
    ]

    with input_file.open("w", encoding="utf-8") as file:
        for document in documents:
            file.write(json.dumps(document) + "\n")

    monkeypatch.setattr(
        chunking,
        "INPUT_PATH",
        input_file,
    )

    result = chunking.load_documents()

    assert result == documents
    assert len(result) == 2


def test_load_documents_ignores_blank_lines(
    tmp_path,
    monkeypatch,
):
    input_file = tmp_path / "documents.jsonl"

    document = {
        "document_id": "product::PHN-001",
        "text": "Product A",
        "metadata": {},
    }

    with input_file.open("w", encoding="utf-8") as file:
        file.write("\n")
        file.write(json.dumps(document) + "\n")
        file.write("   \n")

    monkeypatch.setattr(
        chunking,
        "INPUT_PATH",
        input_file,
    )

    result = chunking.load_documents()

    assert len(result) == 1
    assert result[0] == document


def test_load_documents_raises_when_file_missing(
    tmp_path,
    monkeypatch,
):
    missing_file = tmp_path / "missing.jsonl"

    monkeypatch.setattr(
        chunking,
        "INPUT_PATH",
        missing_file,
    )

    with pytest.raises(FileNotFoundError):
        chunking.load_documents()


# --------------------------------------------------
# chunk_document tests
# --------------------------------------------------

def test_chunk_document_keeps_short_document_together(
    sample_document,
):
    chunks = chunking.chunk_document(sample_document)

    assert len(chunks) == 1

    assert chunks[0]["chunk_id"] == (
        "product::PHN-001::chunk-0"
    )

    assert chunks[0]["parent_document_id"] == (
        "product::PHN-001"
    )

    assert chunks[0]["chunk_index"] == 0

    assert chunks[0]["text"] == sample_document["text"]

    assert chunks[0]["metadata"] == (
        sample_document["metadata"]
    )


def test_chunk_document_uses_category_specific_limit(
    sample_document,
):
    document = sample_document.copy()

    document["text"] = "A" * 1300

    chunks = chunking.chunk_document(document)

    # Smartphone limit is 1500 characters.
    assert len(chunks) == 1
    assert len(chunks[0]["text"]) == 1300


def test_chunk_document_splits_long_documents(
    sample_document,
    monkeypatch,
):
    monkeypatch.setitem(
        chunking.CHUNK_CONFIG,
        "smartphones",
        {"max_chars": 25},
    )

    document = sample_document.copy()

    document["text"] = (
        "Product: Samsung\n"
        "Brand: Samsung\n"
        "RAM: 8 GB\n"
        "Storage: 256 GB"
    )

    chunks = chunking.chunk_document(document)

    assert len(chunks) > 1

    assert all(
        len(chunk["text"]) <= 25
        for chunk in chunks
    )

    assert [
        chunk["chunk_index"]
        for chunk in chunks
    ] == list(range(len(chunks)))

    assert [
        chunk["chunk_id"]
        for chunk in chunks
    ] == [
        f"product::PHN-001::chunk-{index}"
        for index in range(len(chunks))
    ]


def test_chunk_document_preserves_complete_lines(
    sample_document,
    monkeypatch,
):
    monkeypatch.setitem(
        chunking.CHUNK_CONFIG,
        "smartphones",
        {"max_chars": 25},
    )

    document = sample_document.copy()

    lines = [
        "Product: Samsung",
        "Brand: Samsung",
        "RAM: 8 GB",
        "Storage: 256 GB",
    ]

    document["text"] = "\n".join(lines)

    chunks = chunking.chunk_document(document)

    reconstructed_lines = []

    for chunk in chunks:
        reconstructed_lines.extend(
            chunk["text"].splitlines()
        )

    assert reconstructed_lines == lines


def test_chunk_document_uses_default_category_limit(
    sample_document,
):
    document = sample_document.copy()

    document["metadata"] = {
        "category": "unknown_category"
    }

    document["text"] = "A" * 1100

    chunks = chunking.chunk_document(document)

    # Default category limit is 1200 characters.
    assert len(chunks) == 1


def test_chunk_document_rejects_empty_text(
    sample_document,
):
    document = sample_document.copy()
    document["text"] = "   "

    with pytest.raises(
        ValueError,
        match="Empty document",
    ):
        chunking.chunk_document(document)


def test_chunk_document_rejects_line_over_limit(
    sample_document,
    monkeypatch,
):
    monkeypatch.setitem(
        chunking.CHUNK_CONFIG,
        "smartphones",
        {"max_chars": 10},
    )

    document = sample_document.copy()
    document["text"] = (
        "Product: Samsung Galaxy"
    )

    with pytest.raises(
        ValueError,
        match="Single line exceeds chunk limit",
    ):
        chunking.chunk_document(document)


# --------------------------------------------------
# build_chunks tests
# --------------------------------------------------

def test_build_chunks_processes_all_documents(
    sample_document,
    monkeypatch,
):
    second_document = {
        "document_id": "product::PHN-002",
        "text": "Product: OPPO A6",
        "metadata": {
            "category": "smartphones"
        },
    }

    monkeypatch.setattr(
        chunking,
        "load_documents",
        lambda: [sample_document, second_document],
    )

    chunks = chunking.build_chunks()

    assert len(chunks) == 2

    assert {
        chunk["parent_document_id"]
        for chunk in chunks
    } == {
        "product::PHN-001",
        "product::PHN-002",
    }


def test_build_chunks_rejects_duplicate_chunk_ids(
    sample_document,
    monkeypatch,
):
    duplicate_document = sample_document.copy()

    monkeypatch.setattr(
        chunking,
        "load_documents",
        lambda: [
            sample_document,
            duplicate_document,
        ],
    )

    with pytest.raises(
        ValueError,
        match="Duplicate chunk IDs found",
    ):
        chunking.build_chunks()


# --------------------------------------------------
# save_chunks tests
# --------------------------------------------------

def test_save_chunks_creates_valid_jsonl(
    tmp_path,
    sample_document,
    monkeypatch,
):
    output_file = tmp_path / "chunks.jsonl"

    chunks = chunking.chunk_document(sample_document)

    monkeypatch.setattr(
        chunking,
        "OUTPUT_PATH",
        output_file,
    )

    chunking.save_chunks(chunks)

    assert output_file.exists()

    with output_file.open(
        "r",
        encoding="utf-8",
    ) as file:
        saved_chunks = [
            json.loads(line)
            for line in file
            if line.strip()
        ]

    assert saved_chunks == chunks
    assert len(saved_chunks) == 1
