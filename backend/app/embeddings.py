"""Create local text embeddings with a Hugging Face Sentence Transformer."""

from typing import Sequence

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_DIMENSION = 384
EMBEDDING_BATCH_SIZE = 32
DEVICE = "cpu"

_model = None


def get_embedding_model():
    """Load the model once and reuse it for later requests."""
    global _model

    if _model is None:
        # Import lazily so modules can be imported without initializing PyTorch.
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(MODEL_NAME, device=DEVICE)

    return _model


def initialize_embedding_model() -> None:
    """Load model weights and run a small warm-up inference during API startup."""
    model = get_embedding_model()

    warmup_vectors = model.encode(
        ["embedding startup warmup"],
        batch_size=1,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )

    if len(warmup_vectors) != 1:
        raise RuntimeError("Embedding model startup warm-up returned an unexpected result.")

    if len(warmup_vectors[0]) != EMBEDDING_DIMENSION:
        raise RuntimeError(
            f"Expected {EMBEDDING_DIMENSION} dimensions during startup, "
            f"received {len(warmup_vectors[0])}."
        )


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    """Convert text strings into normalized 384-dimensional vectors."""
    if not texts:
        return []

    cleaned_texts = [text.strip() for text in texts]
    if any(not text for text in cleaned_texts):
        raise ValueError("Embedding input cannot contain empty text.")

    model = get_embedding_model()
    embeddings = model.encode(
        cleaned_texts,
        batch_size=EMBEDDING_BATCH_SIZE,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )

    if len(embeddings) != len(cleaned_texts):
        raise RuntimeError("The embedding model returned an unexpected number of vectors.")

    vectors: list[list[float]] = []
    for embedding in embeddings:
        vector = embedding.tolist() if hasattr(embedding, "tolist") else list(embedding)
        if len(vector) != EMBEDDING_DIMENSION:
            raise RuntimeError(
                f"Expected {EMBEDDING_DIMENSION} dimensions, received {len(vector)}."
            )
        vectors.append([float(value) for value in vector])

    return vectors
