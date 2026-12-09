"""Build the larger invented community used by the demo page (data/fixtures/showcase).

It starts from the 20 hand-built people in data/fixtures/demo (so the brief's example route
is unchanged) and grows a realistic community around them: more labs, startups, Catalysts,
funds, corporates and service providers, with the same kinds of evidence. Everything is
invented and deterministic for a given seed. Rebuild with `deshgraph showcase`.
"""

from __future__ import annotations

import itertools
import random
from pathlib import Path

from .simulate import FIRST, LAST
from .store import (
    Affiliation,
    Ask,
    Link,
    Offer,
    Org,
    Person,
    Rating,
    Request,
    read_table,
    write_table,
)

YEAR = 2026

LABS = [
    ("Photonics and Sensing Lab", "photonics"),
    ("Soft Matter Lab", "materials"),
    ("Energy Storage Lab", "energy"),
    ("Biointerfaces Lab", "medtech"),
    ("Autonomy Lab", "robotics"),
    ("Crop Systems Lab", "agriculture"),
    ("Carbon Chemistry Lab", "climate"),
]
STARTUPS = [
    ("Tidewrack Energy", "energy", "Long-duration storage from abundant salts", "Energy Storage Lab"),
    ("Pellucid Sensing", "photonics", "Chip-scale spectrometers for process lines", "Photonics and Sensing Lab"),
    ("Marrowline Medical", "medtech", "Bone-healing implant coatings", "Biointerfaces Lab"),
    ("Graftwell Ag", "agriculture", "Root-zone sensors for specialty crops", "Crop Systems Lab"),
    ("Stillwater Carbon", "climate", "Low-energy carbon capture sorbents", "Carbon Chemistry Lab"),
    ("Ossian Photonics", "photonics", "Tunable lasers for gas sensing", "Photonics and Sensing Lab"),
    ("Brindle Autonomy", "robotics", "Autonomy kits for warehouse vehicles", "Autonomy Lab"),
    ("Loamworks", "agriculture", "Soil carbon measurement at field scale", "Crop Systems Lab"),
    ("Cinderpath Materials", "materials", "Self-healing polymer coatings", "Soft Matter Lab"),
    ("Hollowreed Bio", "biotech", "Cell-free enzyme manufacturing", "Biointerfaces Lab"),
]
FUNDS = [
    ("Saltmarsh Ventures", ["energy", "climate"], ["seed", "series_a"]),
    ("Longtable Capital", ["agriculture", "climate"], ["seed"]),
    ("Ardent Row Partners", ["medtech", "biotech"], ["seed", "series_a"]),
    ("Kiln Street Ventures", ["materials", "photonics", "industrial"], ["seed"]),
    ("Wexcombe Capital", ["robotics", "photonics"], ["series_a"]),
    ("Third Meridian", ["energy", "materials", "climate"], ["series_a", "series_b"]),
]
CORPS = [
    ("Orrin Dynamics", ["robotics", "industrial"], "pilot", "Pilots of autonomy and inspection systems in logistics sites"),
    ("Castellane Energy", ["energy", "climate"], "pilot", "Grid-scale storage and capture demonstration sites"),
    ("Thornbury Medical", ["medtech", "biotech"], "partnership", "Co-development and licensing of implant technologies"),
    ("Vantry Agriscience", ["agriculture"], "pilot", "Field trials of sensing and soil technologies"),
    ("Pallas Semiconductor", ["photonics", "materials"], "partnership", "Foundry access and joint development for photonic chips"),
    ("Greywether Utilities", ["water", "energy", "climate"], "pilot", "Utility-scale pilots for water and carbon technologies"),
    ("Solenne Materials", ["materials", "industrial"], "partnership", "Joint development of coatings and polymers"),
]
PROVIDERS = [
    ("Fernside Prototyping", ["photonics", "robotics", "medtech"], "manufacturing", "Rapid prototyping and small-batch builds of instruments and devices"),
    ("Quorum Regulatory Partners", ["medtech", "biotech"], "testing", "Regulatory strategy, device testing and submissions"),
    ("Lathe and Loom Manufacturing", ["materials", "energy", "industrial"], "manufacturing", "Pilot-scale production of coatings, cells and modules"),
    ("Meadowgate Field Labs", ["agriculture", "climate"], "testing", "Independent field validation and soil testing"),
]
ASK_TEXT = {
    "funding": "Raise a {stage} round to reach the next technical milestone",
    "pilot": "Find a site to pilot the technology with a real operator",
    "manufacturing": "Find a partner to build the first small production batch",
    "partnership": "Find a corporate partner for joint development",
    "testing": "Get independent testing to back up performance claims",
}


