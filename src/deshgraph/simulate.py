"""A simulated community with hidden ground truth, for testing the engine without real data.

The generator builds an invented world (labs, startups, Catalysts, investors, corporates)
and the TRUE relationships in it: every co-founding, paper, patent, filing, mentoring
assignment, event and LinkedIn connection, plus friendships no source records. True
willingness to help comes from those events with TRUE parameters that deliberately differ
from the starting config, times each person's generosity.

It then produces what the sources would show, with realistic noise:
  * papers missing from OpenAlex, LinkedIn only for people who export it;
  * 40-author papers; names written as "R. J. Smith", nicknames, initials;
  * OpenAlex sometimes splitting one person into two author IDs;
  * homonyms: different people with the same name.

evaluate.py scores the engine against the truth.
"""

from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field
from pathlib import Path

from .store import (
    Affiliation,
    Ask,
    Item,
    Link,
    Mention,
    Offer,
    Org,
    Person,
    Rating,
    write_table,
)

FIRST = (
    "Ada Bram Cleo Dara Eli Fern Gus Hana Ivo Juno Kai Lior Mara Nico Odile Pax Quinn Rhea Soren Tova Ugo Vera "
    "Wynn Xavi Yara Zeno Alba Bodhi Cyra Dex Esme Finn Gia Hugo Isla Jace Kira Leif Mina Noor Orin Pia Remy Sage "
    "Teo Uma Vito Wren Yuki Zara Robert William Elizabeth Katherine Michael"
).split()
LAST = (
    "Abbott Brannigan Castell Delacroix Ellery Fairbanks Galloway Holloway Ingram Jessup Kessler Lindqvist "
    "Marchetti Nakashima Oyelaran Pemberton Quintero Rasmussen Sorensen Thackeray Underhill Valcourt Whitlock "
    "Xenakis Yarrow Zamora Ashdown Blackwood Carrow Dunmore Everly Fenwick Greer Hartigan Iverson Juarez Kimura "
    "Lockhart Moravec Northcott Okonkwo Prentiss Quayle Rourke Stavros Tremaine Ulrich Vasquez Wexler Yoshida"
).split()
NICK = {"Robert": "Rob", "William": "Bill", "Elizabeth": "Liz", "Katherine": "Kate", "Michael": "Mike"}

TRUE_PARAMS = {
    "cofounder": 0.85,
    "same_filing": 0.25,
    "coinventor": 0.6,
    "coauthor@10": 0.3,
    "coauthor@25": 0.12,
    "mentored": 0.7,
    "co_grantee": 0.35,
    "event": 0.08,
    "linkedin": 0.06,
    "half_life": 4.0,
}
CATEGORY = {
    "cofounder": "company",
    "same_filing": "company",
    "coinventor": "research",
    "coauthor": "research",
    "mentored": "mentoring",
    "co_grantee": "center",
    "event": "center",
    "linkedin": "linkedin",
}
YEAR = 2026


@dataclass
class World:
    people: list[Person] = field(default_factory=list)
    orgs: list[Org] = field(default_factory=list)
    affiliations: list[Affiliation] = field(default_factory=list)
    true_links: list[Link] = field(default_factory=list)  # every true event
    links: list[Link] = field(default_factory=list)  # what the sources show
    hidden: dict[tuple[str, str], float] = field(default_factory=dict)  # unrecorded friendships
    generosity: dict[str, float] = field(default_factory=dict)
    true_will: dict[tuple[str, str], float] = field(default_factory=dict)  # (helper, asker)
    ratings: list[Rating] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    asks: list[Ask] = field(default_factory=list)
    mentions: list[Mention] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    identity: dict[str, str] = field(default_factory=dict)  # mention key -> true person
    exporters: set[str] = field(default_factory=set)

    def person(self, pid: str) -> Person:
        return next(p for p in self.people if p.person_id == pid)


def _param(link: Link) -> str | None:
    if link.link_type == "coauthor":
        if link.n_people is None or link.n_people <= 10:
            return "coauthor@10"
        return "coauthor@25" if link.n_people <= 25 else None
    return link.link_type


