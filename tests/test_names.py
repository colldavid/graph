import pytest

from deshgraph.names import compatible, exact, org_key, parse_name


@pytest.mark.parametrize(
    "raw, first, middles, last",
    [
        ("Robert J. Smith", "robert", ("j",), "smith"),
        ("Smith, Robert J.", "robert", ("j",), "smith"),
        ("Dr. Tomás Álvarez Jr.", "tomas", (), "alvarez"),
        ("Anna van der Berg", "anna", (), "van der berg"),
        ("R. Smith", "r", (), "smith"),
        ("Smith", "", (), "smith"),
    ],
)
def test_parse(raw, first, middles, last):
    p = parse_name(raw)
    assert (p.first, p.middles, p.last) == (first, middles, last)


@pytest.mark.parametrize(
    "a, b",
    [
        ("Rob Smith", "Robert J. Smith"),
        ("R. Smith", "Robert Smith"),
        ("Bill Okafor", "William Okafor"),
        ("Tomas Alvarez", "Tomás Alvarez"),
        ("Hiro Tanaka", "Hiroshi Tanaka"),
        ("Maria Garcia-Lopez", "Maria Lopez"),
    ],
)
def test_compatible(a, b):
    assert compatible(a, b)[0]


@pytest.mark.parametrize(
    "a, b, reason",
    [
        ("Robert Smith", "Roberta Smith", "different first names"),
        ("Robert J. Smith", "Robert K. Smith", "different middle initials"),
        ("Robert Smith", "Robert Smyth", "different last names"),
        ("J. Smith", "K. Smith", "different initials"),
    ],
)
def test_incompatible(a, b, reason):
    ok, why = compatible(a, b)
    assert not ok and why == reason


def test_exact():
    assert exact("Lee Novak", "lee  novak")
    assert not exact("Lee Novak", "L. Novak")


def test_org_key():
    assert org_key("Halden Membranes, Inc.") == org_key("Halden Membranes") == "halden membranes"
