"""LinkedIn: a volunteer's own Connections export (optional, last, and only with approval).

The volunteer downloads it from Settings > Data privacy > Get a copy of your data.
Expected columns: First Name, Last Name, URL, Email Address, Company, Position, Connected On.
Files may start with a few lines of notes, so the header row is detected.

Privacy rules applied on import (handoff section 11):
  * emails and profile URLs are dropped as each row is read and never stored;
  * a contact is kept only if they could be someone in people.csv (compatible name) or work
    at a target organisation; everyone else is discarded immediately;
  * the raw file can be deleted after import (--delete-raw).

Kept contacts become mentions (with their company as context) on items linking them to the
volunteer; match.py decides who they are. The importer also writes a rating sheet for the
volunteer, asking about contacts at target organisations ("would they take your request?"),
because one LinkedIn connection is weak evidence and their answer is strong.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import re
from dataclasses import dataclass
from pathlib import Path

from ..match import default_target_keys
from ..names import compatible, org_key, parse_name
from ..store import Dataset, Item, Mention

DROP = {"Email Address", "URL", "Profile URL"}


@dataclass(frozen=True)
class Contact:
    name: str
    company: str
    position: str
    year: int | None


def _year(text: str) -> int | None:
    text = (text or "").strip()
    for fmt in ("%d %b %Y", "%d %B %Y", "%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt).year
        except ValueError:
            pass
    m = re.search(r"(19|20)\d{2}", text)
    return int(m.group(0)) if m else None


def parse_connections(text: str) -> list[Contact]:
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if "First Name" in l and "Last Name" in l), None)
    if start is None:
        raise ValueError("no header row with 'First Name' and 'Last Name' found; is this a LinkedIn Connections export?")
    out = []
    for row in csv.DictReader(io.StringIO("\n".join(lines[start:]))):
        for col in DROP:
            row.pop(col, None)
        name = f"{(row.get('First Name') or '').strip()} {(row.get('Last Name') or '').strip()}".strip()
        if name:
            out.append(Contact(name, (row.get("Company") or "").strip(), (row.get("Position") or "").strip(), _year(row.get("Connected On", ""))))
    return out


def import_contacts(ds: Dataset, owner: str, contacts: list[Contact], target_keys: set[str] | None = None) -> tuple[list[Mention], list[Item], list[dict], dict[str, int]]:
    if owner not in ds.people:
        raise KeyError(f"{owner} is not in people.csv")
    targets = target_keys if target_keys is not None else default_target_keys(ds)
    names = [(pid, parse_name(n)) for pid, p in ds.people.items() if pid != owner for n in (p.full_name, *p.aliases)]
    org_names = {org_key(n): o for o in ds.orgs.values() for n in (o.name, *o.aliases)}
    mentions, items, sheet = [], [], []
    stats = {"rows": len(contacts), "kept (could be a known person)": 0, "kept (target organisation)": 0, "discarded": 0}
    for c in contacts:
        maybe_known = any(compatible(c.name, n)[0] for _, n in names)
        at_target = org_key(c.company) in targets
        if not (maybe_known or at_target):
            stats["discarded"] += 1
            continue
        stats["kept (could be a known person)" if maybe_known else "kept (target organisation)"] += 1
        digest = hashlib.sha256(f"{parse_name(c.name).key}|{org_key(c.company)}".encode()).hexdigest()[:12]
        key = f"linkedin:{owner}:{digest}"
        mentions.append(Mention(key, "linkedin", c.name, "", (c.company,) if c.company else (), c.year))
        items.append(Item("linkedin", f"LI-{owner}-{digest}", "linkedin", c.year, 2, (f"person:{owner}", key)))
        if at_target:
            org = org_names.get(org_key(c.company))
            sheet.append({"rater": owner, "mention_key": key, "contact_name": c.name, "company": org.name if org else c.company, "position": c.position, "kind": "would_respond", "rating": ""})
    return mentions, items, sheet, stats


SHEET_COLUMNS = ["rater", "mention_key", "contact_name", "company", "position", "kind", "rating"]


def write_sheet(path: Path, rows: list[dict]) -> Path:
    cols = SHEET_COLUMNS
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    return path


def sheet_to_ratings(rows: list[dict], assigned: dict[str, str], valid: set[str], date: str):
    """Filled rating sheet -> Rating records, once contacts are resolved to person IDs."""
    from ..store import Rating

    out, skipped = [], 0
    for r in rows:
        rating = (r.get("rating") or "").strip().lower().replace(" ", "_")
        pid = assigned.get(r.get("mention_key", ""))
        if not rating:
            continue
        if rating not in valid or not pid:
            skipped += 1
            continue
        out.append(Rating(r["rater"], pid, rating, date, r.get("kind") or "would_respond"))
    return out, skipped
