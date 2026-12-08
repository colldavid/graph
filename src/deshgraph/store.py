"""Typed records and the CSV data directory.

A data directory holds one CSV per table. People edit the input tables by hand (people,
orgs, affiliations, ratings, offers, asks, request log, review decisions). Source importers
add to mentions/items and the evidence ledger (links.csv). Everything else is derived on
each run and never stored, so a changed decision or config takes effect immediately.

Two directories are used:
  data/fixtures/demo   invented people only (committed)
  data/private         real data (git-ignored)
"""

from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Iterable, TypeVar

from .ids import UnionFind

T = TypeVar("T")

ROLES = ("founder", "faculty", "catalyst", "investor", "corporate", "provider", "other")
SOURCES = ("openalex", "patentsview", "formd", "deshpande", "linkedin", "manual")
RATING_KINDS = ("would_introduce", "would_respond")


def _split(value: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in (value or "").split(";") if v.strip())


def _join(values: Iterable[str]) -> str:
    return ";".join(values)


def _int(value: str) -> int | None:
    value = (value or "").strip()
    return int(float(value)) if value else None


def _bool(value: str) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "y"}


def _str_or_blank(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (tuple, list)):
        return _join(value)
    return str(value)


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Person:
    person_id: str
    full_name: str
    aliases: tuple[str, ...] = ()
    role: str = "other"
    openalex_ids: tuple[str, ...] = ()
    patentsview_ids: tuple[str, ...] = ()
    is_seed: bool = False
    monthly_capacity: int | None = None

    @classmethod
    def from_row(cls, r: dict) -> "Person":
        return cls(
            person_id=r["person_id"].strip(),
            full_name=r["full_name"].strip(),
            aliases=_split(r.get("aliases", "")),
            role=(r.get("role") or "other").strip() or "other",
            openalex_ids=_split(r.get("openalex_ids", "")),
            patentsview_ids=_split(r.get("patentsview_ids", "")),
            is_seed=_bool(r.get("is_seed", "")),
            monthly_capacity=_int(r.get("monthly_capacity", "")),
        )


@dataclass(frozen=True)
class Org:
    org_id: str
    name: str
    kind: str = "other"  # startup, investor, corporate, provider, lab, other
    sectors: tuple[str, ...] = ()
    stage: str = ""
    status: str = "active"  # active, acquired, closed, unknown
    founded_year: int | None = None
    ended_year: int | None = None
    state: str = ""
    aliases: tuple[str, ...] = ()
    description: str = ""

    @classmethod
    def from_row(cls, r: dict) -> "Org":
        return cls(
            org_id=r["org_id"].strip(),
            name=r["name"].strip(),
            kind=(r.get("kind") or "other").strip(),
            sectors=_split(r.get("sectors", "")),
            stage=(r.get("stage") or "").strip(),
            status=(r.get("status") or "unknown").strip() or "unknown",
            founded_year=_int(r.get("founded_year", "")),
            ended_year=_int(r.get("ended_year", "")),
            state=(r.get("state") or "").strip(),
            aliases=_split(r.get("aliases", "")),
            description=(r.get("description") or "").strip(),
        )


@dataclass(frozen=True)
class Affiliation:
    person_id: str
    org_id: str
    relation: str  # founder, employee, partner, director, faculty, advisor, member
    title: str = ""
    start_year: int | None = None
    end_year: int | None = None

    @property
    def current(self) -> bool:
        return self.end_year is None

    @classmethod
    def from_row(cls, r: dict) -> "Affiliation":
        return cls(
            person_id=r["person_id"].strip(),
            org_id=r["org_id"].strip(),
            relation=(r.get("relation") or "member").strip(),
            title=(r.get("title") or "").strip(),
            start_year=_int(r.get("start_year", "")),
            end_year=_int(r.get("end_year", "")),
        )


@dataclass(frozen=True)
class Link:
    """One piece of evidence that two people know each other (links.csv)."""

    person_a: str
    person_b: str
    source: str
    link_type: str
    last_year: int | None
    n_people: int | None
    proof: str

    def __post_init__(self):
        if self.person_a == self.person_b:
            raise ValueError(f"self-link for {self.person_a} ({self.proof})")
        if self.person_a > self.person_b:  # smaller ID first, always
            a, b = self.person_b, self.person_a
            object.__setattr__(self, "person_a", a)
            object.__setattr__(self, "person_b", b)
        if not self.proof:
            raise ValueError("every link needs a proof (paper, patent, filing or record)")

    @property
    def pair(self) -> tuple[str, str]:
        return (self.person_a, self.person_b)

    @property
    def key(self) -> tuple[str, str, str, str, str]:
        """Identity of one piece of evidence: reloading the same item must not duplicate it."""
        return (self.person_a, self.person_b, self.source, self.link_type, self.proof)

    @classmethod
    def from_row(cls, r: dict) -> "Link":
        return cls(
            person_a=r["person_a"].strip(),
            person_b=r["person_b"].strip(),
            source=r["source"].strip(),
            link_type=r["link_type"].strip(),
            last_year=_int(r.get("last_year", "")),
            n_people=_int(r.get("n_people", "")),
            proof=r["proof"].strip(),
        )


