"""Section 8 of the handoff, as tests, plus the properties every weight must keep."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from deshgraph.score import combine, directed_weights, score_item, score_pairs
from deshgraph.store import Link, Org, Rating

from .conftest import link


def weight(links, cfg, orgs=None):
    edges = score_pairs(links, cfg, orgs)
    assert len(edges) == 1
    return next(iter(edges.values())).weight


# --- The brief's checks (section 8) -----------------------------------------


def test_patent_five_years_ago_plus_linkedin(cfg):
    w = weight([link("P1", "P2", "coinventor", 2021, 3, "patentsview"), link("P1", "P2", "linkedin", 2015, source="linkedin")], cfg)
    assert w == pytest.approx(0.325)


def test_ten_papers_this_year_hit_the_cap(cfg):
    papers = [link("P1", "P2", "coauthor", 2026, 4, proof=f"W{i}") for i in range(10)]
    assert weight(papers, cfg) == pytest.approx(0.80)


def test_one_patent_and_one_paper_this_year(cfg):
    w = weight([link("P1", "P2", "coinventor", 2026, 2, "patentsview"), link("P1", "P2", "coauthor", 2026, 5)], cfg)
    assert w == pytest.approx(0.55)


def test_mentored_this_year_plus_linkedin(cfg):
    w = weight([link("P1", "P2", "mentored", 2026, source="deshpande"), link("P1", "P2", "linkedin", 2020, source="linkedin")], cfg)
    assert w == pytest.approx(0.64)


def test_same_form_d_ten_years_ago(cfg):
    assert weight([link("P1", "P2", "same_filing", 2016, source="formd")], cfg) == pytest.approx(0.10)


def test_gladly_rating_is_directed(cfg):
    # calculated weight 0.2: one 11-25 author paper this year
    edges = score_pairs([link("A", "B", "coauthor", 2026, 15)], cfg)
    assert edges[("A", "B")].weight == pytest.approx(0.2)
    w = directed_weights(edges, [Rating("A", "B", "gladly", "2026-11-01")], cfg)
    # "A rates B gladly": A would introduce B, i.e. A helps B ...
    assert w[("A", "B")].weight == pytest.approx(0.9)
    # ... and nothing changes the other way.
    assert w[("B", "A")].weight == pytest.approx(0.2)


# --- Other rules from the brief -----------------------------------------------


def test_papers_over_25_authors_are_ignored(cfg):
    w = weight([link("P1", "P2", "coauthor", 2026, 40)], cfg)
    assert w == 0.0


def test_unknown_year_is_treated_as_ten_years(cfg):
    assert weight([link("P1", "P2", "same_filing", None, source="formd")], cfg) == pytest.approx(0.10)


def test_linkedin_does_not_fade(cfg):
    assert weight([link("P1", "P2", "linkedin", 1999, source="linkedin")], cfg) == pytest.approx(0.1)


def test_founders_of_active_company_do_not_fade(cfg):
    orgs = {"O1": Org("O1", "Co", status="active"), "O2": Org("O2", "Old", status="acquired")}
    active = Link("P1", "P2", "deshpande", "cofounder", 2010, None, "O1")
    acquired = Link("P1", "P2", "deshpande", "cofounder", 2016, None, "O2")
    assert weight([active], cfg, orgs) == pytest.approx(0.9)
    assert weight([acquired], cfg, orgs) == pytest.approx(0.9 * 0.25)


def test_future_years_do_not_boost(cfg):
    assert weight([link("P1", "P2", "same_filing", 2030, source="formd")], cfg) == pytest.approx(0.4)


def test_newest_rating_wins(cfg):
    edges = score_pairs([link("A", "B", "mentored", 2026, source="deshpande")], cfg)
    ratings = [Rating("A", "B", "gladly", "2026-01-01"), Rating("A", "B", "barely_know", "2026-06-01")]
    assert directed_weights(edges, ratings, cfg)[("A", "B")].weight == pytest.approx(0.05)


def test_no_rating_removes_one_direction(cfg):
    edges = score_pairs([link("A", "B", "mentored", 2026, source="deshpande")], cfg)
    w = directed_weights(edges, [Rating("A", "B", "no", "2026-06-01")], cfg)
    assert w[("A", "B")].weight == 0.0
    assert w[("B", "A")].weight == pytest.approx(0.6)


def test_would_respond_rating_sets_the_other_direction(cfg):
    # "If I asked C to take a meeting, C would gladly say yes": C helps the rater.
    edges = score_pairs([link("C", "R", "linkedin", 2020, source="linkedin")], cfg)
    w = directed_weights(edges, [Rating("R", "C", "gladly", "2026-06-01", kind="would_respond")], cfg)
    assert w[("C", "R")].weight == pytest.approx(0.9)
    assert w[("R", "C")].weight == pytest.approx(0.1)


def test_extra_item_bonus_fades(cfg):
    # Deliberate fix: ten very old papers must not keep a +0.45 bonus.
    old = [link("P1", "P2", "coauthor", 1996, 4, proof=f"W{i}") for i in range(10)]
    fade = 0.5 ** (30 / 5)
    # strongest (0.4 * fade) + nine faded bonuses; the unfaded rule would give 0.456
    assert weight(old, cfg) == pytest.approx(0.4 * fade + 9 * 0.05 * fade)
    assert weight(old, cfg) < 0.02


def test_every_link_needs_a_proof():
    with pytest.raises(ValueError):
        Link("P1", "P2", "openalex", "coauthor", 2020, 3, "")


def test_pairs_are_stored_smaller_id_first():
    assert Link("P9", "P2", "openalex", "coauthor", 2020, 3, "W1").pair == ("P2", "P9")


# --- Properties that must always hold -------------------------------------------

LINK_TYPES = ["cofounder", "same_filing", "coinventor", "coauthor", "mentored", "co_grantee", "event", "linkedin"]

links_strategy = st.lists(
    st.builds(
        lambda t, year, n, i: Link("P1", "P2", "manual", t, year, n, f"X{i}"),
        st.sampled_from(LINK_TYPES),
        st.one_of(st.none(), st.integers(1980, 2030)),
        st.one_of(st.none(), st.integers(2, 80)),
        st.integers(0, 10_000),
    ),
    min_size=1,
    max_size=12,
    unique_by=lambda l: l.proof,
)


@settings(max_examples=300, deadline=None)
@given(links_strategy)
def test_weight_always_between_0_and_1(cfg, links):
    items = [score_item(l, cfg) for l in links]
    w, cats = combine(items, cfg)
    assert 0.0 <= w <= 1.0
    assert all(0.0 <= v <= 1.0 for v in cats.values())


@settings(max_examples=300, deadline=None)
@given(links_strategy, links_strategy)
def test_more_evidence_never_lowers_a_weight(cfg, base, more):
    more = [Link(l.person_a, l.person_b, l.source, l.link_type, l.last_year, l.n_people, "more-" + l.proof) for l in more]
    before, _ = combine([score_item(l, cfg) for l in base], cfg)
    after, _ = combine([score_item(l, cfg) for l in base + more], cfg)
    assert after >= before - 1e-12


@settings(max_examples=100, deadline=None)
@given(links_strategy)
def test_weights_are_symmetric_before_ratings(cfg, links):
    w = directed_weights(score_pairs(links, cfg), [], cfg)
    if w:
        assert w[("P1", "P2")].weight == w[("P2", "P1")].weight
