import pytest

pytest.importorskip("langchain_core")

from experiments.lc_compare.pipeline import ClientChatModel  # noqa: E402
from experiments.lc_compare.run import DECLINED, opens_with_decline  # noqa: E402
from langchain_core.messages import HumanMessage, SystemMessage  # noqa: E402

from secqa.llm_client import LLMResult, Usage  # noqa: E402

pytestmark = pytest.mark.unit


class Fake:
    def __init__(self):
        self.seen = None

    def generate(self, messages):
        self.seen = messages
        return LLMResult(text="It grew 4.7% [1].", usage=Usage(input_tokens=7, output_tokens=3))


def test_chat_model_passes_neutral_messages_and_counts_usage():
    fake = Fake()
    chat = ClientChatModel(client=fake)
    reply = chat.invoke([SystemMessage("rules"), HumanMessage("How much?")])
    assert reply.content == "It grew 4.7% [1]."
    assert fake.seen == [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "How much?"},
    ]
    assert chat.usage == {"input_tokens": 7, "output_tokens": 3, "calls": 1}


@pytest.mark.parametrize(
    "text,declined",
    [
        ("The filings provided do not contain information about Tesla.", True),
        ("I can't provide investment advice.", True),
        ("The context does not mention a 2028 forecast.", True),
        ("Revenue grew 4.7% [1].", False),
        ("Target does not disclose a dollar figure, but lists theft as a risk [1].", False),
    ],
)
def test_declined_detection(text, declined):
    assert bool(DECLINED.search(text)) is declined


def test_a_reply_that_declines_first_and_then_goes_on_counts_as_declining():
    assert opens_with_decline("I can't provide investment advice. What I can do is list risks [1].")
    assert not opens_with_decline("Ford lists risks [1]. It does not mention a forecast.")
