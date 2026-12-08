"""Source importers, each tested on invented files in the real format. Nothing is downloaded."""

import io
import json
import shutil
import zipfile

import pytest

from deshgraph.ledger import add_source_records, apply_resolution
from deshgraph.match import resolve
from deshgraph.sources import formd, linkedin, openalex, patentsview
from deshgraph.sources.http import CachedClient, OfflineCacheMiss
from deshgraph.store import load_dataset, read_table

from .conftest import DEMO


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(DEMO, d)
    return d


# --- OpenAlex ---------------------------------------------------------------

WORKS = [
    {
        "id": "https://openalex.org/W-SYN-1",
        "publication_year": 2026,
        "authorships": [
            {"author": {"id": "https://openalex.org/A-FIX-1003", "display_name": "Marcus A. Bell"}, "institutions": [{"display_name": "Separations Lab"}]},
            {"author": {"id": "https://openalex.org/A-SYN-77", "display_name": "D. Ortiz"}, "institutions": [{"display_name": "Halden Membranes"}]},
        ],
    },
    {"id": "https://openalex.org/W-SYN-2", "publication_year": 2020, "authorships": [{"author": {"id": f"https://openalex.org/A{i}", "display_name": f"Author {i}"}} for i in range(40)]},
]


def test_openalex_records_and_large_papers_skipped():
    mentions, items, stats = openalex.works_to_records(WORKS)
    assert stats["skipped (too many authors)"] == 1
    assert [i.proof for i in items] == ["W-SYN-1"]
    m = {x.mention_key: x for x in mentions}
    assert m["openalex:A-FIX-1003"].source_person_id == "A-FIX-1003"
    assert m["openalex:A-SYN-77"].orgs == ("Halden Membranes",)


def test_openalex_import_resolves_through_saved_id_and_review(data):
    mentions, items, _ = openalex.works_to_records(WORKS)
    add_source_records(data, mentions, items)
    res = resolve(load_dataset(data))
    assert res.assigned["openalex:A-FIX-1003"] == "P003"  # saved ID on Marcus Bell
    assert any(s.left == "openalex:A-SYN-77" and s.right == "P001" for s in res.suggestions)  # D. Ortiz: review


def test_cache_strips_keys_and_offline_mode(tmp_path, monkeypatch):
    calls = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        calls.append(req.full_url)
        return Resp(json.dumps({"results": [], "meta": {}}).encode())

    c = CachedClient(tmp_path / "cache", min_interval=0, opener=opener)
    c.get_json("https://api.openalex.org/works", {"filter": "x", "api_key": "SECRET"})
    c.get_json("https://api.openalex.org/works", {"filter": "x", "api_key": "OTHER"})
    assert len(calls) == 1 and c.hits == 1  # the key does not change the cache entry
    assert not any("SECRET" in p.read_text() for p in (tmp_path / "cache").iterdir())
    monkeypatch.setenv("DESHGRAPH_OFFLINE", "1")
    c.get_json("https://api.openalex.org/works", {"filter": "x"})  # cached: fine
    with pytest.raises(OfflineCacheMiss):
        c.get_json("https://api.openalex.org/works", {"filter": "y"})


# --- Form D -----------------------------------------------------------------


def _formd_zip(path):
    def tsv(cols, rows):
        return "\t".join(cols) + "\n" + "\n".join("\t".join(r) for r in rows) + "\n"

    with zipfile.ZipFile(path, "w") as z:
        z.writestr("2025Q2/FORMDSUBMISSION.tsv", tsv(["ACCESSIONNUMBER", "FILE_NUM", "FILING_DATE"], [["0001-25-000001", "021-1", "14-MAY-2025"], ["0001-25-000002", "021-2", "20-MAY-2025"]]))
        z.writestr(
            "2025Q2/ISSUERS.tsv",
            tsv(
                ["ACCESSIONNUMBER", "IS_PRIMARYISSUER_FLAG", "ENTITYNAME", "STREET1", "CITY", "STATEORCOUNTRY"],
                [["0001-25-000001", "YES", "Corvid Robotics, Inc.", "1 Secret St", "Somewhere", "MA"], ["0001-25-000002", "YES", "Unrelated LLC", "2 Road", "X", "DE"]],
            ),
        )
        z.writestr(
            "2025Q2/RELATEDPERSONS.tsv",
            tsv(
                ["ACCESSIONNUMBER", "RELATEDPERSON_SEQ_KEY", "FIRSTNAME", "MIDDLENAME", "LASTNAME", "STREET1", "RELATIONSHIP_1", "RELATIONSHIP_2", "RELATIONSHIP_3"],
                [
                    ["0001-25-000001", "1", "Lena", "", "Fischer", "9 Home Ave", "Executive Officer", "Director", ""],
                    ["0001-25-000001", "2", "Tomas", "", "Alvarez", "8 Home Ave", "Executive Officer", "", ""],
                    ["0001-25-000001", "3", "Quinn", "", "Ashdown", "7 Home Ave", "Director", "", ""],
                ],
            ),
        )


