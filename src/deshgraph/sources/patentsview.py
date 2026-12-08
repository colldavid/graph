"""PatentsView bulk files (USPTO Open Data Portal): co-inventors.

Since March 2026 PatentsView lives on the USPTO Open Data Portal, which needs a registered
USPTO.gov account; use the bulk downloads at https://data.uspto.gov/bulkdata/datasets.
Three disambiguated tables are needed. Column names below follow the PatentsView data
dictionary; confirm them for the release you download. If one differs, loading stops and
lists what it found.

Files are streamed in chunks (pandas, `chunksize`), so a multi-gigabyte table is never loaded
whole; .tsv or a single-file .zip both work. Passes:
  1. inventors: patents with a saved inventor ID, or an inventor whose name is compatible
     with someone in people.csv (match.py decides later; this only narrows the search);
  2. assignees: patents owned by an organisation in orgs.csv, plus owner names for context;
  3. inventors again: everyone on the candidate patents;
  4. patents: grant year.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import pandas as pd

from ..names import compatible, org_key, parse_name
from ..store import Dataset, Item, Mention

COLUMNS = {
    "inventor": ["patent_id", "inventor_id", "disambig_inventor_name_first", "disambig_inventor_name_last"],
    "assignee": ["patent_id", "disambig_assignee_organization"],
    "patent": ["patent_id", "patent_date"],
}
CHUNK = 200_000


def _chunks(path: Path, table: str, chunksize: int):
    cols = COLUMNS[table]
    header = pd.read_csv(path, sep="\t", nrows=0)
    missing = [c for c in cols if c not in header.columns]
    if missing:
        raise KeyError(f"{path.name}: columns {missing} not found. Found: {list(header.columns)}. Update COLUMNS in sources/patentsview.py.")
    yield from pd.read_csv(path, sep="\t", usecols=cols, dtype=str, chunksize=chunksize, keep_default_na=False)


def load(ds: Dataset, inventor_file: Path, assignee_file: Path, patent_file: Path, chunksize: int = CHUNK) -> tuple[list[Mention], list[Item], dict[str, int]]:
    known_ids = {sid for p in ds.people.values() for sid in p.patentsview_ids}
    names = [parse_name(n) for p in ds.people.values() for n in (p.full_name, *p.aliases)]
    lasts = {n.last_key for n in names if n.last}
    org_keys = {org_key(n) for o in ds.orgs.values() for n in (o.name, *o.aliases)}

    candidates: set[str] = set()
    for chunk in _chunks(Path(inventor_file), "inventor", chunksize):
        hit = chunk["inventor_id"].isin(known_ids)
        last_key = chunk["disambig_inventor_name_last"].str.lower().str.replace(r"[\s\-]", "", regex=True)
        maybe = chunk[~hit & last_key.isin(lasts)]
        for _, r in maybe.iterrows():
            full = f"{r['disambig_inventor_name_first']} {r['disambig_inventor_name_last']}"
            if any(compatible(full, n)[0] for n in names if n.last_key == parse_name(full).last_key):
                candidates.add(r["patent_id"])
        candidates.update(chunk.loc[hit, "patent_id"])

    owners: dict[str, list[str]] = defaultdict(list)
    for chunk in _chunks(Path(assignee_file), "assignee", chunksize):
        keys = chunk["disambig_assignee_organization"].map(org_key)
        candidates.update(chunk.loc[keys.isin(org_keys), "patent_id"])
        for _, r in chunk[chunk["patent_id"].isin(candidates)].iterrows():
            if r["disambig_assignee_organization"]:
                owners[r["patent_id"]].append(r["disambig_assignee_organization"])

    inventors: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for chunk in _chunks(Path(inventor_file), "inventor", chunksize):
        for _, r in chunk[chunk["patent_id"].isin(candidates)].iterrows():
            inventors[r["patent_id"]].append((r["inventor_id"], f"{r['disambig_inventor_name_first']} {r['disambig_inventor_name_last']}".strip()))

    years: dict[str, int] = {}
    for chunk in _chunks(Path(patent_file), "patent", chunksize):
        for _, r in chunk[chunk["patent_id"].isin(candidates)].iterrows():
            if r["patent_date"][:4].isdigit():
                years[r["patent_id"]] = int(r["patent_date"][:4])

    mentions: dict[str, Mention] = {}
    items = []
    for pid in sorted(candidates):
        keys = []
        for inv_id, name in inventors.get(pid, []):
            key = f"patentsview:{inv_id}"
            prev = mentions.get(key)
            orgs = tuple(dict.fromkeys((prev.orgs if prev else ()) + tuple(owners.get(pid, []))))
            mentions[key] = Mention(key, "patentsview", name, inv_id, orgs, max([y for y in (years.get(pid), prev.year if prev else None) if y], default=None))
            keys.append(key)
        if len(keys) >= 2:
            items.append(Item("patentsview", pid, "coinventor", years.get(pid), len(keys), tuple(keys)))
    return list(mentions.values()), items, {"candidate patents": len(candidates), "patents with 2+ inventors": len(items)}
