"""Identity resolution: which mentions in the sources are which people (handoff section 7).

A wrong merge creates false connections and is worse than a missed one. So:

  1. Match automatically only on a source ID already saved for a person, or on a saved
     review answer.
  2. Suggest a match when names are compatible AND at least one other fact agrees
     (organisation, or co-appearing with people already linked to the candidate).
  3. Every suggestion goes to review_queue.csv for a yes/no. Answers are saved in
     review_decisions.csv, so nothing is asked twice; a "yes" also saves the source ID.
  4. Otherwise keep them separate. A new person is only created when the mention links to
     at least two seed people, or belongs to a target organisation (the growth limit).

Identity is recomputed from (mentions, items, decisions) on every run and never edited in
place, so changing one decision row reverses a merge. A mention key of the form
"person:P004" refers to a known person directly (e.g. the owner of a LinkedIn export).
"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from .names import ParsedName, compatible, org_key, parse_name
from .store import Dataset, Item, Link, Mention, Person


def tombstone_keys(name: str = "", source_ids: Iterable[tuple[str, str]] = ()) -> set[str]:
    """Hashes that identify a forgotten person without storing who they were."""
    keys = set()
    if name:
        keys.add(_h("name:" + parse_name(name).key))
    for src, sid in source_ids:
        if sid:
            keys.add(_h(f"{src}:{sid}"))
    return keys


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()[:24]


@dataclass(frozen=True)
class Suggestion:
    left: str  # mention key, or person ID for a possible duplicate person
    right: str  # person ID
    left_name: str
    right_name: str
    reason: str


@dataclass(frozen=True)
class NewPerson:
    person_id: str
    full_name: str
    mention_keys: tuple[str, ...]
    reason: str
    source_ids: tuple[tuple[str, str], ...] = ()


@dataclass
class Resolution:
    assigned: dict[str, str] = field(default_factory=dict)  # mention key -> person ID
    how: dict[str, str] = field(default_factory=dict)
    suggestions: list[Suggestion] = field(default_factory=list)
    new_people: list[NewPerson] = field(default_factory=list)
    dropped: dict[str, str] = field(default_factory=dict)  # mention key -> reason
    pending: set[str] = field(default_factory=set)  # waiting for review

    def derived_links(self, items: Iterable[Item]) -> list[Link]:
        """One evidence row per pair of resolved people on each item."""
        out = []
        for it in items:
            pids = list(dict.fromkeys(self.assigned[k] for k in it.mention_keys if k in self.assigned))
            for i, a in enumerate(pids):
                for b in pids[i + 1 :]:
                    if a != b:
                        out.append(Link(a, b, it.source, it.link_type, it.year, it.n_people, it.proof))
        return list({l.key: l for l in out}.values())

    def summary(self) -> dict[str, int]:
        by_how = defaultdict(int)
        for h in self.how.values():
            by_how[h] += 1
        return {
            **{f"matched ({k})": v for k, v in sorted(by_how.items())},
            "waiting for review": len(self.pending),
            "dropped": len(self.dropped),
            "new people": len(self.new_people),
            "suggestions": len(self.suggestions),
        }


class _PersonIndex:
    def __init__(self, ds: Dataset):
        self.ds = ds
        self.by_source: dict[tuple[str, str], str] = {}
        self.by_last: dict[str, set[str]] = defaultdict(set)
        self.names: dict[str, list[ParsedName]] = defaultdict(list)
        self.orgs: dict[str, set[str]] = defaultdict(set)
        self.neighbors: dict[str, set[str]] = defaultdict(set)
        for p in ds.people.values():
            self.add(p)
        for a in ds.affiliations:
            o = ds.orgs.get(a.org_id)
            if o:
                self.orgs[a.person_id].update({org_key(o.name), *(org_key(x) for x in o.aliases)})
        for l in ds.links:
            self.neighbors[l.person_a].add(l.person_b)
            self.neighbors[l.person_b].add(l.person_a)

    def add(self, p: Person, orgs: Iterable[str] = ()) -> None:
        for sid in p.openalex_ids:
            self.by_source[("openalex", sid)] = p.person_id
        for sid in p.patentsview_ids:
            self.by_source[("patentsview", sid)] = p.person_id
        for n in (p.full_name, *p.aliases):
            pn = parse_name(n)
            if pn.last:
                self.names[p.person_id].append(pn)
                self.by_last[pn.last_key].add(p.person_id)
                for part in pn.last_parts:
                    self.by_last[part].add(p.person_id)
        self.orgs[p.person_id].update(org_key(o) for o in orgs)

    def candidates(self, name: str) -> list[tuple[str, str]]:
        pn = parse_name(name)
        if not pn.last:
            return []
        pool = set(self.by_last.get(pn.last_key, set()))
        for part in pn.last_parts:
            pool |= self.by_last.get(part, set())
        out = []
        for pid in sorted(pool):
            for other in self.names[pid]:
                ok, why = compatible(pn, other)
                if ok:
                    out.append((pid, why))
                    break
        return out


def resolve(ds: Dataset, target_org_keys: set[str] | None = None, start_id: int | None = None) -> Resolution:
    res = Resolution()
    idx = _PersonIndex(ds)
    targets = target_org_keys if target_org_keys is not None else default_target_keys(ds)
    forgotten = {k for t in ds.forgotten for k in t.keys}
    decisions: dict[str, dict[str, bool]] = defaultdict(dict)
    for d in sorted(ds.decisions, key=lambda d: d.date):
        decisions[d.left][ds.resolve_id(d.right)] = d.yes

    items_of: dict[str, list[Item]] = defaultdict(list)
    for it in ds.items:
        for k in it.mention_keys:
            items_of[k].append(it)
    all_keys = sorted(set(ds.mentions) | set(items_of))

    # Pass 1: certain matches only.
    for key in all_keys:
        if key.startswith("person:"):
            pid = ds.resolve_id(key.split(":", 1)[1])
            if pid in ds.people:
                res.assigned[key], res.how[key] = pid, "known person"
            else:
                res.dropped[key] = "person no longer in people.csv"
            continue
        m = ds.mentions.get(key)
        if m is None:
            res.dropped[key] = "item lists a mention that is not in mentions.csv"
            continue
        if tombstone_keys(m.name, [(m.source, m.source_person_id)]) & forgotten:
            res.dropped[key] = "forgotten person"
            continue
        pid = idx.by_source.get((m.source, m.source_person_id)) if m.source_person_id else None
        if pid and pid in ds.people:
            res.assigned[key], res.how[key] = pid, "source id"
            continue
        yes = [p for p, ok in decisions.get(key, {}).items() if ok and p in ds.people]
        if yes:
            res.assigned[key], res.how[key] = yes[0], "reviewed"

    # Pass 2: suggestions, using pass-1 matches as context.
    def co_mentioned(key: str) -> set[str]:
        return {res.assigned[k] for it in items_of.get(key, []) for k in it.mention_keys if k != key and k in res.assigned}

    def facts_for(m: Mention, pid: str, co: set[str]) -> list[str]:
        facts = []
        shared_orgs = {org_key(o) for o in m.orgs} & idx.orgs.get(pid, set())
        if shared_orgs:
            facts.append(f"same organisation ({', '.join(sorted(shared_orgs))})")
        colleagues = co & (idx.neighbors.get(pid, set()) | {q for q, os in idx.orgs.items() if os & idx.orgs.get(pid, set()) and q != pid})
        if colleagues:
            facts.append("appears with " + ", ".join(ds.name(q) for q in sorted(colleagues)) + ", already linked to them")
        return facts

    unresolved = [k for k in all_keys if k not in res.assigned and k not in res.dropped]
    for key in unresolved:
        m = ds.mentions[key]
        co = co_mentioned(key)
        said_no = {p for p, ok in decisions.get(key, {}).items() if not ok}
        for pid, why in idx.candidates(m.name):
            if pid in said_no or pid in co:  # one person cannot appear twice on an item
                continue
            facts = facts_for(m, pid, co)
            if facts:
                res.suggestions.append(Suggestion(key, pid, m.name, ds.name(pid), f"{why}; " + "; ".join(facts)))
                res.pending.add(key)

    # Pass 3: the growth limit for everything still unknown.
    next_num = start_id or _next_person_number(ds)
    seeds = {pid for pid, p in ds.people.items() if p.is_seed}
    for key in unresolved:
        if key in res.pending:
            continue
        m = ds.mentions[key]
        co = co_mentioned(key)
        n_seeds = len(co & seeds)
        on_target = bool({org_key(o) for o in m.orgs} & targets)
        if n_seeds >= 2 or on_target:
            # A new person may still be a duplicate of someone created earlier in this run.
            dup = [(pid, why) for pid, why in idx.candidates(m.name) if pid not in ds.people]
            if dup:
                pid, why = dup[0]
                res.suggestions.append(Suggestion(key, pid, m.name, f"new: {pid}", f"{why}; also new in this import"))
                res.pending.add(key)
                continue
            pid = f"P{next_num:03d}"
            next_num += 1
            reason = f"links to {n_seeds} seed people" if n_seeds >= 2 else "works at a target organisation"
            sids = ((m.source, m.source_person_id),) if m.source_person_id else ()
            res.new_people.append(NewPerson(pid, m.name, (key,), reason, sids))
            res.assigned[key], res.how[key] = pid, "new person"
            idx.add(
                Person(pid, m.name, (), "other",
                       (m.source_person_id,) if m.source == "openalex" and m.source_person_id else (),
                       (m.source_person_id,) if m.source == "patentsview" and m.source_person_id else ()),
                m.orgs,
            )
        else:
            res.dropped[key] = f"growth limit: links to {n_seeds} seed people and no target organisation"

    res.suggestions.extend(duplicate_people(ds, idx, decisions))
    return res


def duplicate_people(ds: Dataset, idx: _PersonIndex, decisions) -> list[Suggestion]:
    """Pairs of existing people who may be one person (compatible names + a shared fact)."""
    out = []
    ids = sorted(ds.people)
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if b in decisions.get(a, {}) or a in decisions.get(b, {}):
                continue
            ok = any(compatible(x, y)[0] for x in idx.names[a] for y in idx.names[b])
            if not ok or b in idx.neighbors.get(a, set()):  # people already linked are two people
                continue
            shared = idx.orgs.get(a, set()) & idx.orgs.get(b, set())
            if shared:
                out.append(Suggestion(a, b, ds.name(a), ds.name(b), f"possible duplicate person; same organisation ({', '.join(sorted(shared))})"))
    return out


def default_target_keys(ds: Dataset) -> set[str]:
    from .graph import target_orgs

    keys = set()
    for oid in target_orgs(ds):
        o = ds.orgs[oid]
        keys.add(org_key(o.name))
        keys.update(org_key(a) for a in o.aliases)
    return keys


def _next_person_number(ds: Dataset) -> int:
    used = set(ds.people) | set(ds.merged_into) | {t.person_id for t in ds.forgotten}
    nums = [int(m.group(1)) for pid in used if (m := re.fullmatch(r"P(\d+)", pid))]
    return max(nums, default=0) + 1