@dataclass(frozen=True)
class Rating:
    """A person's own answer about a relationship.

    kind = would_introduce (the brief's question): the rater would introduce the contact
           to others, so the rater helps the contact.
    kind = would_respond: the contact would act on the rater's request (used when a
           connector rates people at target organisations), so the contact helps the rater.
    """

    rater: str
    contact: str
    rating: str
    date: str
    kind: str = "would_introduce"

    @property
    def helper(self) -> str:
        return self.rater if self.kind == "would_introduce" else self.contact

    @property
    def asker(self) -> str:
        return self.contact if self.kind == "would_introduce" else self.rater

    @classmethod
    def from_row(cls, r: dict) -> "Rating":
        kind = (r.get("kind") or "would_introduce").strip() or "would_introduce"
        if kind not in RATING_KINDS:
            raise ValueError(f"unknown rating kind {kind!r}")
        return cls(
            rater=r["rater"].strip(),
            contact=r["contact"].strip(),
            rating=r["rating"].strip(),
            date=(r.get("date") or "").strip(),
            kind=kind,
        )


@dataclass(frozen=True)
class Offer:
    offer_id: str
    provider_id: str  # an org_id or a person_id
    category: str
    sectors: tuple[str, ...] = ()
    stages: tuple[str, ...] = ()
    description: str = ""

    @classmethod
    def from_row(cls, r: dict) -> "Offer":
        return cls(
            offer_id=r["offer_id"].strip(),
            provider_id=r["provider_id"].strip(),
            category=r["category"].strip(),
            sectors=_split(r.get("sectors", "")),
            stages=_split(r.get("stages", "")),
            description=(r.get("description") or "").strip(),
        )


@dataclass(frozen=True)
class Ask:
    ask_id: str
    startup_id: str
    category: str
    sectors: tuple[str, ...] = ()
    stage: str = ""
    description: str = ""
    date: str = ""
    status: str = "open"

    @classmethod
    def from_row(cls, r: dict) -> "Ask":
        return cls(
            ask_id=r["ask_id"].strip(),
            startup_id=r["startup_id"].strip(),
            category=r["category"].strip(),
            sectors=_split(r.get("sectors", "")),
            stage=(r.get("stage") or "").strip(),
            description=(r.get("description") or "").strip(),
            date=(r.get("date") or "").strip(),
            status=(r.get("status") or "open").strip() or "open",
        )


@dataclass(frozen=True)
class FitRow:
    """Fit supplied from outside the engine (e.g. the needs agent), with its reasoning."""

    ask_id: str
    candidate_id: str
    fit: float
    rationale: str = ""
    source: str = "agent"

    @classmethod
    def from_row(cls, r: dict) -> "FitRow":
        return cls(
            ask_id=r["ask_id"].strip(),
            candidate_id=r["candidate_id"].strip(),
            fit=float(r["fit"]),
            rationale=(r.get("rationale") or "").strip(),
            source=(r.get("source") or "agent").strip(),
        )


@dataclass(frozen=True)
class Request:
    """One introduction request and what happened (request_log.csv)."""

    request_id: str
    date: str
    ask_id: str
    connector_id: str
    target_id: str
    status: str  # suggested, asked, accepted, declined, no_response, met, outcome
    note: str = ""

    @classmethod
    def from_row(cls, r: dict) -> "Request":
        return cls(
            request_id=r["request_id"].strip(),
            date=(r.get("date") or "").strip(),
            ask_id=(r.get("ask_id") or "").strip(),
            connector_id=(r.get("connector_id") or "").strip(),
            target_id=(r.get("target_id") or "").strip(),
            status=r["status"].strip(),
            note=(r.get("note") or "").strip(),
        )


@dataclass(frozen=True)
class Decision:
    """A saved review answer. left is a mention key or person ID; right is a person ID."""

    left: str
    right: str
    decision: str  # yes / no
    reason: str = ""
    date: str = ""

    @property
    def yes(self) -> bool:
        return self.decision.strip().lower() in {"yes", "y", "true", "1"}

    @classmethod
    def from_row(cls, r: dict) -> "Decision":
        return cls(
            left=r["left"].strip(),
            right=r["right"].strip(),
            decision=r["decision"].strip(),
            reason=(r.get("reason") or "").strip(),
            date=(r.get("date") or "").strip(),
        )


