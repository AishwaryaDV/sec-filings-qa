"""The same Q&A built the standard LangChain way, as a measured comparison (DECISIONS.md:
"Frameworks (LangChain)"). It never serves users and the product does not import it.

What it is: a typical LangChain RAG chain, as the LangChain docs build one.
- Store: ``langchain_postgres.PGVector`` (its own tables in the same Postgres), loaded with the same
  2,900 passages and the same stored embeddings as the product, so the comparison is about the
  pipeline, not the data.
- Retriever: LangChain's hybrid, an ``EnsembleRetriever`` of ``BM25Retriever`` (keywords) and the
  vector store (meaning), equal weights, 6 passages.
- Chain: ``{context, question} | ChatPromptTemplate | chat model | StrOutputParser``. The prompt
  carries the same rules (use only the context, cite [n], quote figures, say when it isn't there).
- Model: the same model through the same client (``ClientChatModel`` wraps ``LLMClient``), so the
  LLM call, its cache and its cost accounting are identical.

What it leaves out, on purpose, because a standard chain does not have them: question
understanding (company/year/section detection and code refusals), metadata filters,
per-company search, the JSON contracts, citation and number validation, the calculator and the
retry.
"""

from __future__ import annotations

from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.documents import Document
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda, RunnablePassthrough

COLLECTION = "secqa_langchain"
K = 6

PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You answer questions using only the numbered context below, which comes from SEC "
            "annual reports (Form 10-K). Every claim ends with a citation such as [1]. Quote "
            "figures exactly as written. If the context does not contain the answer, say that "
            "the filings provided do not contain it. Never give investment advice or "
            "predictions.\n\nContext:\n{context}",
        ),
        ("human", "{question}"),
    ]
)


class ClientChatModel(BaseChatModel):
    """A LangChain chat model over the product's LLMClient: same backend, cache and call log."""

    client: Any
    usage: dict[str, int] = {}

    @property
    def _llm_type(self) -> str:
        return "secqa-llm-client"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        roles = {"system": "system", "human": "user", "ai": "assistant"}
        neutral = [{"role": roles[m.type], "content": m.content} for m in messages]
        result = self.client.generate(neutral)
        for key in ("input_tokens", "output_tokens"):
            self.usage[key] = self.usage.get(key, 0) + getattr(result.usage, key)
        self.usage["calls"] = self.usage.get("calls", 0) + 1
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=result.text or ""))]
        )


def documents(conn) -> list[Document]:
    rows = conn.execute(
        "SELECT id, ticker, fiscal_year, item, text FROM chunks ORDER BY id"
    ).fetchall()
    return [
        Document(
            page_content=text,
            metadata={"chunk_id": cid, "ticker": t, "fiscal_year": y, "item": item},
        )
        for cid, t, y, item, text in rows
    ]


class StoredQueryEmbeddings:
    """LangChain Embeddings that use the product's query embedder (saved vectors for the eval
    questions, live otherwise), so both pipelines search with identical query vectors."""

    def __init__(self, embedder) -> None:
        self._embedder = embedder

    def embed_query(self, text: str) -> list[float]:
        return [float(x) for x in self._embedder.embed_query(text)]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError("passages are loaded with their stored embeddings")


def load_store(conn, database_url: str, embedder):
    """The PGVector store, filled once from the chunks table with the stored embeddings."""
    from langchain_postgres import PGVector

    store = PGVector(
        embeddings=StoredQueryEmbeddings(embedder),
        connection=database_url.replace("postgresql://", "postgresql+psycopg://", 1),
        collection_name=COLLECTION,
        use_jsonb=True,
    )
    (count,) = conn.execute(
        """SELECT count(*) FROM langchain_pg_embedding e
           JOIN langchain_pg_collection c ON c.uuid = e.collection_id WHERE c.name = %s""",
        (COLLECTION,),
    ).fetchone()
    if count == 0:
        rows = conn.execute(
            "SELECT id, ticker, fiscal_year, item, text, embedding FROM chunks ORDER BY id"
        ).fetchall()
        store.add_embeddings(
            texts=[r[4] for r in rows],
            embeddings=[[float(x) for x in r[5]] for r in rows],
            metadatas=[
                {"chunk_id": r[0], "ticker": r[1], "fiscal_year": r[2], "item": r[3]} for r in rows
            ],
            ids=[str(r[0]) for r in rows],
        )
    return store


def build_chain(conn, database_url: str, embedder, chat: ClientChatModel):
    from langchain_classic.retrievers import EnsembleRetriever
    from langchain_community.retrievers import BM25Retriever

    vector = load_store(conn, database_url, embedder).as_retriever(search_kwargs={"k": K})
    keyword = BM25Retriever.from_documents(documents(conn), k=K)
    retriever = EnsembleRetriever(retrievers=[keyword, vector], weights=[0.5, 0.5])

    def top(docs: list[Document]) -> list[Document]:
        return docs[:K]

    def context(docs: list[Document]) -> str:
        return "\n\n".join(f"[{i}] {d.page_content}" for i, d in enumerate(docs, 1))

    retrieve = retriever | RunnableLambda(top)
    answer = (
        {
            "context": RunnableLambda(lambda x: context(x["docs"])),
            "question": lambda x: x["question"],
        }
        | PROMPT
        | chat
        | StrOutputParser()
    )
    return RunnablePassthrough.assign(docs=lambda x: retrieve.invoke(x["question"])).assign(
        answer=answer
    )
