"""The directed graph and introduction routes (handoff section 9, extended).

Direction convention, used everywhere:

    edge u -> v  means  "u asks v for help"; its weight is how likely v is to act.

A route S -> B -> T therefore needs B to help S (B's view of S), then T to take B's
introduction (T's view of B). The brief stores "A rates B gladly" as A->B = 0.9, which in
route terms would wrongly mean "A asks B". Here the rating is applied to the hop B -> A.

Route score ("reach") = product of hop weights x each connector's responsiveness factor,
capped at max_weight. With no request log every factor is 1.0, which is the brief's product.

Search is an exact depth-limited enumeration (max 3 hops by default) with pruning: a partial
route that cannot stay above `min_route` is abandoned. Routes into an organisation end at
any current member. Results are diversified so the k routes use different first
connectors, which is what makes "at least one works" meaningful.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable, Mapping

import networkx as nx

from .config import Config
from .learn import Track, responsiveness
from .score import EdgeScore, Willingness, directed_weights, score_pairs
from .store import Dataset


@dataclass(frozen=True)
class Route:
    nodes: tuple[str, ...]
    hops: tuple[float, ...]  # weight of each hop
    factors: tuple[float, ...]  # responsiveness factor of each connector
    reach: float

    @property
    def connectors(self) -> tuple[str, ...]:
        return self.nodes[1:-1]

    @property
    def first_connector(self) -> str | None:
        return self.nodes[1] if len(self.nodes) > 2 else None

    @property
    def n_hops(self) -> int:
        return len(self.nodes) - 1


def chance_any(routes: Iterable[Route]) -> float:
    """Chance at least one route works, treating routes as independent (an approximation)."""
    p = 1.0
    for r in routes:
        p *= 1.0 - r.reach
    return 1.0 - p


@dataclass
class Network:
    ds: Dataset
    cfg: Config
    edges: dict[tuple[str, str], EdgeScore]
    will: dict[tuple[str, str], Willingness]
    G: nx.DiGraph
    tracks: dict[str, Track] = field(default_factory=dict)

    @classmethod
    def build(cls, ds: Dataset, cfg: Config) -> "Network":
        edges = score_pairs(ds.links, cfg, ds.orgs)
        will = directed_weights(edges, ds.ratings, cfg)
        G = build_graph(will, cfg)
        for pid, p in ds.people.items():
            G.add_node(pid)
            G.nodes[pid].update(name=p.full_name, role=p.role)
        for pid in list(G.nodes):
            if pid not in ds.people:  # evidence about someone no longer in people.csv
                G.remove_node(pid)
        return cls(ds=ds, cfg=cfg, edges=edges, will=will, G=G, tracks=responsiveness(ds.requests, cfg))

    @property
    def factors(self) -> dict[str, float]:
        return {pid: t.factor for pid, t in self.tracks.items()}

    def routes(
        self,
        sources: Iterable[str],
        targets: Iterable[str],
        k: int | None = None,
        max_hops: int | None = None,
        diverse: bool = True,
    ) -> list[Route]:
        found = find_routes(
            self.G,
            sources,
            targets,
            max_hops=max_hops or self.cfg.graph.max_hops,
            min_route=self.cfg.graph.min_route,
            max_weight=self.cfg.graph.max_weight,
            factors=self.factors,
        )
        return select_routes(found, k or self.cfg.graph.k_paths, diverse)

    def org_targets(self, org_id: str) -> set[str]:
        return {a.person_id for a in self.ds.current_members(org_id)}

    def startup_sources(self, startup_id: str) -> set[str]:
        return self.ds.founders(startup_id)

    def hop_basis(self, asker: str, helper: str) -> Willingness | None:
        return self.will.get((helper, asker))

    def evidence(self, a: str, b: str) -> EdgeScore | None:
        return self.edges.get((min(a, b), max(a, b)))


def build_graph(will: Mapping[tuple[str, str], Willingness], cfg: Config) -> nx.DiGraph:
    """willingness[(helper, asker)] -> edge asker -> helper."""
    g = nx.DiGraph()
    for (helper, asker), w in will.items():
        if w.weight >= cfg.graph.min_weight:
            weight = min(w.weight, cfg.graph.max_weight)
            g.add_edge(asker, helper, weight=weight, distance=-math.log(weight), basis=w.basis)
    return g


def find_routes(
    G: nx.DiGraph,
    sources: Iterable[str],
    targets: Iterable[str],
    *,
    max_hops: int,
    min_route: float,
    max_weight: float = 0.99,
    factors: Mapping[str, float] | None = None,
) -> list[Route]:
    """Every simple route of at most max_hops from any source to any target, best first.

    Connectors may not be sources (a co-founder relay is never better than starting from
    that co-founder) or targets (a route ends at the first target member it reaches).
    """
    factors = factors or {}
    targets = {t for t in targets if t in G}
    sources = {s for s in sources if s in G} - targets
    if not sources or not targets:
        return []
    blocked = sources | targets
    fmax = max([1.0, *factors.values()])
    out: list[Route] = []

    def extend(path: tuple[str, ...], hops: tuple[float, ...], product: float) -> None:
        u = path[-1]
        room = max_hops - len(hops)
        for v, data in G[u].items():
            w = data["weight"]
            if v in targets:
                fs = tuple(factors.get(c, 1.0) for c in path[1:])
                reach = min(max_weight, product * w * math.prod(fs))
                if reach >= min_route:
                    out.append(Route(path + (v,), hops + (w,), fs, reach))
                continue
            if room <= 1 or v in blocked or v in path:
                continue
            # Optimistic bound for anything through v: one more hop at max_weight, any
            # later connectors at the largest factor. Below min_route -> prune.
            known = math.prod(factors.get(c, 1.0) for c in path[1:] + (v,))
            bound = product * w * known * max_weight * fmax ** max(0, room - 2)
            if bound < min_route:
                continue
            extend(path + (v,), hops + (w,), product * w)

    for s in sorted(sources):
        extend((s,), (), 1.0)
    out.sort(key=lambda r: (-r.reach, r.n_hops, r.nodes))
    return out


def select_routes(routes: list[Route], k: int, diverse: bool = True) -> list[Route]:
    """Top k routes that share no connector.

    Without this, the top 3 are usually one good route plus two detours through the same
    person ("Dana -> her co-founder -> Sam -> Lee" when Dana can ask Sam herself). Disjoint
    routes are real alternatives if a connector says no, and make chance_any() honest.
    A direct route (no connector) is kept once per target person.
    """
    if not diverse:
        return routes[:k]
    chosen, used, direct = [], set(), set()
    for r in routes:
        if not r.connectors:
            if r.nodes[-1] in direct:
                continue
            direct.add(r.nodes[-1])
        elif used.intersection(r.connectors):
            continue
        used.update(r.connectors)
        chosen.append(r)
        if len(chosen) == k:
            break
    return chosen


def best_paths(net: Network, start: str, target: str, k: int = 3, max_links: int = 3) -> list[Route]:
    """The brief's interface: top k person-to-person routes."""
    if start == target or start not in net.G or target not in net.G:
        return []
    return net.routes({start}, {target}, k=k, max_hops=max_links)


