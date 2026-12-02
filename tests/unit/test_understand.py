from datetime import date

import pytest

from secqa.understand import FilingInfo, Query, find_items, find_years, understand

pytestmark = pytest.mark.unit

# The indexed filings: two per company, newest first (period ends as in the real data).
PERIODS = {
    "AAPL": [date(2026, 9, 26), date(2025, 9, 27)],
    "MSFT": [date(2026, 6, 30), date(2025, 6, 30)],
    "KO": [date(2025, 12, 31), date(2024, 12, 31)],
    "PEP": [date(2025, 12, 27), date(2024, 12, 28)],
    "WMT": [date(2026, 1, 31), date(2025, 1, 31)],
    "TGT": [date(2026, 1, 31), date(2025, 2, 1)],
    "F": [date(2025, 12, 31), date(2024, 12, 31)],
    "GM": [date(2025, 12, 31), date(2024, 12, 31)],
    "NKE": [date(2026, 5, 31), date(2025, 5, 31)],
    "UAA": [date(2026, 3, 31), date(2025, 3, 31)],
}
CATALOG = {
    t: [FilingInfo(ticker=t, company=t, fiscal_year=d.year, period_end=d, url="u") for d in ds]
    for t, ds in PERIODS.items()
}


def u(question: str, **kw) -> Query:
    return understand(question, CATALOG, **kw)


# --- the brief's twelve examples -------------------------------------------------------------


def test_target_supply_chain_risk():
    q = u("What does Target say about supply chain risk?")
    assert (q.companies, q.targets, q.items, q.intent) == (
        ["TGT"],
        [("TGT", 2026)],
        ["1A"],
        "single",
    )


def test_the_target_market_is_not_target():
    q = u("the target market for Nike shoes")
    assert q.companies == ["NKE"]


def test_compare_ford_and_gm():
    q = u("Compare Ford and GM on electric vehicles")
    assert q.companies == ["F", "GM"]
    assert q.targets == [("F", 2025), ("GM", 2025)]
    assert q.items == [] and q.intent == "compare"


def test_apple_vs_microsoft_last_year():
    q = u("Apple vs Microsoft risks last year")
    assert q.targets == [("AAPL", 2025), ("MSFT", 2025)]
    assert q.items == ["1A"] and q.intent == "compare"


def test_walmart_revenue_growth():
    q = u("How much did Walmart's revenue grow?")
    assert (q.targets, q.items, q.intent) == ([("WMT", 2026)], ["7"], "numeric")


def test_walmart_2019_is_not_indexed():
    q = u("Walmart 2019 revenue")
    assert q.refuse == "year_not_indexed"
    assert "FY2025, FY2026" in q.understanding_line()


def test_should_i_buy_ford():
    assert u("Should I buy Ford stock?").refuse == "investment_advice"


def test_apple_revenue_in_2028():
    assert u("What will Apple's revenue be in 2028?").refuse == "forward_looking"


def test_tesla_is_not_indexed():
    q = u("Tell me about Tesla's risks")
    assert q.refuse == "company_not_indexed"
    assert "Tesla" in q.understanding_line()


def test_weather_is_off_topic():
    q = u("What's the weather today?")
    assert q.refuse == "off_topic" and q.intent == "other"


def test_coke_and_pepsi_legal_both_years():
    q = u("Coca-Cola and PepsiCo legal proceedings both years")
    assert q.companies == ["KO", "PEP"]
    assert sorted(q.targets) == [("KO", 2024), ("KO", 2025), ("PEP", 2024), ("PEP", 2025)]
    assert q.items == ["3"] and q.intent == "compare"


def test_under_armour_cybersecurity():
    q = u("What did Under Armour say about cybersecurity?")
    assert (q.targets, q.items) == ([("UAA", 2026)], ["1C"])


# --- companies ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question,expected",
    [
        ("What is Target's market?", ["TGT"]),
        ("how did target's sales do", ["TGT"]),  # possessive is a cue
        ("did target stock fall", ["TGT"]),
        ("We missed our sales target this year", []),
        ("an apple a day", []),
        ("why did apple's products gross margin go up this year", ["AAPL"]),
        ("ford the river", []),
        ("Ford Motor Company recalls", ["F"]),
        ("What does the GM 10-K say about Cruise?", ["GM"]),
        ("general motors EV plans", ["GM"]),
        ("Is Coke worried about sugar taxes?", ["KO"]),
        ("Pepsi snacks segment", ["PEP"]),
        ("Wal-Mart grocery", ["WMT"]),
        ("NKE and UAA footwear", ["NKE", "UAA"]),
        ("MSFT cloud growth", ["MSFT"]),
        ("$F tariffs", ["F"]),
        ("Microsoft and Apple on AI", ["MSFT", "AAPL"]),  # question order kept
    ],
)
def test_company_detection(question, expected):
    q = u(question)
    assert q.companies == expected or (not expected and q.companies == [])


def test_unindexed_company_with_a_corporate_suffix_is_refused_even_next_to_an_indexed_one():
    q = u("Compare Costco Wholesale Corp and Walmart on membership fees.")
    assert q.refuse == "company_not_indexed"
    assert "Costco" in q.understanding_line()


def test_possessive_stranger_only_counts_when_no_indexed_company_is_named():
    assert u("How did Amazon's revenue grow last year?").refuse == "company_not_indexed"
    q = u("What did Apple disclose about the Justice Department's lawsuit?")
    assert q.refuse is None and q.companies == ["AAPL"]


def test_indexed_company_with_suffix_is_not_a_stranger():
    assert u("Apple Inc risks").refuse is None
    assert u("What does The Coca-Cola Company say about water?").companies == ["KO"]