def true_strength(links: list[Link], hidden: float, orgs: dict[str, Org]) -> float:
    """Noisy-OR over categories with TRUE parameters (and research capped as in the config)."""
    by_cat: dict[str, list[tuple[float, float]]] = {}
    for l in links:
        p = _param(l)
        if p is None:
            continue
        ongoing = l.link_type == "cofounder" and orgs.get(l.proof) and orgs[l.proof].status == "active"
        age = 0 if ongoing else max(0, YEAR - (l.last_year or YEAR - 10))
        fade = 1.0 if l.link_type == "linkedin" else 0.5 ** (age / TRUE_PARAMS["half_life"])
        by_cat.setdefault(CATEGORY[l.link_type], []).append((TRUE_PARAMS[p] * fade, fade))
    remaining = 1.0 - hidden
    for cat, vals in by_cat.items():
        vals.sort(reverse=True)
        v = min(0.8, vals[0][0] + sum(0.05 * f for _, f in vals[1:])) if cat == "research" else vals[0][0]
        remaining *= 1.0 - v
    return 1.0 - remaining


def simulate(seed: int = 7, n_startups: int = 10, n_ratings: int = 160) -> World:
    rng = random.Random(seed)
    w = World()
    used_names: set[str] = set()
    counter = itertools.count(1)

    def new_person(role: str, is_seed: bool, name: str | None = None) -> str:
        pid = f"P{next(counter):03d}"
        if name is None:
            while True:
                name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                if name not in used_names:
                    break
        used_names.add(name)
        w.people.append(Person(pid, name, (), role, (), (), is_seed))
        w.generosity[pid] = rng.uniform(0.7, 1.1)
        return pid

    def org(oid, name, kind, sectors=(), status="active", year=None, stage=""):
        w.orgs.append(Org(oid, name, kind, tuple(sectors), stage, status, year))
        return oid

    def aff(pid, oid, rel, start=None, end=None):
        w.affiliations.append(Affiliation(pid, oid, rel, "", start, end))

    sectors = ["water", "robotics", "biotech", "energy", "materials"]
    # labs and their members
    labs = {}
    for i in range(6):
        oid = org(f"O1{i:02d}", f"Sim Lab {i}", "lab", [sectors[i % 5]])
        fac = new_person("faculty", True)
        aff(fac, oid, "faculty", 2005)
        members = [new_person("other", False) for _ in range(4)]
        for m in members:
            aff(m, oid, "member", rng.randint(2012, 2022))
        labs[oid] = (fac, members, sectors[i % 5])
    outside = [new_person("other", False) for _ in range(14)]
    # investors, corporates, providers
    funds = []
    for i in range(5):
        oid = org(f"O2{i:02d}", f"Sim Fund {i}", "investor", rng.sample(sectors, 2), stage="seed")
        partners = [new_person("investor", False) for _ in range(rng.randint(1, 2))]
        for p in partners:
            aff(p, oid, "partner", 2015)
        funds.append((oid, partners))
    corps = []
    for i in range(5):
        oid = org(f"O3{i:02d}", f"Sim Corp {i}", "corporate", rng.sample(sectors, 2))
        staff = [new_person("corporate", False) for _ in range(rng.randint(1, 2))]
        for p in staff:
            aff(p, oid, "employee", 2014)
        corps.append((oid, staff))
    for i in range(3):
        oid = org(f"O4{i:02d}", f"Sim Provider {i}", "provider", rng.sample(sectors, 2))
        aff(new_person("provider", False), oid, "employee", 2016)
    # Catalysts: former employees of corporates or funds
    catalysts = []
    for _ in range(8):
        c = new_person("catalyst", True)
        past_org, past_staff = rng.choice(corps + funds)
        aff(c, past_org, "employee", 2005, rng.randint(2016, 2023))
        catalysts.append((c, past_org, past_staff))
    # Homonyms: an outside researcher shares a name with a lab faculty member.
    for fac_oid in list(labs)[:3]:
        fac = labs[fac_oid][0]
        twin = new_person("other", False, name=w.person(fac).full_name)
        outside.append(twin)
        used_names.add(w.person(fac).full_name)

    events: list[Link] = []
    item_list: list[tuple[str, str, int, int, list[str]]] = []  # (source, proof, year, n_people, people)

    def record(source, link_type, proof, year, people, n_people=None):
        people = list(dict.fromkeys(people))
        for a, b in itertools.combinations(people, 2):
            events.append(Link(a, b, source, link_type, year, n_people, proof))
        item_list.append((source, link_type, proof, year, n_people or len(people), people))

    # startups
    startups = []
    lab_ids = list(labs)
    for i in range(n_startups):
        lab = rng.choice(lab_ids)
        fac, members, sector = labs[lab]
        year = rng.randint(2014, 2025)
        status = "active" if rng.random() < 0.8 else "acquired"
        oid = org(f"O0{i:02d}", f"Sim Startup {i}", "startup", [sector], status, year, "seed")
        founders = rng.sample(members, 2) if rng.random() < 0.7 else [rng.choice(members), new_person("founder", True)]
        w.people = [Person(p.person_id, p.full_name, p.aliases, "founder" if p.person_id in founders else p.role, (), (), p.is_seed or p.person_id in founders) for p in w.people]
        for f in founders:
            aff(f, oid, "founder", year, None if status == "active" else year + 5)
        aff(fac, oid, "advisor", year)
        team = founders + ([fac] if rng.random() < 0.5 else [])
        record("deshpande", "cofounder", oid, year if status == "active" else year + 5, team)
        startups.append((oid, founders, fac, sector, year))
        for k in range(rng.randint(1, 2)):
            record("patentsview", "coinventor", f"US-SIM-{i}-{k}", rng.randint(year - 2, YEAR), founders + [fac], None)
        for k in range(rng.randint(1, 2)):
            fund, partners = rng.choice(funds)
            record("formd", "same_filing", f"FD-SIM-{i}-{k}", rng.randint(year, YEAR), founders + [rng.choice(partners)])
        for cat, past_org, past_staff in rng.sample(catalysts, rng.randint(1, 2)):
            record("deshpande", "mentored", f"DC-SIM-M-{i}-{cat}", rng.randint(max(year, 2020), YEAR), founders + [cat])
    # papers
    pid_counter = itertools.count(1)
    for lab, (fac, members, sector) in labs.items():
        for _ in range(12):
            authors = [fac] + rng.sample(members, rng.randint(1, 3))
            if rng.random() < 0.3:
                authors.append(rng.choice(outside))
            if rng.random() < 0.1:
                authors.append(rng.choice(rng.choice(corps)[1]))
            n = len(authors)
            if rng.random() < 0.08:
                n = rng.randint(30, 60)  # big collaboration: most authors are untracked
            elif rng.random() < 0.15:
                n = rng.randint(11, 20)
            record("openalex", "coauthor", f"W-SIM-{next(pid_counter):04d}", rng.randint(2010, YEAR), authors, n)
    # corporate patents with Catalysts who used to work there
    for cat, past_org, past_staff in catalysts:
        if past_staff and rng.random() < 0.6:
            record("patentsview", "coinventor", f"US-SIM-C-{cat}", rng.randint(2008, 2020), [cat, rng.choice(past_staff)])
    # grants and events
    facs = [labs[l][0] for l in labs]
    for k in range(4):
        record("deshpande", "co_grantee", f"DC-SIM-G-{k}", rng.randint(2015, YEAR), rng.sample(facs, 2))
    community = [p.person_id for p in w.people if p.is_seed]
    for k in range(2):
        record("deshpande", "event", f"DC-SIM-E-{k}", YEAR - k, rng.sample(community, 8))
    # unrecorded friendships
    everyone = [p.person_id for p in w.people]
    for _ in range(40):
        a, b = rng.sample(everyone, 2)
        w.hidden[(min(a, b), max(a, b))] = rng.uniform(0.2, 0.6)

    orgs = {o.org_id: o for o in w.orgs}
    w.true_links = events
    pair_events: dict[tuple[str, str], list[Link]] = {}
    for l in events:
        pair_events.setdefault(l.pair, []).append(l)
    base: dict[tuple[str, str], float] = {}
    for pair in sorted(set(pair_events) | set(w.hidden)):
        base[pair] = true_strength(pair_events.get(pair, []), w.hidden.get(pair, 0.0), orgs)
    # LinkedIn: real ties connect often, plus a few acquaintances
    li = set()
    for pair, s in sorted(base.items()):
        if rng.random() < min(0.9, 0.3 + s):
            li.add(pair)
    for p in everyone:
        for q in rng.sample(everyone, 2):
            if p != q:
                li.add((min(p, q), max(p, q)))
    li_years = {pair: rng.randint(2010, YEAR) for pair in sorted(li)}
    for pair in sorted(li):
        pair_events.setdefault(pair, []).append(Link(pair[0], pair[1], "linkedin", "linkedin", li_years[pair], None, "LI-TRUE"))
        base[pair] = true_strength(pair_events[pair], w.hidden.get(pair, 0.0), orgs)
    for (a, b), s in base.items():
        w.true_will[(a, b)] = min(0.99, s * w.generosity[a])
        w.true_will[(b, a)] = min(0.99, s * w.generosity[b])

    # what the sources show
    observe = {"openalex": 0.85, "patentsview": 0.95, "formd": 0.9, "deshpande": 1.0}
    seen_items = set()
    for it in item_list:
        if rng.random() < observe[it[0]]:
            seen_items.add(it[2])
    w.links = [l for l in events if l.proof in seen_items]
    w.exporters = {p for p in community if rng.random() < 0.4}
    for (a, b) in sorted(li):
        owner = a if a in w.exporters else b if b in w.exporters else None
        if owner:
            w.links.append(Link(a, b, "linkedin", "linkedin", li_years[(a, b)], None, f"LI-SIM-{owner}"))

    # ratings: community members rate people they have evidence with
    observed_pairs = sorted({l.pair for l in w.links})
    rng.shuffle(observed_pairs)
    for a, b in observed_pairs:
        if len(w.ratings) >= n_ratings:
            break
        rater, contact = (a, b) if a in community else (b, a) if b in community else (None, None)
        if rater is None:
            continue
        u = w.true_will[(rater, contact)] + rng.gauss(0, 0.08)
        rating = "gladly" if u >= 0.65 else "could_ask" if u >= 0.3 else "barely_know" if u >= 0.06 else "no"
        w.ratings.append(Rating(rater, contact, rating, f"{YEAR}-0{rng.randint(1, 9)}-15"))

    # offers and asks so the matching layer can run
    for oid, partners in funds:
        o = orgs[oid]
        w.offers.append(Offer(f"F-{oid}", oid, "funding", o.sectors, ("seed",), "Seed investment"))
    for oid, staff in corps:
        o = orgs[oid]
        w.offers.append(Offer(f"F-{oid}", oid, "pilot", o.sectors, (), "Industrial pilots"))
    for i, (oid, founders, fac, sector, year) in enumerate(startups):
        if orgs[oid].status == "active":
            w.asks.append(Ask(f"A{i:03d}", oid, rng.choice(["funding", "pilot"]), (sector,), "seed", "Next milestone", f"{YEAR}-11-01"))

    _make_mentions(w, rng, item_list, seen_items)
    return w


