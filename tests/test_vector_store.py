
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from souqsmart.retrieval import vector_store


# ============================================================
# Fixtures
# ============================================================

@pytest.fixture
def chunks_file(tmp_path, monkeypatch):
    """Provide a temporary JSONL file for chunk-loading tests."""

    path = tmp_path / "product_chunks.jsonl"
    monkeypatch.setattr(vector_store, "CHUNKS_PATH", path)

    return path


@pytest.fixture
def mock_gemini(monkeypatch):
    """Replace the real Gemini client with a mock."""

    client = Mock()
    monkeypatch.setattr(vector_store, "gemini_client", client)

    return client


@pytest.fixture
def mock_collection(monkeypatch):
    """Replace the real ChromaDB collection with a mock."""

    collection = Mock()
    monkeypatch.setattr(vector_store, "collection", collection)

    return collection


# ============================================================
# Helper Functions
# ============================================================

def make_embedding(values):
    """Create a mock embedding response item."""

    return SimpleNamespace(values=values)


def make_chunks(count):
    """Create sample product chunks."""

    return [
        {
            "chunk_id": f"PHN-{index:03d}::chunk-1",
            "text": f"Smartphone product {index}",
            "metadata": {
                "product_id": f"PHN-{index:03d}"
            },
        }
        for index in range(1, count + 1)
    ]


def write_chunks(path, chunks):
    """Write chunks to a JSONL file."""

    path.write_text(
        "\n".join(json.dumps(item) for item in chunks),
        encoding="utf-8",
    )


def make_vectors(count):
    """Create valid mock embedding vectors."""

    return [
        [float(index)] * vector_store.EMBEDDING_DIMENSIONS
        for index in range(count)
    ]


# ============================================================
# load_chunks() Tests
# ============================================================

def test_load_chunks_reads_valid_jsonl(chunks_file):
    chunks = make_chunks(2)
    write_chunks(chunks_file, chunks)

    result = vector_store.load_chunks()

    assert result == chunks
    assert len(result) == 2


def test_load_chunks_ignores_blank_lines(chunks_file):
    chunk = make_chunks(1)[0]

    chunks_file.write_text(
        "\n" + json.dumps(chunk) + "\n\n",
        encoding="utf-8",
    )

    result = vector_store.load_chunks()

    assert result == [chunk]


def test_load_chunks_raises_when_file_missing(chunks_file):
    with pytest.raises(
        FileNotFoundError,
        match="Chunks file not found",
    ):
        vector_store.load_chunks()


def test_load_chunks_raises_when_file_is_empty(chunks_file):
    chunks_file.write_text("", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="No chunks found",
    ):
        vector_store.load_chunks()


def test_load_chunks_raises_when_file_contains_only_blank_lines(
    chunks_file,
):
    chunks_file.write_text("\n\n   \n", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="No chunks found",
    ):
        vector_store.load_chunks()


def test_load_chunks_raises_for_invalid_json(chunks_file):
    chunks_file.write_text(
        '{"chunk_id": "PHN-001"}\ninvalid json\n',
        encoding="utf-8",
    )

    with pytest.raises(json.JSONDecodeError):
        vector_store.load_chunks()


# ============================================================
# generate_embeddings() Tests
# ============================================================

def test_generate_embeddings_returns_valid_vectors(mock_gemini):
    texts = [
        "Samsung smartphone",
        "Xiaomi smartphone",
    ]

    vectors = make_vectors(2)

    mock_gemini.models.embed_content.return_value = SimpleNamespace(
        embeddings=[
            make_embedding(vector)
            for vector in vectors
        ]
    )

    result = vector_store.generate_embeddings(texts)

    assert result == vectors
    mock_gemini.models.embed_content.assert_called_once()


def test_generate_embeddings_uses_correct_configuration(mock_gemini):
    texts = ["Samsung smartphone"]

    mock_gemini.models.embed_content.return_value = SimpleNamespace(
        embeddings=[
            make_embedding(make_vectors(1)[0])
        ]
    )

    vector_store.generate_embeddings(texts)

    call_kwargs = (
        mock_gemini.models.embed_content.call_args.kwargs
    )

    assert call_kwargs["model"] == vector_store.EMBEDDING_MODEL
    assert call_kwargs["contents"] == texts

    assert (
        call_kwargs["config"].task_type
        == "RETRIEVAL_DOCUMENT"
    )

    assert (
        call_kwargs["config"].output_dimensionality
        == vector_store.EMBEDDING_DIMENSIONS
    )


def test_generate_embeddings_raises_when_no_embeddings(mock_gemini):
    mock_gemini.models.embed_content.return_value = SimpleNamespace(
        embeddings=[]
    )

    with pytest.raises(
        RuntimeError,
        match="Gemini returned no embeddings",
    ):
        vector_store.generate_embeddings(
            ["Samsung smartphone"]
        )


