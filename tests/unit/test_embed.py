import numpy as np
import pytest

from secqa import embed

pytestmark = pytest.mark.unit


class FakeModel:
    def __init__(self):
        self.seen = []

    def embed(self, texts, batch_size=None):
        self.seen.append((list(texts), batch_size))
        for _ in self.seen[-1][0]:
            yield np.array([3.0, 4.0])


def fake_embedder():
    e = embed.Embedder.__new__(embed.Embedder)  # skip loading the real model
    e._model = FakeModel()
    return e


def test_queries_get_the_model_card_prefix_and_passages_do_not():
    e = fake_embedder()
    e.embed_query("supply chain risk")
    list(e.embed_passages(["Target lists supply chain risk."]))
    assert e._model.seen[0][0] == [embed.QUERY_PREFIX + "supply chain risk"]
    assert e._model.seen[1] == (["Target lists supply chain risk."], embed.BATCH_SIZE)


def test_vectors_are_normalised():
    v = fake_embedder().embed_query("q")
    assert np.isclose(np.linalg.norm(v), 1.0) and v.dtype == np.float32


def test_model_version_names_the_model():
    assert embed.model_version().startswith("BAAI/bge-small-en-v1.5 via fastembed ")
