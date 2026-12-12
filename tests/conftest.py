import pytest

from data_guardrails.demo import build_demo_db


@pytest.fixture(scope="session")
def demo_db(tmp_path_factory):
    return build_demo_db(tmp_path_factory.mktemp("db") / "demo.duckdb")
