"""Turn evidence into weights (handoff section 8).

A weight from 0 to 1 estimates how likely one person is to act on the other's request.

  Step 1  score each piece of evidence                (config: evidence)
  Step 2  fade it: score * 0.5 ** (years_since / half_life)
  Step 3  one value per category                      (config: categories)
  Step 4  combine categories: 1 - prod(1 - category)  (a "noisy-OR")
  Step 5  people's own ratings replace the result, in one direction only

One deliberate change from the brief, in Step 3: the +0.05 bonus for each extra research
item is faded like the item itself. Without that, ten 30-year-old papers would still score
0.45 from bonuses alone. Every test value in the brief is unchanged, because those cases
use evidence from this year.

Everything here is a pure function of (links, ratings, org status, config).
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable, Mapping

from .config import Config
from .store import Link, Org, Rating


@dataclass(frozen=True)
class ScoredItem:
    link: Link
    category: str
    base: float  # Step 1
    fade: float  # Step 2 multiplier
    ongoing: bool

    @property
    def score(self) -> float:
        return self.base * self.fade

    @property
    def ignored(self) -> bool:
        return self.base <= 0


@dataclass
class EdgeScore:
    """Calculated (undirected) weight for one pair, with everything behind it."""

    pair: tuple[str, str]
    weight: float
    categories: dict[str, float]
    items: list[ScoredItem]

    @property
    def used(self) -> list[ScoredItem]:
        return [i for i in self.items if not i.ignored]


@dataclass(frozen=True)
class Willingness:
    """Directed: how likely `helper` is to act on a request from `asker`."""

    helper: str
    asker: str
    weight: float
    basis: str  # "evidence", or "rating: gladly (2026-10-01)"
    calculated: float  # the evidence-based weight before any rating


def is_ongoing(link: Link, orgs: Mapping[str, Org]) -> bool:
    """Founders of a company that is still active are treated as current (no fading)."""
    if link.link_type != "cofounder":
        return False
    org = orgs.get(link.proof)
    return bool(org and org.status == "active")


def fade_factor(link: Link, cfg: Config, ongoing: bool, fades: bool = True) -> float:
    if not fades:
        return 1.0
    if ongoing:
        years = 0.0
    elif link.last_year is None:
        years = cfg.unknown_year_age
    else:
        years = max(0.0, cfg.year - link.last_year)
    return 0.5 ** (years / cfg.half_life_years)


def score_item(link: Link, cfg: Config, orgs: Mapping[str, Org] | None = None) -> ScoredItem | None:
    rule = cfg.evidence.get(link.link_type)
    if rule is None:
        return None
    ongoing = is_ongoing(link, orgs or {})
    return ScoredItem(
        link=link,
        category=rule.category,
        base=rule.base_score(link.n_people),
        fade=fade_factor(link, cfg, ongoing, rule.fades),
        ongoing=ongoing,
    )


def combine(items: Iterable[ScoredItem], cfg: Config) -> tuple[float, dict[str, float]]:
    """Steps 3 and 4 for one pair."""
    by_cat: dict[str, list[ScoredItem]] = defaultdict(list)
    for it in items:
        if not it.ignored:
            by_cat[it.category].append(it)
    values: dict[str, float] = {}
    for cat, its in by_cat.items():
        rule = cfg.categories[cat]
        its = sorted(its, key=lambda i: i.score, reverse=True)
        if rule.combine == "capped_sum":
            extra = sum(rule.per_extra_item * i.fade for i in its[1:])
            values[cat] = min(rule.cap, its[0].score + extra)
        else:
            values[cat] = its[0].score
    remaining = 1.0
    for v in values.values():
        remaining *= 1.0 - v
    return 1.0 - remaining, values


def score_pairs(links: Iterable[Link], cfg: Config, orgs: Mapping[str, Org] | None = None) -> dict[tuple[str, str], EdgeScore]:
    """Steps 1 to 4 for every pair that has evidence."""
    grouped: dict[tuple[str, str], list[ScoredItem]] = defaultdict(list)
    for link in links:
        item = score_item(link, cfg, orgs)
        if item is not None:
            grouped[link.pair].append(item)
    out = {}
    for pair, items in grouped.items():
        weight, cats = combine(items, cfg)
        out[pair] = EdgeScore(pair=pair, weight=weight, categories=cats, items=items)
    return out


def directed_weights(
    edges: Mapping[tuple[str, str], EdgeScore], ratings: Iterable[Rating], cfg: Config
) -> dict[tuple[str, str], Willingness]:
    """Step 5. Start with equal weights both ways, then apply each direction's newest rating.

    Keys are (helper, asker). A rating with no evidence behind it still creates the link:
    the person's own answer is a source record.
    """
    out: dict[tuple[str, str], Willingness] = {}
    for (a, b), e in edges.items():
        out[(a, b)] = Willingness(a, b, e.weight, "evidence", e.weight)
        out[(b, a)] = Willingness(b, a, e.weight, "evidence", e.weight)

    newest: dict[tuple[str, str], Rating] = {}
    for r in sorted(ratings, key=lambda r: r.date):
        if r.rating not in cfg.ratings:
            raise ValueError(f"unknown rating {r.rating!r}; expected one of {sorted(cfg.ratings)}")
        if r.helper == r.asker:
            continue
        newest[(r.helper, r.asker)] = r
    for (helper, asker), r in newest.items():
        calc = out.get((helper, asker))
        out[(helper, asker)] = Willingness(
            helper,
            asker,
            cfg.ratings[r.rating],
            f"rating: {r.rating.replace('_', ' ')} ({r.date or 'undated'})",
            calc.calculated if calc else 0.0,
        )
    return out


def explain_category(cat: str, cfg: Config, items: list[ScoredItem]) -> str:
    rule = cfg.categories[cat]
    if rule.combine == "capped_sum" and len(items) > 1:
        return f"strongest + {rule.per_extra_item} per extra item (faded), cap {rule.cap}"
    return "strongest item"


def distance(weight: float) -> float:
    """Path search distance: multiplying weights = adding distances."""
    return -math.log(weight)