def build(src: Path, out: Path, seed: int = 11) -> dict[str, int]:
    rng = random.Random(seed)
    people = read_table(src, "people")
    orgs = read_table(src, "orgs")
    affs = read_table(src, "affiliations")
    links = read_table(src, "links")
    ratings = read_table(src, "ratings")
    offers = read_table(src, "offers")
    asks = read_table(src, "asks")
    fit = read_table(src, "fit")
    requests = read_table(src, "requests")

    used = {p.full_name for p in people}
    pnum = itertools.count(len(people) + 1)
    onum = itertools.count(100)
    fnum = itertools.count(len(offers) + 1)
    wnum = itertools.count(1000)

    def person(role: str, seed_person: bool) -> str:
        while True:
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            if name not in used:
                used.add(name)
                break
        pid = f"P{next(pnum):03d}"
        people.append(Person(pid, name, (), role, (), (), seed_person))
        return pid

    def org(name, kind, sectors, stage="", status="active", year=None, desc="") -> str:
        oid = f"O{next(onum)}"
        orgs.append(Org(oid, name, kind, tuple(sectors), stage, status, year, None, "MA" if kind == "startup" else "", (), desc))
        return oid

    def group(source, link_type, proof, year, members, n=None):
        members = list(dict.fromkeys(members))
        for a, b in itertools.combinations(members, 2):
            links.append(Link(a, b, source, link_type, year, n, proof))

    # labs
    labs = {}
    for name, sector in LABS:
        oid = org(name, "lab", [sector], desc="University research lab")
        fac = person("faculty", True)
        affs.append(Affiliation(fac, oid, "faculty", "Principal investigator", rng.randint(2005, 2016)))
        members = [person("other", False) for _ in range(5)]
        for m in members:
            affs.append(Affiliation(m, oid, "member", "Researcher", rng.randint(2018, 2024)))
        labs[name] = (oid, fac, members, sector)
    facs = [v[1] for v in labs.values()] + ["P003", "P007", "P010", "P018"]

    # funds, corporates, providers
    funds = []
    for name, sectors, stages in FUNDS:
        oid = org(name, "investor", sectors, ";".join(stages), desc="Venture fund")
        partners = [person("investor", False) for _ in range(rng.randint(2, 3))]
        for p in partners:
            affs.append(Affiliation(p, oid, "partner", "Partner", rng.randint(2012, 2021)))
        offers.append(Offer(f"F{next(fnum):03d}", oid, "funding", tuple(sectors), tuple(stages), f"Investment in {' and '.join(sectors)} companies"))
        funds.append((oid, partners, sectors))
    corps = []
    for name, sectors, cat, desc in CORPS:
        oid = org(name, "corporate", sectors, desc=desc)
        staff = [person("corporate", False) for _ in range(rng.randint(2, 3))]
        for p in staff:
            affs.append(Affiliation(p, oid, "employee", rng.choice(["VP Technology", "Head of Partnerships", "Director of Innovation"]), rng.randint(2012, 2022)))
        offers.append(Offer(f"F{next(fnum):03d}", oid, cat, tuple(sectors), (), desc))
        corps.append((oid, staff, sectors))
    provs = []
    for name, sectors, cat, desc in PROVIDERS:
        oid = org(name, "provider", sectors, desc=desc)
        p = person("provider", False)
        affs.append(Affiliation(p, oid, "employee", "Head of Business Development", rng.randint(2015, 2022)))
        offers.append(Offer(f"F{next(fnum):03d}", oid, cat, tuple(sectors), ("seed", "series_a"), desc))
        provs.append((oid, [p], sectors))

    # Catalysts, each with a past employer they still know people at
    catalysts = []
    for i in range(13):
        c = person("catalyst", True)
        past_oid, past_staff, sectors = rng.choice(corps + funds + provs)
        left = rng.randint(2017, 2024)
        affs.append(Affiliation(c, past_oid, "employee", "Former executive", rng.randint(2004, 2012), left))
        catalysts.append(c)
        old = rng.choice(past_staff)
        if rng.random() < 0.6:
            group("patentsview", "coinventor", f"US-FIX-C{i:02d}", rng.randint(left - 4, left), [c, old], 2)
        links.append(Link(c, old, "linkedin", "linkedin", rng.randint(2012, 2022), None, f"LI-FIX-EXPORT-{c}"))
        # their LinkedIn export also reaches a few other target people
        others = [p for _, ps, _ in rng.sample(corps + funds + provs, 4) for p in ps[:1] if p != old]
        for o in others:
            links.append(Link(c, o, "linkedin", "linkedin", rng.randint(2014, 2025), None, f"LI-FIX-EXPORT-{c}"))
        rated = [old] + others[:2]
        for o, r in zip(rated, rng.sample(["gladly", "gladly", "could_ask", "could_ask", "barely_know"], len(rated))):
            ratings.append(Rating(c, o, r, f"{YEAR}-{rng.randint(8, 11):02d}-{rng.randint(1, 28):02d}", "would_respond"))
        offers.append(Offer(f"F{next(fnum):03d}", c, rng.choice(["funding", "manufacturing", "partnership", "pilot"]), tuple(sectors), (), "Advice and introductions from an experienced operator"))
    all_catalysts = catalysts + ["P004", "P008", "P011", "P020"]

    # startups
    anum = itertools.count(len(asks) + 1)
    for i, (name, sector, desc, lab_name) in enumerate(STARTUPS):
        lab_oid, fac, members, _ = labs[lab_name]
        year = rng.randint(2019, 2025)
        oid = org(name, "startup", [sector], "seed", "active", year, desc)
        f1 = person("founder", True)
        f2 = rng.choice(members) if rng.random() < 0.5 else person("founder", True)
        people[:] = [Person(p.person_id, p.full_name, p.aliases, "founder", p.openalex_ids, p.patentsview_ids, True, p.monthly_capacity) if p.person_id == f2 else p for p in people]
        for f, title in ((f1, "CEO"), (f2, "CTO")):
            affs.append(Affiliation(f, oid, "founder", title, year))
        affs.append(Affiliation(fac, oid, "advisor", "Faculty lead", year))
        links.append(Link(f1, f2, "deshpande", "cofounder", year, None, oid))
        for _ in range(rng.randint(1, 3)):
            authors = [f1, f2, fac] + rng.sample(members, rng.randint(0, 2))
            group("openalex", "coauthor", f"W-FIX-{next(wnum)}", rng.randint(year - 3, YEAR), authors, len(set(authors)) + rng.randint(0, 3))
        group("patentsview", "coinventor", f"US-FIX-S{i:02d}", rng.randint(year - 1, YEAR), [f1, f2, fac], 3)
        fitting = [f for f in funds if sector in f[2]] or funds
        if rng.random() < 0.75:
            f_oid, partners, _ = rng.choice(fitting)
            group("formd", "same_filing", f"FD-FIX-S{i:02d}", rng.randint(year, YEAR), [f1, f2, rng.choice(partners)])
        for c in rng.sample(all_catalysts, rng.randint(1, 2)):
            group("deshpande", "mentored", f"DC-FIX-MENTOR-S{i:02d}-{c}", rng.randint(max(year, 2022), YEAR), [f1, f2, c])
            if rng.random() < 0.5:
                ratings.append(Rating(c, f1, rng.choice(["gladly", "gladly", "could_ask"]), f"{YEAR}-{rng.randint(8, 11):02d}-{rng.randint(1, 28):02d}"))
        for cat in rng.sample(["funding", "pilot", "manufacturing", "partnership", "testing"], rng.randint(1, 2)):
            asks.append(Ask(f"A{next(anum):03d}", oid, cat, (sector,), "seed", ASK_TEXT[cat].format(stage="seed") + f" ({desc.lower()})", f"{YEAR}-11-{rng.randint(10, 30):02d}", "open"))

    # cross-lab papers, grants, events
    for _ in range(10):
        a, b = rng.sample(facs, 2)
        group("openalex", "coauthor", f"W-FIX-{next(wnum)}", rng.randint(2016, YEAR), [a, b], rng.randint(3, 14))
    for k in range(4):
        group("deshpande", "co_grantee", f"DC-FIX-GRANT-X{k}", rng.randint(2018, YEAR), rng.sample(facs, 2))
    community = [p.person_id for p in people if p.is_seed]
    for k in range(3):
        group("deshpande", "event", f"DC-FIX-EVENT-X{k}", YEAR - k % 2, rng.sample(community, 6))
    # a history of requests, so connectors have track records
    for k in range(18):
        c = rng.choice(catalysts)
        status = rng.choices(["accepted", "declined", "met", "no_response"], [5, 2, 3, 1])[0]
        requests.append(Request(f"R{100 + k}", f"{YEAR}-{rng.randint(4, 11):02d}-{rng.randint(1, 28):02d}", "", c, "", status, ""))

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    links = list({l.key: l for l in links}.values())
    for name, rows in (("people", people), ("orgs", orgs), ("affiliations", affs), ("links", links), ("ratings", ratings),
                       ("offers", offers), ("asks", asks), ("fit", fit), ("requests", requests)):
        write_table(out, name, rows)
    return {"people": len(people), "organisations": len(orgs), "evidence rows": len(links), "asks": len(asks), "ratings": len(ratings)}
