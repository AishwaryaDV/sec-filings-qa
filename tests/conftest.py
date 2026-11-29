import os

import psycopg
import pytest

from secqa.config import Settings


@pytest.fixture
def db_url():
    """The test database URL. Locally the test is skipped when no database is running
    (start one with `make db-up`); in CI (CI=true) a missing database fails the build."""
    url = os.environ.get("DATABASE_URL") or Settings().database_url
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.OperationalError as exc:
        if os.environ.get("CI"):
            raise
        pytest.skip(
            f"no database at {url.split('@')[-1]} ({exc.__class__.__name__}); run make db-up"
        )
    return url