def test_generate_embeddings_raises_when_count_mismatch(mock_gemini):
    mock_gemini.models.embed_content.return_value = SimpleNamespace(
        embeddings=[
            make_embedding(make_vectors(1)[0])
        ]
    )

    with pytest.raises(
        RuntimeError,
        match="Embedding count does not match input count",
    ):
        vector_store.generate_embeddings(
            [
                "Samsung smartphone",
                "Xiaomi smartphone",
            ]
        )


def test_generate_embeddings_raises_for_wrong_dimensions(mock_gemini):
    mock_gemini.models.embed_content.return_value = SimpleNamespace(
        embeddings=[
            make_embedding([0.1] * 100)
        ]
    )

    with pytest.raises(
        ValueError,
        match="Unexpected embedding dimensions",
    ):
        vector_store.generate_embeddings(
            ["Samsung smartphone"]
        )


# ============================================================
# build_vector_store() Tests
# ============================================================

@pytest.mark.parametrize(
    "chunk_count, expected_batches",
    [
        (10, [10]),
        (11, [10, 1]),
        (20, [10, 10]),
        (25, [10, 10, 5]),
    ],
)
def test_build_vector_store_processes_batches(
    chunks_file,
    mock_collection,
    monkeypatch,
    chunk_count,
    expected_batches,
):
    chunks = make_chunks(chunk_count)
    write_chunks(chunks_file, chunks)

    batch_sizes = []

    def fake_generate_embeddings(texts):
        batch_sizes.append(len(texts))
        return make_vectors(len(texts))

    monkeypatch.setattr(
        vector_store,
        "generate_embeddings",
        fake_generate_embeddings,
    )

    result = vector_store.build_vector_store()

    assert result == chunk_count
    assert batch_sizes == expected_batches

    assert (
        mock_collection.upsert.call_count
        == len(expected_batches)
    )


def test_build_vector_store_stores_correct_data(
    chunks_file,
    mock_collection,
    monkeypatch,
):
    chunks = make_chunks(2)
    write_chunks(chunks_file, chunks)

    vectors = make_vectors(2)

    monkeypatch.setattr(
        vector_store,
        "generate_embeddings",
        Mock(return_value=vectors),
    )

    result = vector_store.build_vector_store()

    assert result == 2

    call_kwargs = mock_collection.upsert.call_args.kwargs

    assert call_kwargs["ids"] == [
        chunk["chunk_id"] for chunk in chunks
    ]

    assert call_kwargs["documents"] == [
        chunk["text"] for chunk in chunks
    ]

    assert call_kwargs["metadatas"] == [
        chunk["metadata"] for chunk in chunks
    ]

    assert call_kwargs["embeddings"] == vectors


def test_build_vector_store_does_not_upsert_failed_batch(
    chunks_file,
    mock_collection,
    monkeypatch,
):
    chunks = make_chunks(10)
    write_chunks(chunks_file, chunks)

    monkeypatch.setattr(
        vector_store,
        "generate_embeddings",
        Mock(
            side_effect=RuntimeError("Gemini API failed")
        ),
    )

    with pytest.raises(
        RuntimeError,
        match="Gemini API failed",
    ):
        vector_store.build_vector_store()

    mock_collection.upsert.assert_not_called()


def test_build_vector_store_stops_after_failed_batch(
    chunks_file,
    mock_collection,
    monkeypatch,
):
    chunks = make_chunks(11)
    write_chunks(chunks_file, chunks)

    generate_mock = Mock(
        side_effect=[
            make_vectors(10),
            RuntimeError("Gemini API failed"),
        ]
    )

    monkeypatch.setattr(
        vector_store,
        "generate_embeddings",
        generate_mock,
    )

    with pytest.raises(
        RuntimeError,
        match="Gemini API failed",
    ):
        vector_store.build_vector_store()

    assert generate_mock.call_count == 2
    assert mock_collection.upsert.call_count == 1

    first_batch = (
        mock_collection.upsert.call_args_list[0].kwargs
    )

    assert len(first_batch["ids"]) == 10


def test_build_vector_store_returns_zero_for_no_chunks(
    chunks_file,
    mock_collection,
):
    chunks_file.write_text("", encoding="utf-8")

    with pytest.raises(
        ValueError,
        match="No chunks found",
    ):
        vector_store.build_vector_store()

    mock_collection.upsert.assert_not_called()


# ============================================================
# main() Tests
# ============================================================

def test_main_runs_build_and_prints_summary(
    monkeypatch,
    mock_collection,
    capsys,
):
    build_mock = Mock(return_value=44)

    monkeypatch.setattr(
        vector_store,
        "build_vector_store",
        build_mock,
    )

    mock_collection.count.return_value = 44

    vector_store.main()

    output = capsys.readouterr().out

    build_mock.assert_called_once_with()
    mock_collection.count.assert_called_once_with()

    assert "Vector store generation completed." in output
    assert vector_store.EMBEDDING_MODEL in output
    assert str(vector_store.EMBEDDING_DIMENSIONS) in output
    assert "Chunks indexed: 44" in output
    assert "Collection count: 44" in output
    assert str(vector_store.VECTOR_DB_PATH) in output
