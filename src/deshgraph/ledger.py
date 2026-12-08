"""Writing to a data directory: imports, resolution results, review answers, deletion.

Rules enforced here:
  * One row per paper, patent or filing per pair. Reloading the same item changes nothing.
  * Evidence derived from source items is regenerated from scratch on each resolution, so a
    reversed review decision removes the links it created.
  * forget() removes a person and everything about them, and leaves only hashes behind so a
    later import of public data does not quietly add them back.
"""

from __future__ import annotations

import csv
from dataclasses import replace
from pathlib import Path
from typing import Iterable

from .match import Resolution, tombstone_keys
from .names import org_key
from .store import (
    Affiliation,
    Decision,
    Item,
    Link,
    Mention,
    Person,
    Tombstone,
    read_rows,
    read_table,
    today,
    write_table,
)

DERIVED_SOURCES = {"openalex", "patentsview", "formd", "linkedin"}
QUEUE_FILE = "review_queue.csv"
QUEUE_COLUMNS = ["left", "right", "left_name", "right_name", "reason", "decision"]


def upsert(existing: Iterable, new: Iterable, key) -> tuple[list, int]:
    """Merge records by key, new values winning. Returns (records, number added)."""
    merged = {key(r): r for r in existing}
    added = 0
    for r in new:
        k = key(r)
        if k not in merged:
            added += 1
        merged[k] = r
    return list(merged.values()), added


def add_source_records(data_dir: Path, mentions: Iterable[Mention], items: Iterable[Item]) -> dict[str, int]:
    """Store what an importer found. Idempotent: same input twice = same files."""
    data_dir = Path(data_dir)
    old_m = read_table(data_dir, "mentions")
    new_m = []
    by_key = {m.mention_key: m for m in old_m}
    for m in mentions:
        prev = by_key.get(m.mention_key)
        if prev:  # merge context instead of overwriting it
            m = replace(
                m,
                orgs=tuple(dict.fromkeys(prev.orgs + m.orgs)),
                year=max([y for y in (prev.year, m.year) if y is not None], default=None),
            )
        new_m.append(m)
    all_m, added_m = upsert(old_m, new_m, lambda m: m.mention_key)
    all_i, added_i = upsert(read_table(data_dir, "items"), items, lambda i: i.key)
    write_table(data_dir, "mentions", sorted(all_m, key=lambda m: m.mention_key))
    write_table(data_dir, "items", sorted(all_i, key=lambda i: i.key))
    return {"mentions added": added_m, "items added": added_i}


def apply_resolution(data_dir: Path, res: Resolution, items: list[Item]) -> dict[str, int]:
    """Write new people, saved source IDs, regenerated evidence and the review queue."""
    data_dir = Path(data_dir)
    people = read_table(data_dir, "people")
    known = {p.person_id for p in people}
    mentions = {m.mention_key: m for m in read_table(data_dir, "mentions")}
    org_by_key = {}
    for o in read_table(data_dir, "orgs"):
        for n in (o.name, *o.aliases):
            org_by_key[org_key(n)] = o
    affiliations = read_table(data_dir, "affiliations")
    have_aff = {(a.person_id, a.org_id) for a in affiliations}
    role_for_kind = {"investor": "investor", "corporate": "corporate", "provider": "provider"}
    for np in res.new_people:
        if np.person_id in known:
            continue
        # A new person whose record names a known organisation is recorded as a current member,
        # so routes into that organisation can end at them.
        orgs = [org_by_key[org_key(n)] for k in np.mention_keys if k in mentions for n in mentions[k].orgs if org_key(n) in org_by_key]
        role = next((role_for_kind[o.kind] for o in orgs if o.kind in role_for_kind), "other")
        people.append(
            Person(
                person_id=np.person_id,
                full_name=np.full_name,
                role=role,
                openalex_ids=tuple(s for src, s in np.source_ids if src == "openalex"),
                patentsview_ids=tuple(s for src, s in np.source_ids if src == "patentsview"),
                is_seed=False,
            )
        )
        for o in orgs:
            if (np.person_id, o.org_id) not in have_aff:
                affiliations.append(Affiliation(np.person_id, o.org_id, "member", "from " + np.mention_keys[0].split(":")[0]))
                have_aff.add((np.person_id, o.org_id))
    write_table(data_dir, "affiliations", affiliations)
    # A reviewed "yes" saves the source ID, so the next run matches automatically.
    by_id = {p.person_id: p for p in people}
    for key, how in res.how.items():
        m = mentions.get(key)
        if how != "reviewed" or not m or not m.source_person_id:
            continue
        p = by_id.get(res.assigned[key])
        if p is None:
            continue
        if m.source == "openalex" and m.source_person_id not in p.openalex_ids:
            by_id[p.person_id] = replace(p, openalex_ids=p.openalex_ids + (m.source_person_id,))
        elif m.source == "patentsview" and m.source_person_id not in p.patentsview_ids:
            by_id[p.person_id] = replace(p, patentsview_ids=p.patentsview_ids + (m.source_person_id,))
    write_table(data_dir, "people", sorted(by_id.values(), key=lambda p: p.person_id))

    # Regenerate evidence derived from items; keep hand-entered evidence untouched.
    item_keys = {(i.source, i.proof) for i in items}
    links = read_table(data_dir, "links")
    kept = [l for l in links if (l.source, l.proof) not in item_keys]
    derived = res.derived_links(items)
    merged, _ = upsert(kept, derived, lambda l: l.key)
    write_table(data_dir, "links", sorted(merged, key=lambda l: (l.person_a, l.person_b, l.source, l.proof)))
    write_queue(data_dir, res)
    return {
        "new people": len(res.new_people),
        "derived links": len(derived),
        "links before": len(links),
        "links after": len(merged),
        "waiting for review": len(res.suggestions),
    }


