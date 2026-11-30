import pytest

from secqa.companies import Company, by_ticker, load_companies

pytestmark = pytest.mark.unit


def test_ten_companies_in_five_pairs():
    companies = load_companies()
    assert len(companies) == 10
    pairs = {}
    for c in companies:
        pairs.setdefault(c.pair, []).append(c.ticker)
    assert sorted(len(v) for v in pairs.values()) == [2, 2, 2, 2, 2]


def test_lookup_by_ticker_is_case_insensitive():
    assert by_ticker("tgt").cik == "0000027419"
    with pytest.raises(KeyError, match="indexed"):
        by_ticker("TSLA")


def test_cik_must_be_ten_digits():
    with pytest.raises(ValueError):
        Company(name="x", ticker="X", cik="320193", pair="p", aliases=[])
