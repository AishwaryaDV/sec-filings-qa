"""Drive the MCP server through the real MCP client over stdio, as Claude Desktop or Cursor
would (the same approach as Project A). Needs indexed chunks: the full local index, or the CI
fixture index (CI loads it before the tests)."""

from __future__ import annotations

import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


@pytest.fixture
def indexed(db_url):
    with psycopg.connect(db_url) as conn:
        try:
            (count,) = conn.execute("SELECT count(*) FROM chunks").fetchone()
        except psycopg.errors.UndefinedTable:
            count = 0
    if not count:
        if os.environ.get("CI"):
            raise AssertionError("no chunks indexed; CI must load eval/ci_fixture first")
        pytest.skip("no chunks indexed; run make ingest")
    return db_url


@asynccontextmanager
async def connect(db_url):
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "secqa.mcp_server"],
        cwd=str(ROOT),
        env={**os.environ, "DATABASE_URL": db_url},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def text(result) -> str:
    return "\n".join(c.text for c in result.content if getattr(c, "text", None))


async def test_tools_and_results(indexed):
    async with connect(indexed) as session:
        tools = await session.list_tools()
        assert {t.name for t in tools.tools} == {"list_companies", "search_filings", "get_section"}

        companies = text(await session.call_tool("list_companies", {}))
        assert "Walmart Inc. (WMT): FY2025 (year ending 2025-01-31)" in companies

        found = await session.call_tool(
            "search_filings", {"query": "Compare Ford and GM on electric vehicles", "k": 3}
        )
        body = text(found)
        assert not found.is_error and "Companies: Ford, General Motors" in body
        assert "Ford Motor Company 10-K" in body and "General Motors Company 10-K" in body
        assert body.count("Source: https://www.sec.gov/") == 6  # 3 per company, each linked

        section = text(
            await session.call_tool(
                "get_section", {"company": "Target", "year": 2026, "item": "1C"}
            )
        )
        assert section.startswith("Target Corporation 10-K, FY2026") and " words." in section


async def test_unknown_values_are_errors_listing_the_valid_ones(indexed):
    async with connect(indexed) as session:
        bad_company = await session.call_tool(
            "get_section", {"company": "Tesla", "year": 2025, "item": "1A"}
        )
        assert bad_company.is_error and "Indexed companies: Apple (AAPL)" in text(bad_company)
        bad_year = await session.call_tool(
            "get_section", {"company": "WMT", "year": 2019, "item": "1A"}
        )
        assert bad_year.is_error and "Indexed: 2025, 2026" in text(bad_year)
        bad_item = await session.call_tool(
            "get_section", {"company": "WMT", "year": 2025, "item": "8"}
        )
        assert bad_item.is_error and "1A (Risk Factors)" in text(bad_item)
        stranger = await session.call_tool("search_filings", {"query": "Tesla's battery risks"})
        assert stranger.is_error and "Tesla" in text(stranger)