@dataclass(frozen=True)
class Mention:
    """One appearance of a person in a source, before we know who they are."""

    mention_key: str
    source: str
    name: str
    source_person_id: str = ""
    orgs: tuple[str, ...] = ()
    year: int | None = None

    @classmethod
    def from_row(cls, r: dict) -> "Mention":
        return cls(
            mention_key=r["mention_key"].strip(),
            source=r["source"].strip(),
            name=r["name"].strip(),
            source_person_id=(r.get("source_person_id") or "").strip(),
            orgs=_split(r.get("orgs", "")),
            year=_int(r.get("year", "")),
        )


@dataclass(frozen=True)
class Item:
    """One paper, patent, filing or export row group, listing the mentions on it."""

    source: str
    proof: str
    link_type: str
    year: int | None
    n_people: int | None
    mention_keys: tuple[str, ...]

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.source, self.link_type, self.proof)

    @classmethod
    def from_row(cls, r: dict) -> "Item":
        return cls(
            source=r["source"].strip(),
            proof=r["proof"].strip(),
            link_type=r["link_type"].strip(),
            year=_int(r.get("year", "")),
            n_people=_int(r.get("n_people", "")),
            mention_keys=_split(r.get("mention_keys", "")),
        )


@dataclass(frozen=True)
class Tombstone:
    """A forgotten person. Holds only hashes, so re-imports can skip them without keeping the name."""

    person_id: str
    date: str
    keys: tuple[str, ...]

    @classmethod
    def from_row(cls, r: dict) -> "Tombstone":
        return cls(person_id=r["person_id"].strip(), date=r.get("date", ""), keys=_split(r.get("keys", "")))


TABLES: dict[str, tuple[str, type]] = {
    "people": ("people.csv", Person),
    "orgs": ("orgs.csv", Org),
    "affiliations": ("affiliations.csv", Affiliation),
    "links": ("links.csv", Link),
    "ratings": ("ratings.csv", Rating),
    "offers": ("offers.csv", Offer),
    "asks": ("asks.csv", Ask),
    "fit": ("fit.csv", FitRow),
    "requests": ("request_log.csv", Request),
    "decisions": ("review_decisions.csv", Decision),
    "mentions": ("mentions.csv", Mention),
    "items": ("items.csv", Item),
    "forgotten": ("forgotten.csv", Tombstone),
}


def columns_for(record_type: type) -> list[str]:
    return [f.name for f in fields(record_type)]


# ---------------------------------------------------------------------------
# CSV helpers
# ---------------------------------------------------------------------------


def read_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.DictReader(fh)]
    # skip blank lines and comment rows (first cell starting with '#')
    return [
        r
        for r in rows
        if any((v or "").strip() for v in r.values())
        and not (next(iter(r.values())) or "").lstrip().startswith("#")
    ]


def write_records(path: Path, records: Iterable, record_type: type) -> None:
    cols = columns_for(record_type)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for rec in records:
            w.writerow([_str_or_blank(getattr(rec, c)) for c in cols])


def read_table(data_dir: Path, name: str) -> list:
    filename, record_type = TABLES[name]
    out = []
    for i, row in enumerate(read_rows(Path(data_dir) / filename), start=2):
        try:
            out.append(record_type.from_row(row))
        except Exception as exc:  # point at the exact line a person needs to fix
            raise ValueError(f"{filename} line {i}: {exc}") from exc
    return out


def write_table(data_dir: Path, name: str, records: Iterable) -> None:
    filename, record_type = TABLES[name]
    write_records(Path(data_dir) / filename, records, record_type)


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------


@dataclass
class Dataset:
    """Everything in one data directory, with person merges applied."""

    path: Path
    people: dict[str, Person] = field(default_factory=dict)
    orgs: dict[str, Org] = field(default_factory=dict)
    affiliations: list[Affiliation] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    ratings: list[Rating] = field(default_factory=list)
    offers: list[Offer] = field(default_factory=list)
    asks: dict[str, Ask] = field(default_factory=dict)
    fit: list[FitRow] = field(default_factory=list)
    requests: list[Request] = field(default_factory=list)
    decisions: list[Decision] = field(default_factory=list)
    mentions: dict[str, Mention] = field(default_factory=dict)
    items: list[Item] = field(default_factory=list)
    forgotten: list[Tombstone] = field(default_factory=list)
    merged_into: dict[str, str] = field(default_factory=dict)  # merged person -> canonical

    # -- lookups -------------------------------------------------------------

    def name(self, pid: str) -> str:
        p = self.people.get(pid)
        if p:
            return p.full_name
        o = self.orgs.get(pid)
        return o.name if o else pid

    def role(self, pid: str) -> str:
        p = self.people.get(pid)
        return p.role if p else "other"

    def current_members(self, org_id: str) -> list[Affiliation]:
        return [a for a in self.affiliations if a.org_id == org_id and a.current and a.person_id in self.people]

    def founders(self, startup_id: str) -> set[str]:
        """People who can start a route for a startup: its current founders and team."""
        team = {
            a.person_id
            for a in self.current_members(startup_id)
            if a.relation in {"founder", "employee", "executive"}
        }
        return team or {a.person_id for a in self.current_members(startup_id)}

    def orgs_of(self, pid: str, current_only: bool = False) -> list[Org]:
        return [
            self.orgs[a.org_id]
            for a in self.affiliations
            if a.person_id == pid and a.org_id in self.orgs and (a.current or not current_only)
        ]

    def resolve_id(self, pid: str) -> str:
        return self.merged_into.get(pid, pid)


