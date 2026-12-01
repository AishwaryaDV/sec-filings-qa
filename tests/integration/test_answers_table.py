import pytest

from secqa import store
from secqa.answer import AnswerResult
from secqa.understand import Query

pytestmark = pytest.mark.integration


def test_answers_and_feedback_round_trip(db_url):
    with store.connect(db_url) as conn:
        store.ensure_answers(conn)
        result = AnswerResult(
            question="TEST-ANSWERS: Should I buy Ford stock?",
            query=Query(companies=["F"], refuse="investment_advice"),
            kind="refusal",
            response={"answerable": False, "refusal_reason": "investment_advice"},
        )
        answer_id = store.save_answer(conn, result)
        store.save_feedback(conn, answer_id, helpful=False, comment="too cautious")
        row = conn.execute(
            "SELECT question, query->>'refuse', response->>'refusal_reason', evidence_ids, "
            "prompt_hash FROM answers WHERE id = %s",
            (answer_id,),
        ).fetchone()
        assert row[1:4] == ("investment_advice", "investment_advice", [])
        assert row[4] == result.prompt_hash
        (count,) = conn.execute(
            "SELECT count(*) FROM feedback WHERE answer_id = %s", (answer_id,)
        ).fetchone()
        assert count == 1
        conn.execute("DELETE FROM answers WHERE id = %s", (answer_id,))  # cascades to feedback
