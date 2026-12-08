import math

import pytest

from deshgraph.graph import Network, best_paths, build_graph, chance_any, find_routes, reach_table, select_routes
from deshgraph.score import Willingness, directed_weights, score_pairs
from deshgraph.store import Rating

from .conftest import link


def net_from(links, cfg, ratings=()):
    will = directed_weights(score_pairs(links, cfg), ratings, cfg)
    return build_graph(will, cfg)


def test_brief_example_route_on_demo_data(demo, cfg):
    """Dana Ortiz -> Sam Reyes (mentored, 0.60) -> Lee Novak (co-inventors, 0.50) = 0.30."""
    net = Network.build(demo, cfg)
    routes = best_paths(net, "P001", "P014")
    assert routes[0].nodes == ("P001", "P004", "P014")
    assert routes[0].hops == pytest.approx((0.6, 0.5))
    assert routes[0].reach == pytest.approx(0.30)


def test_two_hop_route_beats_weak_direct_link(cfg):
    # The brief: a 0.6 link then a 0.5 link (0.30) beats a direct 0.1 LinkedIn link.
    g = net_from(
        [
            link("A", "B", "mentored", 2026, source="deshpande"),
            link("B", "T", "coinventor", 2026, 2, "patentsview"),
            link("A", "T", "linkedin", 2020, source="linkedin"),
        ],
        cfg,
    )
    routes = find_routes(g, {"A"}, {"T"}, max_hops=3, min_route=0.005)
    assert routes[0].nodes == ("A", "B", "T")
    assert routes[0].reach == pytest.approx(0.30)
    assert routes[1].nodes == ("A", "T")
    assert routes[1].reach == pytest.approx(0.1)


def test_ratings_steer_routes_in_the_right_direction(cfg):
    """A route S -> B -> T needs B to help S. B rating S 'no' must break it; S rating B must not."""
    links = [link("B", "S", "mentored", 2026, source="deshpande"), link("B", "T", "mentored", 2026, source="deshpande")]
    g = net_from(links, cfg, [Rating("S", "B", "no", "2026-01-01")])  # S won't introduce B: irrelevant here
    assert find_routes(g, {"S"}, {"T"}, max_hops=3, min_route=0.005)
    g = net_from(links, cfg, [Rating("B", "S", "no", "2026-01-01")])  # B won't introduce S: route gone
    assert find_routes(g, {"S"}, {"T"}, max_hops=3, min_route=0.005) == []


def test_max_hops_is_respected(cfg):
    chain = [link(a, b, "mentored", 2026, source="deshpande") for a, b in [("A", "B"), ("B", "C"), ("C", "D"), ("D", "T")]]
    g = net_from(chain, cfg)
    assert find_routes(g, {"A"}, {"T"}, max_hops=3, min_route=0.0) == []
    assert len(find_routes(g, {"A"}, {"T"}, max_hops=4, min_route=0.0)) == 1


def test_links_below_min_weight_are_dropped(cfg):
    g = net_from([link("A", "B", "event", 2006, source="deshpande")], cfg)  # 0.05 faded 20 years
    assert g.number_of_edges() == 0


def test_weights_are_capped(cfg):
    will = {("B", "A"): Willingness("B", "A", 1.0, "evidence", 1.0)}
    g = build_graph(will, cfg)
    assert g["A"]["B"]["weight"] == 0.99
    assert g["A"]["B"]["distance"] == pytest.approx(-math.log(0.99))


def test_routes_share_no_connector(demo, cfg):
    net = Network.build(demo, cfg)
    routes = best_paths(net, "P001", "P014", k=5)
    seen = set()
    for r in routes:
        assert not seen.intersection(r.connectors)
        seen.update(r.connectors)
    # The detour through Dana's co-founder to Sam exists but is not offered.
    all_routes = find_routes(net.G, {"P001"}, {"P014"}, max_hops=3, min_route=0.005)
    assert any(r.nodes == ("P001", "P002", "P004", "P014") for r in all_routes)
    assert not any(r.nodes == ("P001", "P002", "P004", "P014") for r in routes)


def test_routes_to_an_organisation_end_at_a_current_member(demo, cfg):
    net = Network.build(demo, cfg)
    routes = net.routes(net.startup_sources("O001"), net.org_targets("O030"))
    assert routes and all(r.nodes[-1] == "P014" for r in routes)  # Sam left Arvelle in 2024
    assert all(r.nodes[0] in {"P001", "P002"} for r in routes)


def test_responsiveness_scales_routes_through_a_connector(demo, cfg):
    net = Network.build(demo, cfg)
    hiro = net.tracks["P008"]
    assert (hiro.accepted, hiro.declined) == (1, 2)
    assert hiro.factor == pytest.approx((5 / 8) / 0.8)
    r = net.routes({"P006"}, {"P013"})[0]
    assert r.nodes == ("P006", "P008", "P013")
    assert r.reach == pytest.approx(r.hops[0] * r.hops[1] * hiro.factor)


def test_no_request_log_means_plain_product(cfg):
    links = [link("A", "B", "mentored", 2026, source="deshpande"), link("B", "T", "coinventor", 2026, 2)]
    g = net_from(links, cfg)
    assert find_routes(g, {"A"}, {"T"}, max_hops=3, min_route=0.0, factors={})[0].reach == pytest.approx(0.3)


def test_pruning_never_loses_a_route(cfg):
    """Pruned search returns exactly the routes an unpruned search finds above the threshold."""
    import random

    rng = random.Random(4)
    people = [f"P{i:02d}" for i in range(14)]
    links = []
    for i in range(40):
        a, b = rng.sample(people, 2)
        links.append(link(a, b, rng.choice(["mentored", "coauthor", "linkedin", "same_filing"]), rng.randint(2010, 2026), 4, proof=f"X{i}"))
    g = net_from(links, cfg)
    factors = {p: rng.uniform(0.5, 1.25) for p in people[:5]}
    for t in people[5:9]:
        pruned = find_routes(g, {people[0]}, {t}, max_hops=3, min_route=0.02, factors=factors)
        full = [r for r in find_routes(g, {people[0]}, {t}, max_hops=3, min_route=0.0, factors=factors) if r.reach >= 0.02]
        assert [r.nodes for r in pruned] == [r.nodes for r in full]


def test_chance_any():
    from deshgraph.graph import Route

    rs = [Route(("a", "t"), (0.5,), (), 0.5), Route(("a", "b", "t"), (0.5, 0.5), (1.0,), 0.25)]
    assert chance_any(rs) == pytest.approx(1 - 0.5 * 0.75)


def test_reach_table_flags_unreachable_targets(demo, cfg):
    table = {r.org_id: r for r in reach_table(Network.build(demo, cfg))}
    assert table["O040"].value == pytest.approx(0.54)  # via Sam, who rated Julia 'gladly'
    assert table["O022"].best is None and table["O022"].n_members == 0