# ---------------------------------------------------------------------------
# Community-level questions
# ---------------------------------------------------------------------------

TARGET_KINDS = ("investor", "corporate", "provider")


def target_orgs(ds: Dataset) -> list[str]:
    offered = {o.provider_id for o in ds.offers if o.provider_id in ds.orgs}
    return sorted(oid for oid, o in ds.orgs.items() if o.kind in TARGET_KINDS or oid in offered)


def startups(ds: Dataset) -> list[str]:
    return sorted(oid for oid, o in ds.orgs.items() if o.kind == "startup" and o.status == "active")


@dataclass
class Reach:
    org_id: str
    best: Route | None
    from_startup: str | None
    n_members: int

    @property
    def value(self) -> float:
        return self.best.reach if self.best else 0.0


def reach_table(net: Network) -> list[Reach]:
    """For each target organisation: the best route from any active startup."""
    out = []
    for oid in target_orgs(net.ds):
        members = net.org_targets(oid)
        best, best_s = None, None
        for sid in startups(net.ds):
            rs = net.routes(net.startup_sources(sid), members, k=1)
            if rs and (best is None or rs[0].reach > best.reach):
                best, best_s = rs[0], sid
        out.append(Reach(oid, best, best_s, len(members)))
    return sorted(out, key=lambda r: -r.value)


@dataclass
class ConnectorScore:
    person_id: str
    brokerage: float  # summed reach of routes they carry, startup -> target org
    routes: int
    betweenness: float


def connector_table(net: Network) -> list[ConnectorScore]:
    """Who carries the community's useful routes.

    Brokerage only counts routes from active startups to target organisations, which is the
    question the Center asks. Weighted betweenness (on -log weight) is reported alongside,
    as the brief requested.
    """
    credit: dict[str, float] = {}
    count: dict[str, int] = {}
    for sid in startups(net.ds):
        srcs = net.startup_sources(sid)
        for oid in target_orgs(net.ds):
            for r in net.routes(srcs, net.org_targets(oid)):
                for c in r.connectors:
                    credit[c] = credit.get(c, 0.0) + r.reach
                    count[c] = count.get(c, 0) + 1
    btw = nx.betweenness_centrality(net.G, weight="distance") if net.G.number_of_edges() else {}
    people = set(credit) | {p for p, v in btw.items() if v > 0}
    rows = [ConnectorScore(p, credit.get(p, 0.0), count.get(p, 0), btw.get(p, 0.0)) for p in people]
    return sorted(rows, key=lambda r: (-r.brokerage, -r.betweenness, r.person_id))


def export_graphml(net: Network, path, redact: bool = False) -> None:
    g = nx.DiGraph()
    for pid in net.G.nodes:
        p = net.ds.people.get(pid)
        g.add_node(
            pid,
            label=pid if redact else (p.full_name if p else pid),
            role=p.role if p else "other",
            orgs="" if redact else "; ".join(o.name for o in net.ds.orgs_of(pid, current_only=True)),
        )
    for u, v, d in net.G.edges(data=True):
        g.add_edge(u, v, weight=float(d["weight"]), distance=float(d["distance"]), basis=str(d["basis"]))
    nx.write_graphml(g, str(path))
