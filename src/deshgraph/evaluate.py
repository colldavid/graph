"""Score the engine against a simulated world's hidden truth, with a naive baseline for each part.

  identity     precision/recall of matching source mentions to known people, vs merging on
               compatible names alone. Reviews are answered by an oracle (the truth), as
               the user would answer them.
  tie strength AUC of evidence weights at telling real working ties (true willingness >= 0.3)
               from weak ones, vs simply counting shared records.
  routes       true success chance of the route the engine picks for each startup and target
               organisation, vs the shortest route by number of hops.
  calibration  distance of fitted parameters from the true ones, before and after fitting.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

import networkx as nx

from .calibrate import HALF_LIFE, calibrate, config_with, labels_from
from .config import Config
from .graph import Network, target_orgs
from .match import resolve
from .names import compatible
from .score import score_pairs
from .simulate import TRUE_PARAMS, World
from .store import Dataset, Decision, Person


def dataset_from(w: World, path=".") -> Dataset:
    ds = Dataset(path=path)
    ds.people = {p.person_id: p for p in w.people}
    ds.orgs = {o.org_id: o for o in w.orgs}
    ds.affiliations = list(w.affiliations)
    ds.links = list({l.key: l for l in w.links}.values())
    ds.ratings = list(w.ratings)
    ds.offers = list(w.offers)
    ds.asks = {a.ask_id: a for a in w.asks}
    return ds


def auc_scores(scores: list[float], positive: list[bool]) -> float:
    pos = [s for s, p in zip(scores, positive) if p]
    neg = [s for s, p in zip(scores, positive) if not p]
    if not pos or not neg:
        return float("nan")
    return sum((a > b) + 0.5 * (a == b) for a in pos for b in neg) / (len(pos) * len(neg))


@dataclass
class Report:
    identity: dict
    ties: dict
    routes: dict
    calibration: dict

    def lines(self) -> list[str]:
        i, t, r, c = self.identity, self.ties, self.routes, self.calibration
        return [
            f"Identity: {i['mentions_of_known_people']} mentions of known people",
            f"  engine:   precision {i['precision']:.3f}, recall {i['recall']:.3f}, wrong merges {i['wrong']}, "
            f"review questions {i['questions']}",
            f"  baseline (compatible name only): precision {i['baseline_precision']:.3f}, recall "
            f"{i['baseline_recall']:.3f}, wrong merges {i['baseline_wrong']}",
            f"Tie strength: {t['pairs']} observed pairs, {t['positives']} real working ties",
            f"  AUC engine {t['auc_engine']:.3f} vs count of shared records {t['auc_count']:.3f}",
            f"Routes: {r['pairs']} startup-target pairs with a route",
            f"  mean true success: engine {r['engine_true']:.3f} vs shortest-hop route {r['baseline_true']:.3f}",
            f"  engine's own estimate {r['engine_estimate']:.3f} (truth {r['engine_true']:.3f})"
            + (
                f"; after calibration: estimate {r['calibrated_estimate']:.3f}, truth {r['calibrated_true']:.3f}"
                if "calibrated_true" in r
                else ""
            ),
            f"Calibration: {c['labels']} ratings, re-fitted {', '.join(c['free']) or 'nothing'}",
            f"  mean |param - truth| {c['error_before']:.3f} -> {c['error_after']:.3f}; "
            f"held-out Brier {c['brier_before']:.4f} -> {c['brier_after']:.4f}; recommended {c['recommended']}",
        ]


def evaluate_identity(w: World) -> dict:
    """Start from the community list only (no source IDs), resolve, answer the queue, resolve again."""
    reg = dataset_from(w)
    seeds = {p.person_id for p in w.people if p.is_seed}
    reg.people = {pid: Person(p.person_id, p.full_name, (), p.role, (), (), True) for pid, p in reg.people.items() if pid in seeds}
    reg.affiliations = [a for a in w.affiliations if a.person_id in seeds]
    reg.links = [l for l in reg.links if l.source == "deshpande" and l.person_a in seeds and l.person_b in seeds]
    reg.ratings, reg.offers, reg.asks = [], [], {}
    reg.mentions = {m.mention_key: m for m in w.mentions}
    reg.items = list(w.items)

    first = resolve(reg, target_org_keys=set())
    questions = len(first.suggestions)
    truth_of_new = {}
    for np_ in first.new_people:
        truth_of_new[np_.person_id] = w.identity[np_.mention_keys[0]]
    decisions = []
    for s in first.suggestions:
        if s.left.startswith("P"):
            continue
        truth = w.identity.get(s.left)
        right_truth = s.right if s.right in seeds else truth_of_new.get(s.right)
        decisions.append(Decision(s.left, s.right, "yes" if truth == right_truth else "no", "oracle", "2026-12-01"))
    reg.decisions = decisions
    final = resolve(reg, target_org_keys=set())

    known = [k for k, pid in w.identity.items() if pid in seeds]
    to_known = [k for k, pid in final.assigned.items() if pid in seeds and not k.startswith("person:")]
    correct = sum(1 for k in to_known if w.identity.get(k) == final.assigned[k])
    wrong = len(to_known) - correct

    # baseline: merge any mention into the first seed with a compatible name
    seed_names = {pid: reg.people[pid].full_name for pid in sorted(seeds)}
    b_assigned = {}
    for m in w.mentions:
        for pid, name in seed_names.items():
            if compatible(m.name, name)[0]:
                b_assigned[m.mention_key] = pid
                break
    b_correct = sum(1 for k, pid in b_assigned.items() if w.identity[k] == pid)
    return {
        "mentions_of_known_people": len(known),
        "precision": correct / len(to_known) if to_known else 1.0,
        "recall": correct / len(known) if known else 1.0,
        "wrong": wrong,
        "questions": questions,
        "baseline_precision": b_correct / len(b_assigned) if b_assigned else 1.0,
        "baseline_recall": b_correct / len(known) if known else 1.0,
        "baseline_wrong": len(b_assigned) - b_correct,
    }


def evaluate_ties(w: World, cfg: Config) -> dict:
    orgs = {o.org_id: o for o in w.orgs}
    edges = score_pairs(w.links, cfg, orgs)
    counts: dict = {}
    for l in w.links:
        counts[l.pair] = counts.get(l.pair, 0) + 1
    pairs = sorted(edges)
    truth = [((w.true_will.get((a, b), 0) + w.true_will.get((b, a), 0)) / 2) >= 0.3 for a, b in pairs]
    return {
        "pairs": len(pairs),
        "positives": sum(truth),
        "auc_engine": auc_scores([edges[p].weight for p in pairs], truth),
        "auc_count": auc_scores([counts[p] for p in pairs], truth),
    }


def _true_success(w: World, nodes) -> float:
    return math.prod(w.true_will.get((b, a), 0.0) for a, b in zip(nodes, nodes[1:]))


def evaluate_routes(w: World, cfg: Config, seed: int = 0) -> dict:
    ds = dataset_from(w)
    net = Network.build(ds, cfg)
    und = nx.Graph()
    und.add_edges_from(sorted({l.pair for l in w.links}))
    rng = random.Random(seed)
    eng, base, est = [], [], []
    for sid in sorted(oid for oid, o in ds.orgs.items() if o.kind == "startup" and o.status == "active"):
        srcs = ds.founders(sid)
        for oid in target_orgs(ds):
            members = net.org_targets(oid)
            routes = net.routes(srcs, members, k=1)
            if not routes:
                continue
            # baseline: a shortest route by hop count (ties broken at random)
            options = []
            for s in sorted(srcs):
                for t in sorted(members):
                    if s in und and t in und and nx.has_path(und, s, t):
                        options.extend(sorted(nx.all_shortest_paths(und, s, t)))
            if not options:
                continue
            shortest = min(len(p) for p in options)
            pick = rng.choice([p for p in options if len(p) == shortest])
            eng.append(_true_success(w, routes[0].nodes))
            est.append(routes[0].reach)
            base.append(_true_success(w, pick))
    n = len(eng) or 1
    return {"pairs": len(eng), "engine_true": sum(eng) / n, "baseline_true": sum(base) / n, "engine_estimate": sum(est) / n}


def evaluate_calibration(w: World, cfg: Config) -> dict:
    ds = dataset_from(w)
    labels = labels_from(ds, cfg)
    cal = calibrate(labels, cfg)
    free = [p for p in cal.free if p in TRUE_PARAMS]

    def err(params):
        return sum(abs(params[p] - TRUE_PARAMS[p]) / (10 if p == HALF_LIFE else 1) for p in free) / len(free) if free else 0.0

    return {
        "labels": cal.n_labels,
        "free": cal.free,
        "error_before": err(cal.before),
        "error_after": err(cal.after),
        "brier_before": cal.cv_brier_before,
        "brier_after": cal.cv_brier_after,
        "recommended": cal.recommended,
        "after": {p: round(cal.after[p], 3) for p in cal.free},
    }


def evaluate(w: World, cfg: Config) -> Report:
    cal = evaluate_calibration(w, cfg)
    routes = evaluate_routes(w, cfg)
    if cal["recommended"]:
        fitted = config_with(cfg, cal["after"])
        after = evaluate_routes(w, fitted)
        routes.update(calibrated_true=after["engine_true"], calibrated_estimate=after["engine_estimate"])
        cal["auc_after"] = evaluate_ties(w, fitted)["auc_engine"]
    return Report(evaluate_identity(w), evaluate_ties(w, cfg), routes, cal)
