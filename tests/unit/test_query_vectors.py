import base64
import json

import numpy as np
import pytest
from eval.query_vectors import SavedQueryEmbedder

from secqa.embed import model_version

pytestmark = pytest.mark.unit


class Live:
    def __init__(self):
        self.asked = []

    def embed_query(self, question):
        self.asked.append(question)
        return np.ones(3, dtype=np.float32)


def write(path, model, vectors):
    encoded = {
        q: base64.b64encode(np.asarray(v, "<f4").tobytes()).decode() for q, v in vectors.items()
    }
    path.write_text(json.dumps({"model": model, "vectors": encoded}))


def test_saved_vectors_are_used_and_others_embedded_live(tmp_path):
    path = tmp_path / "v.json"
    write(path, model_version(), {"Known?": [0.5, 0.25, 0.0]})
    live = Live()
    emb = SavedQueryEmbedder(path, live=live)
    assert emb.embed_query("Known?").tolist() == [0.5, 0.25, 0.0]
    assert emb.embed_query("New?").tolist() == [1.0, 1.0, 1.0] and live.asked == ["New?"]


def test_vectors_from_another_model_are_ignored(tmp_path):
    path = tmp_path / "v.json"
    write(path, "some-other-model", {"Known?": [0.5, 0.25, 0.0]})
    live = Live()
    SavedQueryEmbedder(path, live=live).embed_query("Known?")
    assert live.asked == ["Known?"]


def test_the_committed_file_covers_every_eval_question():
    from eval.query_vectors import PATH
    from eval.questions import load_questions

    saved = json.loads(PATH.read_text())["vectors"]
    assert {q.question for q in load_questions()} <= set(saved)