def write_queue(data_dir: Path, res: Resolution) -> Path:
    path = Path(data_dir) / QUEUE_FILE
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(QUEUE_COLUMNS)
        for s in res.suggestions:
            w.writerow([s.left, s.right, s.left_name, s.right_name, s.reason, ""])
    return path


def apply_review(data_dir: Path) -> dict[str, int]:
    """Move answered rows from review_queue.csv into review_decisions.csv."""
    data_dir = Path(data_dir)
    rows = read_rows(data_dir / QUEUE_FILE)
    answered = [r for r in rows if (r.get("decision") or "").strip().lower() in {"yes", "no", "y", "n"}]
    if not answered:
        return {"answers saved": 0, "still waiting": len(rows)}
    decisions = read_table(data_dir, "decisions")
    new = [
        Decision(r["left"], r["right"], "yes" if r["decision"].strip().lower().startswith("y") else "no", r.get("reason", ""), today())
        for r in answered
    ]
    merged, added = upsert(decisions, new, lambda d: (d.left, d.right))
    write_table(data_dir, "decisions", merged)
    remaining = [r for r in rows if r not in answered]
    with open(data_dir / QUEUE_FILE, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=QUEUE_COLUMNS)
        w.writeheader()
        w.writerows({c: r.get(c, "") for c in QUEUE_COLUMNS} for r in remaining)
    return {"answers saved": added, "still waiting": len(remaining)}


def forget(data_dir: Path, person_id: str) -> dict[str, int]:
    """Delete a person and every record about them, in one step."""
    data_dir = Path(data_dir)
    people = read_table(data_dir, "people")
    target = next((p for p in people if p.person_id == person_id), None)
    if target is None:
        raise KeyError(f"{person_id} is not in people.csv")
    # include anyone merged into this person
    decisions = read_table(data_dir, "decisions")
    group = {person_id} | {d.left for d in decisions if d.yes and d.right == person_id and d.left.startswith("P")}
    group |= {d.right for d in decisions if d.yes and d.left == person_id and d.right.startswith("P")}
    victims = [p for p in people if p.person_id in group]

    keys: set[str] = set()
    for p in victims:
        sids = [("openalex", s) for s in p.openalex_ids] + [("patentsview", s) for s in p.patentsview_ids]
        for n in (p.full_name, *p.aliases):
            keys |= tombstone_keys(n, sids)

    counts = {}

    def prune(name: str, keep) -> None:
        rows = read_table(data_dir, name)
        kept = [r for r in rows if keep(r)]
        counts[name] = len(rows) - len(kept)
        if counts[name]:
            write_table(data_dir, name, kept)

    prune("people", lambda p: p.person_id not in group)
    prune("affiliations", lambda a: a.person_id not in group)
    prune("links", lambda l: l.person_a not in group and l.person_b not in group)
    prune("ratings", lambda r: r.rater not in group and r.contact not in group)
    prune("offers", lambda o: o.provider_id not in group)
    prune("requests", lambda q: q.connector_id not in group and q.target_id not in group)
    prune("fit", lambda f: f.candidate_id not in group)
    prune("decisions", lambda d: d.left not in group and d.right not in group)

    # mentions that were (or would be) this person, and their place on items
    gone = {
        m.mention_key
        for m in read_table(data_dir, "mentions")
        if tombstone_keys(m.name, [(m.source, m.source_person_id)]) & keys
    } | {f"person:{pid}" for pid in group}
    prune("mentions", lambda m: m.mention_key not in gone)
    items = read_table(data_dir, "items")
    write_table(data_dir, "items", [replace(i, mention_keys=tuple(k for k in i.mention_keys if k not in gone)) for i in items])

    tomb = read_table(data_dir, "forgotten")
    tomb.append(Tombstone(person_id, today(), tuple(sorted(keys))))
    write_table(data_dir, "forgotten", tomb)
    counts["tombstone keys"] = len(keys)
    return counts