def _merge_map(people_ids: set[str], decisions: list[Decision]) -> tuple[dict[str, str], list[str]]:
    """Person-to-person merges from review decisions, honoring cannot-link answers.

    The canonical ID of a merged group is its smallest ID, so IDs stay stable and are never
    reused. Removing a decision row undoes the merge on the next load.
    """
    uf = UnionFind()
    person_pairs = [d for d in decisions if d.left in people_ids and d.right in people_ids]
    cannot = [(d.left, d.right) for d in person_pairs if not d.yes]
    conflicts = []
    for d in sorted((d for d in person_pairs if d.yes), key=lambda d: d.date):
        if not uf.union_if_allowed(d.left, d.right, cannot):
            conflicts.append(f"merge {d.left}+{d.right} refused: a 'no' answer separates them")
    groups: dict[str, list[str]] = {}
    for pid in people_ids:
        groups.setdefault(uf.find(pid), []).append(pid)
    mapping = {}
    for members in groups.values():
        root = min(members)
        mapping.update({m: root for m in members if m != root})
    return mapping, conflicts


def load_dataset(data_dir: str | Path) -> Dataset:
    data_dir = Path(data_dir)
    if not data_dir.exists():
        raise FileNotFoundError(f"data directory not found: {data_dir}")
    ds = Dataset(path=data_dir)
    people = read_table(data_dir, "people")
    ds.decisions = read_table(data_dir, "decisions")
    merged, _ = _merge_map({p.person_id for p in people}, ds.decisions)
    ds.merged_into = merged
    r = ds.resolve_id

    for p in people:
        if p.person_id in merged:
            continue
        ds.people[p.person_id] = p
    # fold merged people's names and source IDs into the canonical record
    for old, new in merged.items():
        src = next(p for p in people if p.person_id == old)
        tgt = ds.people[new]
        ds.people[new] = Person(
            person_id=tgt.person_id,
            full_name=tgt.full_name,
            aliases=tuple(dict.fromkeys(tgt.aliases + (src.full_name,) + src.aliases)),
            role=tgt.role,
            openalex_ids=tuple(dict.fromkeys(tgt.openalex_ids + src.openalex_ids)),
            patentsview_ids=tuple(dict.fromkeys(tgt.patentsview_ids + src.patentsview_ids)),
            is_seed=tgt.is_seed or src.is_seed,
            monthly_capacity=tgt.monthly_capacity,
        )

    ds.orgs = {o.org_id: o for o in read_table(data_dir, "orgs")}
    ds.affiliations = [
        Affiliation(r(a.person_id), a.org_id, a.relation, a.title, a.start_year, a.end_year)
        for a in read_table(data_dir, "affiliations")
    ]
    links = []
    for l in read_table(data_dir, "links"):
        a, b = r(l.person_a), r(l.person_b)
        if a != b:  # a merge can turn a link into a self-link; drop it
            links.append(Link(a, b, l.source, l.link_type, l.last_year, l.n_people, l.proof))
    ds.links = list({l.key: l for l in links}.values())
    ds.ratings = [
        Rating(r(x.rater), r(x.contact), x.rating, x.date, x.kind) for x in read_table(data_dir, "ratings")
    ]
    ds.offers = [
        Offer(o.offer_id, r(o.provider_id), o.category, o.sectors, o.stages, o.description)
        for o in read_table(data_dir, "offers")
    ]
    ds.asks = {a.ask_id: a for a in read_table(data_dir, "asks")}
    ds.fit = read_table(data_dir, "fit")
    ds.requests = [
        Request(q.request_id, q.date, q.ask_id, r(q.connector_id), r(q.target_id), q.status, q.note)
        for q in read_table(data_dir, "requests")
    ]
    ds.mentions = {m.mention_key: m for m in read_table(data_dir, "mentions")}
    ds.items = read_table(data_dir, "items")
    ds.forgotten = read_table(data_dir, "forgotten")
    return ds


def today() -> str:
    return dt.date.today().isoformat()
