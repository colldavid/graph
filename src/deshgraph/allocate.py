"""Monthly matching: choose which introductions to request, without overloading anyone.

Choosing the best routes for each startup separately sends most requests to the same few
well-connected Catalysts, and lets five startups ask one investor in the same week. Instead,
all open asks are matched together as a small integer program:

  maximize   (number of asks served) first, then total value (fit x reach)
  subject to each ask gets at most `max_per_ask` introductions, one per candidate
             each connector handles at most their remaining monthly capacity
             (a request sent straight to a person also uses their capacity)
             each target organisation receives at most `target_org_capacity`

Alternative routes per candidate (connector-disjoint) let the solver move a request to a
different connector when the best one is full. Exact; solves in milliseconds at this size.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix

from .graph import Network, Route
from .rank import rank_ask

USED_STATUSES = {"asked", "accepted", "declined", "no_response", "met", "outcome"}


@dataclass(frozen=True)
class Option:
    ask_id: str
    candidate_id: str
    route: Route
    fit: float
    value: float

    @property
    def load(self) -> tuple[str, ...]:
        """People whose time this request uses."""
        people = list(self.route.connectors)
        if self.candidate_id == self.route.nodes[-1]:  # sent straight to a person
            people.append(self.candidate_id)
        return tuple(people)


@dataclass
class Plan:
    chosen: list[Option]
    asks: list[str]
    capacity: dict[str, int]
    target_capacity: int
    method: str
    load: Counter = field(default_factory=Counter)
    target_load: Counter = field(default_factory=Counter)

    def __post_init__(self):
        for o in self.chosen:
            self.load.update(o.load)
            self.target_load[o.candidate_id] += 1

    @property
    def served(self) -> set[str]:
        return {o.ask_id for o in self.chosen}

    @property
    def unserved(self) -> list[str]:
        return [a for a in self.asks if a not in self.served]

    @property
    def value(self) -> float:
        return sum(o.value for o in self.chosen)

    def overloaded(self) -> dict[str, tuple[int, int]]:
        return {p: (n, self.capacity.get(p, 0)) for p, n in self.load.items() if n > self.capacity.get(p, 0)}


def build_options(net: Network, ask_ids: list[str]) -> list[Option]:
    alts = net.cfg.allocation.candidates_per_target
    out = []
    for aid in ask_ids:
        reachable, _ = rank_ask(net, net.ds.asks[aid], k=alts)
        for s in reachable:
            for r in s.routes:
                out.append(Option(aid, s.candidate.candidate_id, r, s.candidate.fit, s.candidate.fit * r.reach))
    return out


def remaining_capacity(net: Network, month: str) -> dict[str, int]:
    """Monthly capacity minus requests already made this month (YYYY-MM)."""
    used = Counter(
        q.connector_id for q in net.ds.requests if q.date.startswith(month) and q.status in USED_STATUSES and q.connector_id
    )
    cap = {}
    for pid, p in net.ds.people.items():
        total = p.monthly_capacity if p.monthly_capacity is not None else net.cfg.allocation.capacity_for(p.role)
        cap[pid] = max(0, total - used[pid])
    return cap


def allocate(options: list[Option], asks: list[str], capacity: dict[str, int], target_capacity: int, max_per_ask: int) -> Plan:
    if not options:
        return Plan([], asks, capacity, target_capacity, "optimal")
    n, ask_list = len(options), sorted({o.ask_id for o in options})
    m = len(ask_list)
    a_idx = {a: n + i for i, a in enumerate(ask_list)}
    big = 1.0 + sum(o.value for o in options)
    c = np.concatenate([-np.array([o.value for o in options]), -big * np.ones(m)])

    rows, lb, ub = [], [], []

    def add(coefs: dict[int, float], lo: float, hi: float) -> None:
        rows.append(coefs)
        lb.append(lo)
        ub.append(hi)

    by_ask, by_pair, by_person, by_target = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    for i, o in enumerate(options):
        by_ask[o.ask_id].append(i)
        by_pair[(o.ask_id, o.candidate_id)].append(i)
        for p in o.load:
            by_person[p].append(i)
        by_target[o.candidate_id].append(i)
    for a, idx in by_ask.items():
        add({i: 1.0 for i in idx}, 0, max_per_ask)
        add({**{i: -1.0 for i in idx}, a_idx[a]: 1.0}, -np.inf, 0)  # served only if something chosen
    for idx in by_pair.values():
        add({i: 1.0 for i in idx}, 0, 1)
    for p, idx in by_person.items():
        add({i: 1.0 for i in idx}, 0, capacity.get(p, 0))
    for t, idx in by_target.items():
        add({i: 1.0 for i in idx}, 0, target_capacity)

    A = lil_matrix((len(rows), n + m))
    for r, coefs in enumerate(rows):
        for j, v in coefs.items():
            A[r, j] = v
    res = milp(c, constraints=LinearConstraint(A.tocsr(), lb, ub), integrality=np.ones(n + m), bounds=Bounds(0, 1))
    if not res.success:
        raise RuntimeError(f"allocation failed: {res.message}")
    chosen = [options[i] for i in range(n) if res.x[i] > 0.5]
    return Plan(chosen, asks, capacity, target_capacity, "optimal")


def greedy(options: list[Option], asks: list[str], capacity: dict[str, int], target_capacity: int, max_per_ask: int, respect_limits: bool) -> Plan:
    """Baseline: each ask in turn takes its best options. Shows what the optimizer avoids."""
    chosen, load, tload = [], Counter(), Counter()
    for a in asks:
        taken = set()
        for o in sorted((o for o in options if o.ask_id == a), key=lambda o: -o.value):
            if len(taken) >= max_per_ask or o.candidate_id in taken:
                continue
            if respect_limits and (
                any(load[p] >= capacity.get(p, 0) for p in o.load) or tload[o.candidate_id] >= target_capacity
            ):
                continue
            chosen.append(o)
            taken.add(o.candidate_id)
            load.update(o.load)
            tload[o.candidate_id] += 1
    return Plan(chosen, asks, capacity, target_capacity, "greedy, limits respected" if respect_limits else "greedy, no limits")


def monthly_plan(net: Network, month: str) -> tuple[Plan, Plan, Plan]:
    """(optimal plan, first-come greedy with limits, greedy without limits)."""
    asks = sorted((a.ask_id for a in net.ds.asks.values() if a.status == "open"), key=lambda a: (net.ds.asks[a].date, a))
    options = build_options(net, asks)
    cap = remaining_capacity(net, month)
    ac = net.cfg.allocation
    best = allocate(options, asks, cap, ac.target_org_capacity, ac.max_per_ask)
    fcfs = greedy(options, asks, cap, ac.target_org_capacity, ac.max_per_ask, respect_limits=True)
    free = greedy(options, asks, cap, ac.target_org_capacity, ac.max_per_ask, respect_limits=False)
    return best, fcfs, free
