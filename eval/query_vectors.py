"""Saved query embeddings for the eval questions, so eval runs are identical on every machine.

    python -m eval.query_vectors   # recompute eval/query_vectors.json (after changing questions)

The embedding model's floating-point results differ slightly between CPUs (the development
machine is ARM, CI runners are x86). That is harmless for search quality, but two near-tied
passages can swap places, which changes the evidence order, which changes the prompt, which makes
a replayed answer miss its cache. The eval therefore embeds each question once, saves the vector
here, and every eval run (and the CI fixture build) uses the saved vector. Questions not in the
file are embedded live.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import numpy as np

PATH = Path(__file__).resolve().parent / "query_vectors.json"


class SavedQueryEmbedder:
    """Returns the saved vector for a known eval question, else embeds it live."""

    def __init__(self, path: Path = PATH, live=None) -> None:
        from secqa.embed import model_version

        self._live = live
        self._vectors: dict[str, np.ndarray] = {}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["model"] == model_version():
                self._vectors = {
                    q: np.frombuffer(base64.b64decode(v), "<f4") for q, v in data["vectors"].items()
                }

    def embed_query(self, question: str) -> np.ndarray:
        if question in self._vectors:
            return self._vectors[question]
        if self._live is None:
            from secqa.embed import Embedder

            self._live = Embedder()
        return self._live.embed_query(question)


def build(path: Path = PATH) -> int:
    from eval.questions import load_questions
    from secqa.embed import Embedder, model_version

    embedder = Embedder()
    vectors = {
        q.question: base64.b64encode(
            np.asarray(embedder.embed_query(q.question), "<f4").tobytes()
        ).decode()
        for q in load_questions()
    }
    path.write_text(
        json.dumps({"model": model_version(), "vectors": vectors}, indent=1) + "\n",
        encoding="utf-8",
    )
    return len(vectors)


if __name__ == "__main__":
    print(f"saved {build()} query vectors to {PATH.name}")
    sys.exit(0)