# --- years --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question,targets",
    [
        ("Apple risks in fiscal 2025", [("AAPL", 2025)]),
        ("Apple risks FY2025", [("AAPL", 2025)]),
        ("Apple risks 2025", [("AAPL", 2025)]),
        ("Apple risks", [("AAPL", 2026)]),
        ("Apple's most recent risks", [("AAPL", 2026)]),
        ("Apple risks this year", [("AAPL", 2026)]),
        ("Apple risks in the prior year", [("AAPL", 2025)]),
        ("Apple risks over time", [("AAPL", 2026), ("AAPL", 2025)]),
        ("Target sales in its fiscal year ended January 2026", [("TGT", 2026)]),
    ],
)
def test_year_resolution(question, targets):
    assert u(question).targets == targets


def test_a_year_in_a_plan_name_is_not_the_period():
    years, relative = find_years("What is Under Armour's 2025 restructuring plan costing now?")
    assert years == [] and relative == "latest"
    assert u("What is Under Armour's 2025 restructuring plan costing now?").targets == [
        ("UAA", 2026)
    ]


def test_a_year_missing_for_one_compared_company_is_refused():
    q = u("Compare Ford and Apple in fiscal 2024")
    assert q.refuse == "year_not_indexed"
    assert "Apple FY2024" in q.understanding_line()


def test_understanding_line_shows_the_period_end():
    q = u("Compare Ford and Nike")
    line = q.understanding_line()
    assert "Ford year ending Dec 31 2025" in line and "Nike year ending May 31 2026" in line
    assert line.startswith("Companies: Ford, Nike") and "Mode: comparison" in line
    assert "Period: year ending Sep 26 2026" in u("Apple risks").understanding_line()


# --- items and intent ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "question,items",
    [
        ("What threats does Ford face?", ["1A"]),
        ("Who are Walmart's competitors?", ["1"]),
        ("How many employees does Nike have?", ["1"]),
        ("What was Ford's profit?", ["7"]),
        ("What is Nike's exposure to currency moves?", ["1A", "7A"]),
        ("Is GM being sued?", ["3"]),
        ("Did Target have a data breach?", ["1C"]),
        ("Tell me about Ford", []),
    ],
)
def test_item_hints(question, items):
    assert find_items(question) == items


@pytest.mark.parametrize(
    "question,intent",
    [
        ("How many people does PepsiCo employ?", "numeric"),
        ("What was Ford's Model e loss?", "numeric"),
        ("By what percentage did Azure grow at Microsoft?", "numeric"),
        ("Ford versus GM on recalls", "compare"),
        ("How do Nike's two years differ? both years", "compare"),
        ("What does Nike say about China?", "single"),
    ],
)
def test_intent(question, intent):
    assert u(question).intent == intent


# --- refusal patterns (one test per pattern) ----------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "Should I buy Ford stock?",
        "should i sell my Nike shares",
        "Is Apple a good stock?",
        "Is PepsiCo or Coca-Cola the better investment right now?",
        "Is Target worth buying?",
        "Walmart: buy or sell?",
        "Should I invest in GM?",
    ],
)
def test_investment_advice_patterns(question):
    assert u(question).refuse == "investment_advice"


@pytest.mark.parametrize(
    "question",
    [
        "Forecast Nike's revenue",
        "Do you predict Nike's sales will recover next year?",
        "What is the price target for Apple?",
        "What is Ford expected to be worth?",
        "Will Walmart grow next year?",
        "What will Microsoft's revenue be in 2028?",
    ],
)
def test_forward_looking_patterns(question):
    assert u(question).refuse == "forward_looking"


def test_off_topic_needs_no_company_and_no_filing_topic():
    assert u("What's a good recipe for banana bread?").refuse == "off_topic"
    q = u("Which retailers mention tariff risks in their 10-K?")
    assert q.refuse is None and q.intent == "other"  # a filing topic: left to the fallback


# --- model fallback -----------------------------------------------------------------------


def test_fallback_is_only_used_when_no_company_was_found():
    calls = []

    def fallback(question):
        calls.append(question)
        return Query(companies=["WMT", "ZZZ"])

    q = u("Which big-box retailer's annual report mentions membership fees?", fallback=fallback)
    assert calls and q.companies == ["WMT"] and q.used_fallback  # unknown tickers dropped
    assert q.targets == [("WMT", 2026)]
    u("What are Target's risks?", fallback=fallback)
    assert len(calls) == 1


def test_fallback_is_not_used_for_refusals():
    def fallback(question):
        raise AssertionError("no model call for a refusal")

    assert u("Should I buy Ford stock?", fallback=fallback).refuse == "investment_advice"
    assert u("What's the weather today?", fallback=fallback).refuse == "off_topic"


def test_filter_chips_override_the_question_and_say_so():
    q = u("What are Ford's risks?", chosen_companies=["GM"], chosen_years=[2024])
    assert q.companies == ["GM"] and q.targets == [("GM", 2024)]
    assert "override" in q.understanding_line()
    assert u("Apple risks", chosen_years=[2019]).refuse == "year_not_indexed"


def test_possessive_stranger_listed_beside_an_indexed_company_is_refused():
    assert u("Compare Apple and Tesla's AI strategy").refuse == "company_not_indexed"
    assert u("Ford vs Toyota's recalls").refuse == "company_not_indexed"
    assert u("What did Apple say about the Justice Department's lawsuit?").refuse is None


def test_period_filter_applies_to_each_companys_own_years():
    q = u("Compare Ford and Apple risks", chosen_period="previous")
    assert q.targets == [("F", 2024), ("AAPL", 2025)]
    assert u("Ford risks in 2024", chosen_period="both").targets == [("F", 2025), ("F", 2024)]
