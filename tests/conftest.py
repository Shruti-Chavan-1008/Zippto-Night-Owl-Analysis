import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(scope="session")
def ctx():
    """Full pipeline on the real dataset (about 10 seconds, built once per test session)."""
    from src import pipeline
    return pipeline.build_context()


@pytest.fixture(scope="session")
def sql_results():
    from src import sql_runner
    return sql_runner.run_all(save=False)
