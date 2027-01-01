import numpy as np
import pytest

from app import embeddings


class FakeEmbeddingModel:
    def encode(self, texts, **kwargs):
        assert kwargs["normalize_embeddings"] is True
        assert kwargs["convert_to_numpy"] is True
        return np.ones((len(texts), embeddings.EMBEDDING_DIMENSION), dtype=np.float32)


def test_embed_texts_returns_one_384_dimension_vector_per_text(monkeypatch):
    monkeypatch.setattr(embeddings, "_model", FakeEmbeddingModel())

    vectors = embeddings.embed_texts(["First document chunk", "Second document chunk"])

    assert len(vectors) == 2
    assert len(vectors[0]) == 384
    assert all(isinstance(value, float) for value in vectors[0])


def test_embed_texts_returns_empty_list_for_empty_input():
    assert embeddings.embed_texts([]) == []


def test_embed_texts_rejects_empty_string(monkeypatch):
    monkeypatch.setattr(embeddings, "_model", FakeEmbeddingModel())

    with pytest.raises(ValueError, match="empty text"):
        embeddings.embed_texts(["valid text", "   "])


def test_embedding_model_rejects_unexpected_dimension(monkeypatch):
    class WrongDimensionModel:
        def encode(self, texts, **kwargs):
            return np.ones((len(texts), 10), dtype=np.float32)

    monkeypatch.setattr(embeddings, "_model", WrongDimensionModel())

    with pytest.raises(RuntimeError, match="Expected 384 dimensions"):
        embeddings.embed_texts(["sample text"])
