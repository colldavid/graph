"""Match a startup's ask to resources, then find the warm route to each.

value = fit x reach

  fit    does the candidate provide what the ask needs? Supplied by the needs agent
         (fit.csv, with its rationale) when available; otherwise a transparent rule
         over category, sectors, stage and word overlap. Always labeled with its source.
  reach  the best route's score (graph.py).

Candidates with high fit and no route are reported, not hidden: they are cold-outreach
options and evidence of a gap in the network.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import Config
from .graph import Network, Route
from .store import Ask, Dataset, Offer

STOPWORDS = set(
    "a an and are as at be by for from has have in into is it its of on or that the this to with we our need "
    "find more new next ten small help get build make run runs per via".split()
)


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z][a-z\-]+", (text or "").lower())
    out = set()
    for w in words:
        if w in STOPWORDS or len(w) < 3:
            continue
        for suf in ("ing", "ies", "es", "s"):  # crude stemming is enough here
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                w = w[: -len(suf)] + ("y" if suf == "ies" else "")
                break
        out.add(w)
    return out


def word_overlap(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / (len(ta) * len(tb)) ** 0.5  # cosine on word sets


@dataclass(frozen=True)
class Candidate:
    candidate_id: str
    fit: float
    rationale: str
    fit_source: str  # "rule" or the fit.csv source (e.g. "agent")
    offer_id: str = ""


@dataclass
class Suggestion:
    ask: Ask
    candidate: Candidate
    routes: list[Route] = field(default_factory=list)
    n_contacts: int = 0

    @property
    def reach(self) -> float:
        return self.routes[0].reach if self.routes else 0.0

    @property
    def value(self) -> float:
        return self.candidate.fit * self.reach


def rule_fit(ask: Ask, offer: Offer, cfg: Config) -> tuple[float, str] | None:
    fc = cfg.fit
    if offer.category == ask.category:
        penalty, cat_note = 1.0, f"offers {offer.category}"
    elif offer.category in fc.related_categories.get(ask.category, []):
        penalty, cat_note = fc.related_penalty, f"offers {offer.category} (related to {ask.category})"
    else:
        return None
    asked = set(ask.sectors)
    if asked and not asked & set(offer.sectors):
        return None  # a right-category offer in an unrelated sector is noise, not a lead
    sector = len(asked & set(offer.sectors)) / len(asked) if asked else 0.5
    if not offer.stages:
        stage = 0.5
    else:
        stage = 1.0 if ask.stage and ask.stage in offer.stages else 0.0
    text = word_overlap(ask.description, offer.description)
    fit = penalty * (fc.base + fc.sector * sector + fc.stage * stage + fc.text * text)
    shared = sorted(asked & set(offer.sectors))
    parts = [cat_note]
    parts.append(f"sectors {', '.join(shared)}" if shared else "no shared sector")
    if offer.stages:
        parts.append(f"invests/serves at {ask.stage}" if stage else f"stage {ask.stage} not listed")
    if text > 0:
        common = sorted(tokens(ask.description) & tokens(offer.description))[:4]
        parts.append("description mentions " + ", ".join(common))
    return min(1.0, fit), "; ".join(parts)


def candidates(ds: Dataset, ask: Ask, cfg: Config) -> list[Candidate]:
    own = {ask.startup_id} | {a.person_id for a in ds.current_members(ask.startup_id)}
    best: dict[str, Candidate] = {}
    for offer in ds.offers:
        if offer.provider_id in own:
            continue
        scored = rule_fit(ask, offer, cfg)
        if scored is None:
            continue
        fit, why = scored
        if fit < cfg.fit.min_fit:
            continue
        cur = best.get(offer.provider_id)
        if cur is None or fit > cur.fit:
            best[offer.provider_id] = Candidate(offer.provider_id, fit, why, "rule", offer.offer_id)
    for row in ds.fit:  # supplied fit replaces the rule, and can add candidates the rule missed
        if row.ask_id == ask.ask_id and row.candidate_id not in own:
            best[row.candidate_id] = Candidate(row.candidate_id, row.fit, row.rationale, row.source)
    return sorted(best.values(), key=lambda c: (-c.fit, c.candidate_id))


def targets_for(net: Network, candidate_id: str) -> set[str]:
    if candidate_id in net.ds.orgs:
        return net.org_targets(candidate_id)
    return {candidate_id} if candidate_id in net.ds.people else set()


def rank_ask(net: Network, ask: Ask, k: int | None = None) -> tuple[list[Suggestion], list[Suggestion]]:
    """(reachable sorted by value, unreachable sorted by fit)."""
    sources = net.startup_sources(ask.startup_id)
    reachable, unreachable = [], []
    for cand in candidates(net.ds, ask, net.cfg):
        targets = targets_for(net, cand.candidate_id)
        routes = net.routes(sources, targets, k=k) if targets else []
        s = Suggestion(ask, cand, routes, len(targets))
        (reachable if routes else unreachable).append(s)
    reachable.sort(key=lambda s: (-s.value, s.candidate.candidate_id))
    return reachable, unreachable
