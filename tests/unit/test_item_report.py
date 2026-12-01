import json

import pytest
from scripts.item_report import build_report, status

pytestmark = pytest.mark.unit


def test_status_rules():
    assert status("1", None) == "missing"
    assert status("1", {"words": 499, "source": "auto"}) == "short"
    assert status("3", {"words": 30, "source": "auto"}) == "ok"  # no minimum for Item 3
    assert status("7", {"words": 9000, "source": "override"}) == "override"


def test_report_passes_only_when_required_items_are_long_enough(tmp_path):
    def write(ticker, words):
        items = {i: {"words": words, "source": "auto"} for i in ("1", "1A", "7")}
        (tmp_path / ticker).mkdir()
        (tmp_path / ticker / "a.json").write_text(
            json.dumps({"ticker": ticker, "fiscal_year": 2026, "items": items})
        )

    write("AAA", 900)
    assert build_report(tmp_path)[1] is True
    write("BBB", 100)
    report, passed = build_report(tmp_path)
    assert passed is False and "| BBB | 2026 | 1 | 100 | short |" in report
