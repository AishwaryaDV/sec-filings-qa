import pytest
from eval.compare import latest

pytestmark = pytest.mark.unit


def test_latest_is_the_newest_run_not_the_last_name(tmp_path):
    for name in (
        "answers-tune-replay-20261201T120000",  # sorts last by name, but is the oldest
        "answers-tune-record-20261202T120000",
        "answers-tune-record-t2-20261203T120000",  # a repeat recording: left to variance.py
        "answers-holdout-record-20261207T120000",
    ):
        (tmp_path / name).mkdir()
    assert [p.name for p in latest(tmp_path)] == [
        "answers-tune-record-20261202T120000",
        "answers-holdout-record-20261207T120000",
    ]