def _variant(name: str, rng: random.Random) -> str:
    first, last = name.split(" ", 1)
    r = rng.random()
    if r < 0.5:
        return name
    if r < 0.75:
        return f"{first[0]}. {last}"
    if r < 0.9 and first in NICK:
        return f"{NICK[first]} {last}"
    return f"{last}, {first}"


def _make_mentions(w: World, rng: random.Random, item_list, seen_items) -> None:
    """OpenAlex/PatentsView-style mentions: author IDs, with some people split in two."""
    split = {p.person_id for p in w.people if rng.random() < 0.1}
    orgs_of = {}
    by_id = {o.org_id: o for o in w.orgs}
    for a in w.affiliations:
        if a.end_year is None and by_id[a.org_id].kind in ("lab", "corporate", "investor"):
            orgs_of.setdefault(a.person_id, []).append(by_id[a.org_id].name)
    made = {}
    for source, link_type, proof, year, n_people, people in item_list:
        if proof not in seen_items or source not in ("openalex", "patentsview"):
            continue
        keys = []
        for pid in people:
            sid = f"{'A' if source == 'openalex' else 'I'}-SIM-{pid}"
            if pid in split and rng.random() < 0.5:
                sid += "b"
            key = f"{source}:{sid}"
            if key not in made:
                made[key] = Mention(key, source, _variant(w.person(pid).full_name, rng), sid, tuple(orgs_of.get(pid, ())), year)
                w.identity[key] = pid
            keys.append(key)
        w.items.append(Item(source, proof, link_type, year, n_people, tuple(keys)))
    w.mentions = list(made.values())


def write_world(w: World, path: str | Path) -> Path:
    """Write the observed side of the world as a normal data directory."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    write_table(path, "people", w.people)
    write_table(path, "orgs", w.orgs)
    write_table(path, "affiliations", w.affiliations)
    write_table(path, "links", w.links)
    write_table(path, "ratings", w.ratings)
    write_table(path, "offers", w.offers)
    write_table(path, "asks", w.asks)
    return path
