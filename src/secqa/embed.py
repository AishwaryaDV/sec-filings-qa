"""Local embeddings with BAAI/bge-small-en-v1.5 through fastembed (ONNX, runs on CPU).

Facts from the model card (https://huggingface.co/BAAI/bge-small-en-v1.5, read 2026-12-01):
384 dimensions, 512-token input, cosine similarity on normalised vectors, and queries (not
passages) get the instruction prefix below. fastembed's ``query_embed`` does NOT add that prefix
for this model (checked: it returns the same vector as ``embed``), so ``embed_query`` adds it.

The model name and fastembed version are recorded in the ``meta`` table; if they change, every
chunk must be re-embedded (``ingest --step embed --force``).
"""

from __future__ import annotations

import importlib.metadata
from collections.abc import Iterable, Iterator
from pathlib import Path

import numpy as np

MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
BATCH_SIZE = 64
CACHE_DIR = Path("data/models")


def model_version() -> str:
    """What the meta table records: re-embed everything when this changes."""
    return f"{MODEL_NAME} via fastembed {importlib.metadata.version('fastembed')}"


class Embedder:
    def __init__(self, cache_dir: Path = CACHE_DIR) -> None:
        from fastembed import TextEmbedding  # lazy: slow import, and tests use fakes
        from tokenizers import Tokenizer

        self._model = TextEmbedding(MODEL_NAME, cache_dir=str(cache_dir))
        # The model's own tokenizer, without its 512-token truncation, so counts are exact.
        self._tokenizer = Tokenizer.from_str(self._model.model.tokenizer.to_str())
        self._tokenizer.no_truncation()
        self._tokenizer.no_padding()

    def count_tokens(self, text: str) -> int:
        """Tokens the model sees for ``text``, including its [CLS] and [SEP] markers."""
        return len(self._tokenizer.encode(text).ids)

    def embed_passages(self, texts: Iterable[str]) -> Iterator[np.ndarray]:
        """Normalised 384-d vectors for chunk texts (no prefix), in batches of 64."""
        for vector in self._model.embed(list(texts), batch_size=BATCH_SIZE):
            yield _normalise(vector)

    def embed_query(self, question: str) -> np.ndarray:
        """Normalised vector for a search query, with the model card's instruction prefix."""
        return _normalise(next(iter(self._model.embed([QUERY_PREFIX + question]))))


def _normalise(vector: np.ndarray) -> np.ndarray:
    vector = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm else vector
