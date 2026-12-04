from pathlib import Path

import pytest

from review_pilot.diff.parser import parse_unified_diff

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_diff_text() -> str:
    return (FIXTURES / "sample.diff").read_text(encoding="utf-8")


@pytest.fixture
def sample_files(sample_diff_text):
    return parse_unified_diff(sample_diff_text)


@pytest.fixture
def db_file(sample_files):
    return next(f for f in sample_files if f.path == "app/db.py")
