"""SEC Form D: people named on the same filing.

Input: the quarterly ZIPs from https://www.sec.gov/dera/data/form-d, downloaded by hand.
(SEC asks automated clients for a descriptive User-Agent with contact details; downloading
by hand avoids putting anyone's contact details in code.)

Inside each ZIP, three tables are joined on the accession number. Column names below follow
the SEC's data-set guide; confirm them against the PDF on that page. If a name differs,
loading stops and lists the columns it found. Address columns are never read.

Flow:
  1. `formd load Q1.zip Q2.zip ...` finds filings whose issuer name matches a startup in
     orgs.csv and writes candidates to formd_matches.csv (name, state, year, reason);
  2. the user marks each candidate yes/no (matching on name and state is not proof);
  3. `formd load ...` again records confirmed filings as items, with each related person as
     a mention; match.py decides who they are. Being on a filing does not make someone a
     founder; the link type is `same_filing`.
  4. `formd status` reports, for each active startup, a confirmed filing or "none found".
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ..names import org_key
from ..store import Dataset, Item, Mention, read_rows

TABLES = {
    "submission": ("FORMDSUBMISSION.tsv", ["ACCESSIONNUMBER", "FILING_DATE"]),
    "issuers": ("ISSUERS.tsv", ["ACCESSIONNUMBER", "IS_PRIMARYISSUER_FLAG", "ENTITYNAME", "STATEORCOUNTRY"]),
    "persons": (
        "RELATEDPERSONS.tsv",
        ["ACCESSIONNUMBER", "RELATEDPERSON_SEQ_KEY", "FIRSTNAME", "MIDDLENAME", "LASTNAME", "RELATIONSHIP_1", "RELATIONSHIP_2", "RELATIONSHIP_3"],
    ),
}
MATCHES_FILE = "formd_matches.csv"
MATCH_COLUMNS = ["org_id", "accession", "issuer", "state", "year", "reason", "decision"]


@dataclass
class Filing:
    accession: str
    year: int | None
    issuer: str
    state: str
    persons: list[dict]


def _find(zf: zipfile.ZipFile, name: str) -> str:
    for n in zf.namelist():
        if n.rsplit("/", 1)[-1].lower() == name.lower():
            return n
    raise FileNotFoundError(f"{name} not found in ZIP (found: {', '.join(zf.namelist())})")


def _read(zf: zipfile.ZipFile, table: str) -> list[dict]:
    fname, needed = TABLES[table]
    with zf.open(_find(zf, fname)) as fh:
        reader = csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8", errors="replace"), delimiter="\t")
        missing = [c for c in needed if c not in (reader.fieldnames or [])]
        if missing:
            raise KeyError(
                f"{fname}: columns {missing} not found. Found: {reader.fieldnames}. "
                "Check the SEC data-set guide and update TABLES in sources/formd.py."
            )
        return [{c: (row.get(c) or "").strip() for c in needed} for row in reader]  # addresses never kept


def _year(date: str) -> int | None:
    m = re.search(r"(19|20)\d{2}", date or "")
    return int(m.group(0)) if m else None


def read_quarter(path: str | Path, issuer_keys: set[str] | None = None) -> list[Filing]:
    """Filings in one quarterly ZIP. With issuer_keys, only filings whose issuer matches."""
    with zipfile.ZipFile(path) as zf:
        issuers = [r for r in _read(zf, "issuers") if r["IS_PRIMARYISSUER_FLAG"].upper() in ("YES", "Y", "TRUE", "1", "")]
        if issuer_keys is not None:
            issuers = [r for r in issuers if org_key(r["ENTITYNAME"]) in issuer_keys]
        wanted = {r["ACCESSIONNUMBER"] for r in issuers}
        dates = {r["ACCESSIONNUMBER"]: r["FILING_DATE"] for r in _read(zf, "submission") if r["ACCESSIONNUMBER"] in wanted}
        persons: dict[str, list[dict]] = {}
        for r in _read(zf, "persons"):
            if r["ACCESSIONNUMBER"] in wanted:
                persons.setdefault(r["ACCESSIONNUMBER"], []).append(r)
    return [
        Filing(r["ACCESSIONNUMBER"], _year(dates.get(r["ACCESSIONNUMBER"], "")), r["ENTITYNAME"], r["STATEORCOUNTRY"], persons.get(r["ACCESSIONNUMBER"], []))
        for r in issuers
    ]


def startup_keys(ds: Dataset) -> dict[str, str]:
    out = {}
    for oid, o in ds.orgs.items():
        if o.kind == "startup":
            for n in (o.name, *o.aliases):
                out[org_key(n)] = oid
    return out


def candidates(ds: Dataset, filings: list[Filing]) -> list[dict]:
    keys = startup_keys(ds)
    out = []
    for f in filings:
        oid = keys.get(org_key(f.issuer))
        if not oid:
            continue
        org = ds.orgs[oid]
        if org.state and f.state:
            reason = "name and state match" if org.state.upper() == f.state.upper() else f"name matches, state differs ({f.state} vs {org.state})"
        else:
            reason = "name matches; state unknown"
        out.append({"org_id": oid, "accession": f.accession, "issuer": f.issuer, "state": f.state, "year": f.year or "", "reason": reason, "decision": ""})
    return out


def merge_candidates(data_dir: Path, new: list[dict]) -> list[dict]:
    """Add new candidates to formd_matches.csv, keeping every answer already given."""
    path = Path(data_dir) / MATCHES_FILE
    rows = {(r["org_id"], r["accession"]): r for r in read_rows(path)}
    for r in new:
        rows.setdefault((r["org_id"], r["accession"]), r)
    out = sorted(rows.values(), key=lambda r: (r["org_id"], str(r["year"]), r["accession"]))
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MATCH_COLUMNS)
        w.writeheader()
        w.writerows({c: r.get(c, "") for c in MATCH_COLUMNS} for r in out)
    return out


def confirmed(data_dir: Path) -> set[tuple[str, str]]:
    return {(r["org_id"], r["accession"]) for r in read_rows(Path(data_dir) / MATCHES_FILE) if r.get("decision", "").strip().lower() in ("yes", "y")}


def filings_to_records(ds: Dataset, filings: list[Filing], ok: set[tuple[str, str]]) -> tuple[list[Mention], list[Item]]:
    keys = startup_keys(ds)
    mentions, items = [], []
    for f in filings:
        oid = keys.get(org_key(f.issuer))
        if not oid or (oid, f.accession) not in ok:
            continue
        mkeys = []
        for p in f.persons:
            name = " ".join(x for x in (p["FIRSTNAME"], p["MIDDLENAME"], p["LASTNAME"]) if x)
            if not name:
                continue
            key = f"formd:{f.accession}:{p['RELATEDPERSON_SEQ_KEY'] or len(mkeys)}"
            # the issuer is the context fact: it lets match.py connect a name to that startup's founders
            mentions.append(Mention(key, "formd", name, "", (ds.orgs[oid].name,), f.year))
            mkeys.append(key)
        items.append(Item("formd", f.accession, "same_filing", f.year, len(mkeys), tuple(mkeys)))
    return mentions, items


def status(ds: Dataset, data_dir: Path) -> dict[str, str]:
    rows = read_rows(Path(data_dir) / MATCHES_FILE)
    out = {}
    for oid, o in sorted(ds.orgs.items()):
        if o.kind != "startup" or o.status != "active":
            continue
        mine = [r for r in rows if r["org_id"] == oid]
        yes = [r["accession"] for r in mine if r.get("decision", "").strip().lower() in ("yes", "y")]
        open_ = [r for r in mine if not r.get("decision", "").strip()]
        if yes:
            out[oid] = "confirmed: " + ", ".join(yes)
        elif open_:
            out[oid] = f"{len(open_)} candidate(s) to review"
        else:
            out[oid] = "none found"
    return out
