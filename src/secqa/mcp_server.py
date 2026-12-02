"""The MCP server: B's search for Claude Desktop, Cursor or any MCP client (brief: M10).

    secqa-mcp            # stdio; see the README for the client config

Three read-only tools:
- ``list_companies``: the indexed companies and their fiscal years with period end dates.
- ``search_filings(query, company?, year?, item?, k=5)``: the same understanding and search as the
  web app (filters, per-company search for comparisons); company, year and item override what is
  detected in the query. Returns each passage with its label and sec.gov link.
- ``get_section(company, year, item)``: one item of one filing, in order, with its word count.

No model call happens here: the client's own model reads the passages and writes the answer.
Company, year and item are checked against what is indexed; an unknown value is a tool error
that lists the valid ones. Built the same way as Project A's server (mcp 2.3, ``MCPServer``).
"""

from __future__ import annotations

from functools import lru_cache

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from secqa import retrieve, store
from secqa.companies import Company, load_companies
from secqa.config import Settings, load_config
from secqa.parse import INDEXED_ITEMS
from secqa.understand import Catalog, load_catalog, understand

MAX_K = 10


@lru_cache(maxsize=1)
def _embedder():
    from secqa.embed import Embedder

    return Embedder()


def resolve_company(name: str, companies: list[Company]) -> Company:
    wanted = name.strip().lower()
    for c in companies:
        if wanted in {c.ticker.lower(), c.name.lower(), *(a.lower() for a in c.aliases)}:
            return c
    listing = ", ".join(f"{c.aliases[0]} ({c.ticker})" for c in companies)
    raise ToolError(f"Unknown company {name!r}. Indexed companies: {listing}")


def check_year(company: Company, year: int, catalog: Catalog) -> None:
    years = sorted(f.fiscal_year for f in catalog.get(company.ticker, []))
    if year not in years:
        listed = ", ".join(str(y) for y in years)
        raise ToolError(
            f"{company.aliases[0]} fiscal year {year} is not indexed. Indexed: {listed}"
        )


def check_item(item: str) -> str:
    normalised = item.strip().upper().removeprefix("ITEM").strip()
    if normalised not in INDEXED_ITEMS:
        listing = ", ".join(f"{k} ({v})" for k, v in INDEXED_ITEMS.items())
        raise ToolError(f"Item {item!r} is not indexed. Indexed items: {listing}")
    return normalised


def build_server(settings: Settings | None = None) -> MCPServer:
    settings = settings or Settings()
    companies = load_companies()
    retrieval_settings = load_config().retrieval
    mcp = MCPServer("sec-filings-qa")

    @mcp.tool(
        name="list_companies",
        description="List the companies whose 10-K filings are indexed, with each indexed fiscal "
        "year and its period end date.",
    )
    def list_companies() -> str:
        with store.connect(settings.database_url) as conn:
            catalog = load_catalog(conn)
        lines = []
        for c in companies:
            years = ", ".join(
                f"FY{f.fiscal_year} (year ending {f.period_end.isoformat()})"
                for f in sorted(catalog.get(c.ticker, []), key=lambda f: f.fiscal_year)
            )
            lines.append(f"{c.name} ({c.ticker}): {years}")
        return "\n".join(lines)

    @mcp.tool(
        name="search_filings",
        description="Search the indexed 10-K filings (Items 1, 1A, 1C, 3, 7, 7A) and return the "
        "most relevant passages, each with its company, fiscal year, section and a sec.gov link. "
        "Companies, years and sections are detected from the query; pass company, year or item "
        "to set them. Name two companies to compare them. Answer only from the passages and "
        "cite their links.",
    )
    def search_filings(
        query: str,
        company: str | None = None,
        year: int | None = None,
        item: str | None = None,
        k: int = 5,
    ) -> str:
        if not query.strip():
            raise ToolError("query is empty")
        k = max(1, min(int(k), MAX_K))
        with store.connect(settings.database_url) as conn:
            catalog = load_catalog(conn)
            chosen = [resolve_company(company, companies)] if company else None
            if chosen and year is not None:
                check_year(chosen[0], year, catalog)
            q = understand(
                query,
                catalog,
                companies,
                chosen_companies=[c.ticker for c in chosen] if chosen else None,
                chosen_years=[year] if year is not None else None,
            )
            if q.refuse in ("company_not_indexed", "year_not_indexed"):
                raise ToolError(q.understanding_line().removeprefix("Refused: "))
            if item:
                q.items = [check_item(item)]
            # Advice or forecast wording is fine here: the client's model decides how to answer;
            # the search still returns what the filings say.
            if q.refuse or not q.targets:
                q = q.model_copy(update={"refuse": None})
            settings_k = retrieval_settings.model_copy(update={"k_single": k, "k_per_company": k})
            found = retrieve.retrieve(
                conn, q, query, _embedder().embed_query(query), settings_k
            ).evidence[: k * max(len(q.targets), 1)]
        if not found:
            return "No passages found."
        header = q.understanding_line() if q.targets else "Searched all companies"
        parts = [f"{header}\n"]
        for n, e in enumerate(found, 1):
            body = e.text.split("\n", 1)[1] if "\n" in e.text else e.text
            parts.append(f"[{n}] {e.label}\n{body}\nSource: {e.url}\n")
        return "\n".join(parts)

    @mcp.tool(
        name="get_section",
        description="Return one section (item) of one company's 10-K in order, with its total "
        "word count. Items: 1 Business, 1A Risk Factors, 1C Cybersecurity, 3 Legal Proceedings, "
        "7 MD&A, 7A Market Risk.",
    )
    def get_section(company: str, year: int, item: str) -> str:
        c = resolve_company(company, companies)
        item_id = check_item(item)
        with store.connect(settings.database_url) as conn:
            check_year(c, year, load_catalog(conn))
            chunks = store.section_chunks(conn, c.ticker, year, item_id)
        if not chunks:
            return f"{c.name} FY{year} has no Item {item_id} text indexed."
        # Neighbouring passages share one paragraph (the chunk overlap); print it once.
        texts: list[str] = []
        for ch in chunks:
            paragraphs = ch["text"].split("\n")
            if texts and paragraphs and texts[-1].split("\n")[-1] == paragraphs[0]:
                paragraphs = paragraphs[1:]
            texts.append("\n".join(paragraphs))
        words = sum(len(t.split()) for t in texts)
        head = chunks[0]
        out = [
            f"{c.name} 10-K, FY{year} (year ending {head['period_end']}), Item {item_id} "
            f"{head['item_title']}: {len(chunks)} passages, {words} words. Source: {head['url']}",
            "",
        ]
        out += [t for t in texts if t]
        return "\n\n".join(out)

    return mcp


def main() -> None:
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
