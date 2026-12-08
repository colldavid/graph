import pytest

from deshgraph.allocate import Option, allocate, greedy, monthly_plan, remaining_capacity
from deshgraph.graph import Network, Route
from deshgraph.rank import candidates, rank_ask, rule_fit, word_overlap
from deshgraph.store import Ask, Offer


def test_rule_fit_needs_category_and_a_shared_sector(cfg):
    ask = Ask("A", "S", "pilot", ("robotics", "industrial"), "seed", "pilot inspection robots")
    assert rule_fit(ask, Offer("F", "X", "funding", ("robotics",)), cfg) is None  # wrong category
    assert rule_fit(ask, Offer("F", "X", "partnership", ("pharma",)), cfg) is None  # related category, no shared sector
    fit, why = rule_fit(ask, Offer("F", "X", "pilot", ("industrial",), (), "inspection pilots at plants"), cfg)
    assert 0.45 < fit <= 1 and "sectors industrial" in why


def test_agent_fit_overrides_rule_and_is_labeled(demo, cfg):
    cands = {c.candidate_id: c for c in candidates(demo, demo.asks["A003"], cfg)}
    assert cands["O030"].fit == pytest.approx(0.85) and cands["O030"].fit_source == "agent"


def test_startup_is_never_suggested_to_itself(demo, cfg):
    for ask in demo.asks.values():
        own = {ask.startup_id} | demo.founders(ask.startup_id)
        assert not own & {c.candidate_id for c in candidates(demo, ask, cfg)}


def test_ranked_by_fit_times_reach_with_unreachable_kept(demo, cfg):
    net = Network.build(demo, cfg)
    reachable, unreachable = rank_ask(net, demo.asks["A001"])
    assert reachable[0].candidate.candidate_id == "O040"  # Kestrelworks via Sam, who rated Julia 'gladly'
    assert reachable[0].routes[0].nodes[1] == "P004"
    values = [s.value for s in reachable]
    assert values == sorted(values, reverse=True)
    assert "O041" in {s.candidate.candidate_id for s in unreachable}  # testing lab: no contacts on file


def test_word_overlap():
    assert word_overlap("membrane modules for field trials", "module assembly for field trials") > 0.4
    assert word_overlap("robots", "pharma") == 0


def _opt(ask, cand, nodes, value):
    return Option(ask, cand, Route(tuple(nodes), tuple(0.5 for _ in nodes[1:]), tuple(1.0 for _ in nodes[1:-1]), value), 1.0, value)


def test_optimizer_serves_asks_that_first_come_greedy_starves():
    # Ask 1 can go via Sam (0.5) or Hiro (0.4). Ask 2 can only go via Sam. Sam has room for one.
    options = [
        _opt("A1", "T1", ["s1", "SAM", "t1"], 0.5),
        _opt("A1", "T2", ["s1", "HIRO", "t2"], 0.4),
        _opt("A2", "T3", ["s2", "SAM", "t3"], 0.3),
    ]
    cap = {"SAM": 1, "HIRO": 1}
    fcfs = greedy(options, ["A1", "A2"], cap, 5, 1, respect_limits=True)
    best = allocate(options, ["A1", "A2"], cap, 5, 1)
    assert fcfs.unserved == ["A2"]
    assert best.unserved == [] and not best.overloaded()
    assert {(o.ask_id, o.candidate_id) for o in best.chosen} == {("A1", "T2"), ("A2", "T3")}


def test_target_org_capacity_is_respected():
    options = [_opt(f"A{i}", "FUND", [f"s{i}", f"t{i}"], 0.5) for i in range(4)]
    plan = allocate(options, [f"A{i}" for i in range(4)], {}, 2, 3)
    assert plan.target_load["FUND"] == 2


def test_direct_request_to_a_person_uses_their_capacity():
    o = _opt("A1", "SAM", ["s1", "SAM"], 0.5)
    assert o.load == ("SAM",)
    assert allocate([o], ["A1"], {"SAM": 0}, 5, 3).chosen == []


def test_demo_month_plan_respects_every_limit(demo, cfg):
    net = Network.build(demo, cfg)
    best, fcfs, free = monthly_plan(net, "2026-12")
    assert not best.overloaded()
    assert len(best.served) >= len(fcfs.served)
    assert best.unserved == []
    # without limits, the same asks overload at least one connector
    assert free.overloaded()
    # Sam already has one request this month (R006): capacity 2 - 1 = 1
    assert remaining_capacity(net, "2026-12")["P004"] == 1
    assert best.load["P004"] <= 1