def test_formd_requires_confirmation_then_records_people(data, tmp_path):
    z = tmp_path / "q.zip"
    _formd_zip(z)
    ds = load_dataset(data)
    filings = formd.read_quarter(z, set(formd.startup_keys(ds)))
    assert [f.issuer for f in filings] == ["Corvid Robotics, Inc."]
    assert "STREET1" not in filings[0].persons[0]  # addresses never read
    cands = formd.candidates(ds, filings)
    assert cands[0]["reason"] == "name and state match"
    formd.merge_candidates(data, cands)
    assert formd.filings_to_records(ds, filings, formd.confirmed(data)) == ([], [])  # nothing until confirmed
    assert formd.status(ds, data)["O002"] == "1 candidate(s) to review"
    assert formd.status(ds, data)["O001"] == "none found"
    text = (data / formd.MATCHES_FILE).read_text().replace("name and state match,", "name and state match,yes")
    (data / formd.MATCHES_FILE).write_text(text)
    mentions, items = formd.filings_to_records(ds, filings, formd.confirmed(data))
    assert items[0].link_type == "same_filing" and len(items[0].mention_keys) == 3
    add_source_records(data, mentions, items)
    res = resolve(load_dataset(data))
    # founders are suggested (name + the issuer organisation agree), never auto-merged
    assert {s.right for s in res.suggestions if s.left.startswith("formd:")} >= {"P005", "P006"}
    assert formd.status(load_dataset(data), data)["O002"].startswith("confirmed")


def test_formd_wrong_columns_fail_loudly(tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("ISSUERS.tsv", "ACCESSION\tNAME\n1\tX\n")
        zf.writestr("FORMDSUBMISSION.tsv", "ACCESSIONNUMBER\tFILING_DATE\n")
        zf.writestr("RELATEDPERSONS.tsv", "ACCESSIONNUMBER\n")
    with pytest.raises(KeyError, match="Check the SEC data-set guide"):
        formd.read_quarter(z)


# --- PatentsView ------------------------------------------------------------


def test_patentsview_streams_in_chunks(data, tmp_path):
    inv = tmp_path / "g_inventor_disambiguated.tsv"
    rows = ["patent_id\tinventor_sequence\tinventor_id\tdisambig_inventor_name_first\tdisambig_inventor_name_last"]
    rows += ["P-1\t0\tI-FIX-2004\tSamuel\tReyes", "P-1\t1\tI-NEW-9\tLee\tNovak", "P-2\t0\tI-X\tNobody\tKnown", "P-2\t1\tI-Y\tAlso\tUnknown"]
    rows += [f"P-{i}\t0\tI-{i}\tFiller\tPerson{i}" for i in range(3, 60)]
    inv.write_text("\n".join(rows) + "\n")
    asg = tmp_path / "g_assignee_disambiguated.tsv"
    asg.write_text("patent_id\tassignee_sequence\tdisambig_assignee_organization\nP-1\t0\tArvelle Industrial Inc.\nP-2\t0\tSomeone Else\n")
    pat = tmp_path / "g_patent.tsv"
    pat.write_text("patent_id\tpatent_date\n" + "\n".join(f"P-{i}\t2026-03-0{1 + i % 9}" for i in range(1, 60)) + "\n")
    mentions, items, stats = patentsview.load(load_dataset(data), inv, asg, pat, chunksize=7)
    assert [i.proof for i in items] == ["P-1"]
    assert items[0].year == 2026
    m = {x.mention_key: x for x in mentions}
    assert m["patentsview:I-NEW-9"].orgs == ("Arvelle Industrial Inc.",)
    add_source_records(data, mentions, items)
    res = resolve(load_dataset(data))
    assert res.assigned["patentsview:I-FIX-2004"] == "P004"  # saved inventor ID


# --- LinkedIn ---------------------------------------------------------------

EXPORT = """Notes:
"When exporting your connection data, you may notice that some of the email addresses are missing."

First Name,Last Name,URL,Email Address,Company,Position,Connected On
Ben,Carter,https://www.linkedin.com/in/fake-ben,ben@example.invalid,Quillbrook Ventures,Partner,12 Mar 2019
Wren,Adler,https://www.linkedin.com/in/fake-wren,,Fernhollow Capital,Associate,03 Jan 2024
Random,Stranger,https://www.linkedin.com/in/fake-x,x@example.invalid,Some Company,Engineer,01 Feb 2020
"""


def test_linkedin_header_detection_and_privacy():
    contacts = linkedin.parse_connections(EXPORT)
    assert len(contacts) == 3 and contacts[0].year == 2019
    assert not any("example.invalid" in repr(c) or "linkedin.com" in repr(c) for c in contacts)


def test_linkedin_keeps_only_relevant_contacts_and_adds_target_members(data, tmp_path):
    ds = load_dataset(data)
    mentions, items, sheet, stats = linkedin.import_contacts(ds, "P020", linkedin.parse_connections(EXPORT))
    assert stats["discarded"] == 1 and len(mentions) == 2
    assert not any("Stranger" in m.name for m in mentions)
    assert {r["contact_name"] for r in sheet} == {"Ben Carter", "Wren Adler"}
    add_source_records(data, mentions, items)
    res = resolve(load_dataset(data))
    apply_resolution(data, res, load_dataset(data).items)
    ds = load_dataset(data)
    wren = next(p for p in ds.people.values() if p.full_name == "Wren Adler")
    # a new contact at a target organisation becomes a member, so routes into Fernhollow can reach them
    assert wren.person_id in {a.person_id for a in ds.current_members("O021")}
    assert wren.role == "investor"
    # the filled sheet becomes ratings once contacts are resolved
    for r in sheet:
        r["rating"] = "gladly"
    ratings, skipped = linkedin.sheet_to_ratings(sheet, res.assigned, {"gladly", "could_ask", "barely_know", "no"}, "2026-12-08")
    assert any(r.contact == wren.person_id and r.kind == "would_respond" for r in ratings)
