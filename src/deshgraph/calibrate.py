"""Calibrate the evidence scores from people's own ratings.

With tens of labels, fitting a new model would just memorize noise. Instead, keep the
brief's formula and re-estimate only its few numbers:

  * one score per evidence type (e.g. coauthor@10, mentored, linkedin) and the half-life;
  * a parameter is only freed when at least `min_labels_per_param` ratings involve it;
  * a Gaussian prior pulls every value toward its starting value, so 20 ratings barely
    move anything and 200 can;
  * the result is checked by k-fold cross-validation (Brier score and AUC on held-out
    ratings) against the starting values, and is only "recommended" if it predicts better.

Labels: each rating's value on the config's own scale (gladly 0.9, could ask 0.5,
barely know 0.05, no 0), compared with the evidence-based weight for that pair. The output
is a separate YAML file to review; config/scoring.yaml is never overwritten.

`plan()` chooses which pairs to ask about: stratified across evidence types and weight
levels, so every parameter gets labels (random pairs would be mostly LinkedIn).
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import yaml
from scipy.optimize import minimize

from .config import DEFAULT_CONFIG, Config
from .score import is_ongoing, score_pairs
from .store import Dataset, Link, Org, Rating

HALF_LIFE = "half_life"
SIGMA_SCORE = 0.15
SIGMA_HALF_LIFE = 2.5


@dataclass(frozen=True)
class Feature:
    param: str
    category: str
    age: float | None  # None = not faded


@dataclass(frozen=True)
class Label:
    helper: str
    asker: str
    features: tuple[Feature, ...]
    y: float  # rating value
    positive: bool  # gladly / could ask
    rating: str


def features_for(links: list[Link], cfg: Config, orgs: dict[str, Org]) -> tuple[Feature, ...]:
    out = []
    for l in links:
        rule = cfg.evidence.get(l.link_type)
        if rule is None:
            continue
        param = rule.band_name(l.link_type, l.n_people)
        if param.endswith("@ignored"):
            continue
        if not rule.fades:
            age = None
        elif is_ongoing(l, orgs):
            age = 0.0
        elif l.last_year is None:
            age = cfg.unknown_year_age
        else:
            age = max(0.0, cfg.year - l.last_year)
        out.append(Feature(param, rule.category, age))
    return tuple(out)


def start_params(cfg: Config) -> dict[str, float]:
    p = {}
    for lt, rule in cfg.evidence.items():
        if rule.score is not None:
            p[lt] = rule.score
        else:
            for b in rule.by_team_size or []:
                p[f"{lt}@{b.max_people}"] = b.score
    p[HALF_LIFE] = cfg.half_life_years
    return p


def predict(features: tuple[Feature, ...], params: dict[str, float], cfg: Config) -> float:
    """Same maths as score.py, with parameters passed in (fast path for optimization)."""
    hl = params[HALF_LIFE]
    by_cat: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for f in features:
        fade = 1.0 if f.age is None else 0.5 ** (f.age / hl)
        by_cat[f.category].append((params[f.param] * fade, fade))
    remaining = 1.0
    for cat, vals in by_cat.items():
        rule = cfg.categories[cat]
        vals.sort(reverse=True)
        if rule.combine == "capped_sum":
            v = min(rule.cap, vals[0][0] + sum(rule.per_extra_item * fade for _, fade in vals[1:]))
        else:
            v = vals[0][0]
        remaining *= 1.0 - v
    return 1.0 - remaining


def labels_from(ds: Dataset, cfg: Config) -> list[Label]:
    by_pair: dict[tuple[str, str], list[Link]] = defaultdict(list)
    for l in ds.links:
        by_pair[l.pair].append(l)
    newest: dict[tuple[str, str], Rating] = {}
    for r in sorted(ds.ratings, key=lambda r: r.date):
        newest[(r.helper, r.asker)] = r
    out = []
    for (helper, asker), r in sorted(newest.items()):
        links = by_pair.get((min(helper, asker), max(helper, asker)), [])
        feats = features_for(links, cfg, ds.orgs)
        if not feats or r.rating not in cfg.ratings:
            continue  # a rating with no evidence says nothing about the evidence scores
        out.append(Label(helper, asker, feats, cfg.ratings[r.rating], r.rating in ("gladly", "could_ask"), r.rating))
    return out


def brier(preds: list[float], labels: list[Label]) -> float:
    return float(np.mean([(p - l.y) ** 2 for p, l in zip(preds, labels)])) if labels else float("nan")


def auc(preds: list[float], labels: list[Label]) -> float:
    pos = [p for p, l in zip(preds, labels) if l.positive]
    neg = [p for p, l in zip(preds, labels) if not l.positive]
    if not pos or not neg:
        return float("nan")
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def free_params(labels: list[Label], cfg: Config) -> list[str]:
    counts: dict[str, int] = defaultdict(int)
    for l in labels:
        for p in {f.param for f in l.features}:
            counts[p] += 1
    need = cfg.calibration.min_labels_per_param
    free = sorted(p for p, n in counts.items() if n >= need)
    if len(labels) >= 3 * need and any(f.age for l in labels for f in l.features):
        free.append(HALF_LIFE)
    return free


def fit_params(labels: list[Label], cfg: Config, free: list[str], start: dict[str, float] | None = None) -> dict[str, float]:
    start = dict(start or start_params(cfg))
    if not free or not labels:
        return start
    lam = cfg.calibration.prior_strength / 2.0
    x0 = np.array([start[p] for p in free])
    sig = np.array([SIGMA_HALF_LIFE if p == HALF_LIFE else SIGMA_SCORE for p in free])
    bounds = [(1.0, 20.0) if p == HALF_LIFE else (0.001, 0.99) for p in free]
    ys = np.array([l.y for l in labels])

    def loss(x: np.ndarray) -> float:
        params = dict(start)
        params.update(zip(free, x))
        p = np.clip([predict(l.features, params, cfg) for l in labels], 1e-4, 1 - 1e-4)
        nll = -np.sum(ys * np.log(p) + (1 - ys) * np.log(1 - p))
        return float(nll + lam * np.sum(((x - x0) / sig) ** 2))

    # The loss has kinks (strongest item per category), which can stall gradient line searches,
    # so use a derivative-free method and keep the better of it and a gradient-based polish.
    best = minimize(loss, x0, method="Powell", bounds=bounds, options={"xtol": 1e-4, "ftol": 1e-6})
    polish = minimize(loss, best.x, method="L-BFGS-B", bounds=bounds)
    x = polish.x if polish.fun < best.fun else best.x
    out = dict(start)
    out.update({p: float(v) for p, v in zip(free, x)})
    return out


@dataclass
class Calibration:
    n_labels: int
    free: list[str]
    before: dict[str, float]
    after: dict[str, float]
    cv_brier_before: float
    cv_brier_after: float
    cv_auc_before: float
    cv_auc_after: float
    recommended: bool
    notes: list[str] = field(default_factory=list)


def calibrate(labels: list[Label], cfg: Config, seed: int = 0) -> Calibration:
    before = start_params(cfg)
    free = free_params(labels, cfg)
    notes = []
    if len(labels) < cfg.calibration.min_labels_per_param:
        notes.append(f"only {len(labels)} usable ratings: nothing is re-fitted")
        free = []
    after = fit_params(labels, cfg, free) if free else dict(before)

    # k-fold cross-validation: fit on k-1 folds, predict the held-out fold
    k = min(cfg.calibration.folds, len(labels)) if len(labels) >= 2 else 0
    oof_fit, oof_base = [math.nan] * len(labels), [predict(l.features, before, cfg) for l in labels]
    if k >= 2 and free:
        order = list(range(len(labels)))
        random.Random(seed).shuffle(order)
        for fold in range(k):
            test = set(order[fold::k])
            train = [labels[i] for i in range(len(labels)) if i not in test]
            params = fit_params(train, cfg, free_params(train, cfg) or free)
            for i in test:
                oof_fit[i] = predict(labels[i].features, params, cfg)
    else:
        oof_fit = list(oof_base)
    cal = Calibration(
        n_labels=len(labels),
        free=free,
        before=before,
        after=after,
        cv_brier_before=brier(oof_base, labels),
        cv_brier_after=brier(oof_fit, labels),
        cv_auc_before=auc(oof_base, labels),
        cv_auc_after=auc(oof_fit, labels),
        recommended=False,
        notes=notes,
    )
    better_brier = cal.cv_brier_after < cal.cv_brier_before - 1e-9
    auc_ok = math.isnan(cal.cv_auc_after) or math.isnan(cal.cv_auc_before) or cal.cv_auc_after >= cal.cv_auc_before - 0.02
    cal.recommended = bool(free) and better_brier and auc_ok
    if free and not cal.recommended:
        if not better_brier:
            cal.notes.append("fitted values did not predict held-out ratings better (Brier): keep the current config")
        else:
            cal.notes.append("fitted values ranked held-out ratings worse (AUC), likely too few ratings: keep the current config")
    return cal


def config_with(cfg: Config, params: dict[str, float]) -> Config:
    """A copy of cfg with fitted parameters applied."""
    data = cfg.model_dump()
    for name, value in params.items():
        if name == HALF_LIFE:
            data["half_life_years"] = value
        elif "@" in name:
            lt, band = name.split("@")
            for b in data["evidence"][lt]["by_team_size"]:
                if b["max_people"] == int(band):
                    b["score"] = value
        elif name in data["evidence"]:
            data["evidence"][name]["score"] = value
    return Config.model_validate(data)


def write_config(cal: Calibration, path: Path, base: Path = DEFAULT_CONFIG) -> Path:
    raw = yaml.safe_load(Path(base).read_text(encoding="utf-8"))
    for name, value in cal.after.items():
        if name not in cal.free:
            continue
        if name == HALF_LIFE:
            raw["half_life_years"] = round(value, 2)
        elif "@" in name:
            lt, band = name.split("@")
            for b in raw["evidence"][lt]["by_team_size"]:
                if b["max_people"] == int(band):
                    b["score"] = round(value, 3)
        else:
            raw["evidence"][name]["score"] = round(value, 3)
    header = (
        "# PROPOSED by `deshgraph calibrate fit`. Review before adopting.\n"
        f"# {cal.n_labels} ratings; re-fitted: {', '.join(cal.free) or 'nothing'}\n"
        f"# cross-validated Brier {cal.cv_brier_before:.4f} -> {cal.cv_brier_after:.4f}; "
        f"AUC {cal.cv_auc_before:.3f} -> {cal.cv_auc_after:.3f}; recommended: {cal.recommended}\n"
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


@dataclass(frozen=True)
class RatingRequest:
    rater: str
    contact: str
    kind: str
    dominant: str
    weight: float


def plan(ds: Dataset, cfg: Config, n: int = 30, seed: int = 0) -> list[RatingRequest]:
    """Pairs to ask about, spread across evidence types and weight levels."""
    edges = score_pairs(ds.links, cfg, ds.orgs)
    rated = {(r.helper, r.asker) for r in ds.ratings}
    community = {pid for pid, p in ds.people.items() if p.is_seed}
    strata: dict[tuple[str, int], list[RatingRequest]] = defaultdict(list)
    for (a, b), e in edges.items():
        if not e.used or e.weight <= 0:
            continue
        dom = max(e.used, key=lambda i: i.score)
        param = cfg.evidence[dom.link.link_type].band_name(dom.link.link_type, dom.link.n_people)
        level = 0 if e.weight < 0.15 else 1 if e.weight < 0.4 else 2
        for rater, contact in ((a, b), (b, a)):
            if rater in community and (rater, contact) not in rated:
                strata[(param, level)].append(RatingRequest(rater, contact, "would_introduce", param, e.weight))
                break
    rng = random.Random(seed)
    for v in strata.values():
        rng.shuffle(v)
    out, keys = [], sorted(strata)
    while len(out) < n and any(strata[k] for k in keys):
        for k in keys:
            if strata[k] and len(out) < n:
                out.append(strata[k].pop())
    return out
