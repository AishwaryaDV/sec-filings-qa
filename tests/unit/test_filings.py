import json
from datetime import date
from pathlib import Path

import pytest

from secqa.companies import by_ticker
from secqa.edgar import EdgarClient, RateLimiter
from secqa.filings import document_url, download, select_annual_reports, submissions_url

pytestmark = pytest.mark.unit
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "submissions_AAPL.json"
APPLE = by_ticker("AAPL")


def real_submissions():
    """Apple's real submissions data (trimmed): 12 annual 10-Ks and 6 other filings."""
    return json.loads(FIXTURE.read_text())


def with_extra_rows(submissions, rows):
    """The real data plus clearly added rows, to test forms the real data does not contain."""
    recent = submissions["filings"]["recent"]
    for row in rows:
        for key in recent:
            recent[key].append(row.get(key, ""))
    return submissions


def test_picks_the_two_newest_annual_reports():
    chosen = select_annual_reports(real_submissions(), APPLE)
    assert [c.period_end for c in chosen] == [date(2026, 9, 26), date(2025, 9, 27)]
    assert [c.fiscal_year for c in chosen] == [2026, 2025]
    assert all(c.form == "10-K" for c in chosen)


def test_ignores_amendments_and_transition_reports():
    newer = {"filingDate": "2026-12-15", "reportDate": "2026-12-31"}
    added = [
        {**newer, "form": "10-K/A", "accessionNumber": "X-1", "primaryDocument": "a.htm"},
        {**newer, "form": "10-KT", "accessionNumber": "X-2", "primaryDocument": "t.htm"},
    ]
    chosen = select_annual_reports(with_extra_rows(real_submissions(), added), APPLE)
    assert [c.accession for c in chosen] == ["0000320193-26-000026", "0000320193-25-000079"]


def test_builds_the_sec_urls():
    chosen = select_annual_reports(real_submissions(), APPLE)[0]
    assert chosen.url == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm"
    )
    assert submissions_url("0000320193") == "https://data.sec.gov/submissions/CIK0000320193.json"
    assert document_url("0000037996", "0000037996-26-000015", "f.htm").startswith(
        "https://www.sec.gov/Archives/edgar/data/37996/000003799626000015/"
    )


def test_too_few_annual_reports_is_an_error_not_a_silent_gap():
    data = real_submissions()
    recent = data["filings"]["recent"]
    keep = [i for i, f in enumerate(recent["form"]) if f != "10-K"][:3]
    data["filings"]["recent"] = {k: [v[i] for i in keep] for k, v in recent.items()}
    with pytest.raises(ValueError, match="only 0 10-K"):
        select_annual_reports(data, APPLE)


def test_second_download_run_makes_no_requests(tmp_path):
    responses = {
        submissions_url(APPLE.cik): FIXTURE.read_bytes(),
    }
    for ref in select_annual_reports(real_submissions(), APPLE):
        responses[ref.url] = f"<html>{ref.accession}</html>".encode()
    calls = []

    def transport(url, headers):
        calls.append(url)
        return 200, {}, responses[url]

    def make_client():
        limiter = RateLimiter(rate=1000, sleep=lambda s: None)
        return EdgarClient("Jane Doe jane@example.com", transport=transport, limiter=limiter)

    first = download(APPLE, make_client(), tmp_path)
    assert len(calls) == 3  # submissions + two filings
    second_client = make_client()
    second = download(APPLE, second_client, tmp_path)
    assert second_client.requests_made == 0
    assert [f.sha256 for f in first] == [f.sha256 for f in second]
    assert Path(first[0].raw_path) == tmp_path / "AAPL" / "0000320193-26-000026.htm"
