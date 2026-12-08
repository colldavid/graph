from pathlib import Path

import pytest

from deshgraph.config import load_config
from deshgraph.store import Link, load_dataset

HERE = Path(__file__).parent
REPO = HERE.parent
DEMO = REPO / "data" / "fixtures" / "demo"


@pytest.fixture(scope="session")
def cfg():
    """Frozen copy of the starting values, pinned to 2026. Recalibration never touches it."""
    return load_config(HERE / "scoring_test.yaml")


@pytest.fixture(scope="session")
def demo():
    return load_dataset(DEMO)


def link(a, b, link_type, year, n=None, source="openalex", proof=None):
    return Link(a, b, source, link_type, year, n, proof or f"{link_type}-{a}-{b}-{year}-{n}")
