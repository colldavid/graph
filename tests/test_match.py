"""Identity resolution and deletion, on a temporary copy of the demo data."""

import shutil

import pytest

from deshgraph.ledger import add_source_records, apply_resolution, apply_review, forget
from deshgraph.match import resolve
from deshgraph.store import Item, Mention, load_dataset, read_table

from .conftest import DEMO


@pytest.fixture
def data(tmp_path):
    d = tmp_path / "data"
    shutil.copytree(DEMO, d)
    for f in ["mentions.csv", "items.csv", "review_decisions.csv", "review_queue.csv", "forgotten.csv"]:
        (d / f).unlink(missing_ok=True)
    return d


def _import(d):
    """An invented OpenAlex-style import with every hard case in it."""
    mentions = [
        Mention("openalex:A-FIX-1001", "openalex", "Dana Ortiz", "A-FIX-1001", ("Halden Membranes",), 2026),  # saved ID
        Mention("openalex:A-NEW-01", "openalex", "D. Ortiz", "A-NEW-01", ("Halden Membranes",), 2026),  # same person, new ID
        Mention("openalex:A-NEW-02", "openalex", "Lee Novak", "A-NEW-02", ("Unrelated University",), 2026),  # homonym
        Mention("openalex:A-NEW-03", "openalex", "Iris Vance", "A-NEW-03", ("Separations Lab",), 2026),  # links 2 seeds
        Mention("openalex:A-NEW-04", "openalex", "Tom Hale", "A-NEW-04", (), 2026),  # links 1 seed
        Mention("openalex:A-NEW-05", "openalex", "Wren Adler", "A-NEW-05", ("Quillbrook Ventures",), 2026),  # target org
        Mention("openalex:A-FIX-1003", "openalex", "Marcus Bell", "A-FIX-1003", (), 2026),
    ]
    items = [
        Item("openalex", "W-IMP-1", "coauthor", 2026, 3, ("openalex:A-FIX-1001", "openalex:A-FIX-1003", "openalex:A-NEW-03")),
        Item("openalex", "W-IMP-2", "coauthor", 2026, 3, ("openalex:A-NEW-01", "openalex:A-FIX-1003", "openalex:A-NEW-02")),
        Item("openalex", "W-IMP-3", "coauthor", 2026, 2, ("openalex:A-NEW-05", "openalex:A-NEW-04")),
        Item("openalex", "W-IMP-4", "coauthor", 2026, 2, ("openalex:A-FIX-1003", "openalex:A-NEW-04")),
    ]
    return add_source_records(d, mentions, items)


def test_resolution_rules(data):
    _import(data)
    ds = load_dataset(data)
    res = resolve(ds)
    # 1. saved source IDs match automatically
    assert res.assigned["openalex:A-FIX-1001"] == "P001"
    assert res.how["openalex:A-FIX-1001"] == "source id"
    # 2. compatible name + shared organisation -> suggestion, NOT a merge
    assert "openalex:A-NEW-01" not in res.assigned
    sugg = [s for s in res.suggestions if s.left == "openalex:A-NEW-01"]
    assert sugg and sugg[0].right == "P001" and "same organisation" in sugg[0].reason
    # 3. same name, no other fact agrees -> kept separate, never merged into P014
    assert res.assigned.get("openalex:A-NEW-02") != "P014"
    assert not any(s.left == "openalex:A-NEW-02" for s in res.suggestions)
    # 4. growth limit: two seed links -> new person; one seed link -> dropped; target org -> new person
    new = {n.full_name: n for n in res.new_people}
    assert "Iris Vance" in new and "links to 2 seed people" in new["Iris Vance"].reason
    assert "Tom Hale" not in new and "growth limit" in res.dropped["openalex:A-NEW-04"]
    assert "Wren Adler" in new and new["Wren Adler"].reason == "works at a target organisation"
    # new IDs continue the sequence and are never reused
    assert sorted(n.person_id for n in res.new_people) == ["P021", "P022"]


def test_rerun_creates_no_duplicates(data):
    _import(data)
    res = resolve(load_dataset(data))
    apply_resolution(data, res, load_dataset(data).items)
    people1, links1 = read_table(data, "people"), read_table(data, "links")
    _import(data)  # the same records again
    res2 = resolve(load_dataset(data))
    apply_resolution(data, res2, load_dataset(data).items)
    assert len(read_table(data, "people")) == len(people1)
    assert len(read_table(data, "links")) == len(links1)
    assert len(read_table(data, "mentions")) == 7


def test_review_yes_merges_saves_id_and_is_reversible(data):
    _import(data)
    apply_resolution(data, resolve(load_dataset(data)), load_dataset(data).items)
    queue = (data / "review_queue.csv").read_text(encoding="utf-8")
    assert "openalex:A-NEW-01" in queue
    # the user marks the suggestion "yes"
    lines = queue.splitlines()
    lines = [l + "yes" if l.startswith("openalex:A-NEW-01,P001") else l for l in lines]
    (data / "review_queue.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert apply_review(data)["answers saved"] == 1
    res = resolve(load_dataset(data))
    assert res.assigned["openalex:A-NEW-01"] == "P001" and res.how["openalex:A-NEW-01"] == "reviewed"
    apply_resolution(data, res, load_dataset(data).items)
    # the answer is saved: the new OpenAlex ID is now on P001, and nothing is asked again
    assert "A-NEW-01" in next(p for p in read_table(data, "people") if p.person_id == "P001").openalex_ids
    assert not any(s.left == "openalex:A-NEW-01" for s in resolve(load_dataset(data)).suggestions)
    links = [l for l in read_table(data, "links") if l.proof == "W-IMP-2"]
    assert ("P001", "P003") in {l.pair for l in links}
    # The homonym "Lee Novak" now links to two seeds, so they become a NEW person,
    # never merged into the existing Lee Novak (P014).
    assert not any("P014" in l.pair for l in links)
    homonym = next(p for p in read_table(data, "people") if "A-NEW-02" in p.openalex_ids)
    assert homonym.person_id != "P014" and homonym.full_name == "Lee Novak"


def test_person_merge_is_reversible_and_cannot_link_wins(data):
    (data / "review_decisions.csv").write_text(
        "left,right,decision,reason,date\nP019,P020,yes,test merge,2026-12-01\n", encoding="utf-8"
    )
    ds = load_dataset(data)
    assert "P020" not in ds.people and ds.merged_into["P020"] == "P019"
    assert not any(l.person_a == l.person_b for l in ds.links)
    (data / "review_decisions.csv").write_text("left,right,decision,reason,date\n", encoding="utf-8")
    assert "P020" in load_dataset(data).people  # undone by deleting the row
    (data / "review_decisions.csv").write_text(
        "left,right,decision,reason,date\nP019,P020,no,,2026-12-01\nP020,P019,yes,,2026-12-02\n", encoding="utf-8"
    )
    assert "P020" in load_dataset(data).people  # a 'no' blocks a later 'yes'


def test_forget_removes_everything_and_survives_reimport(data):
    _import(data)
    apply_resolution(data, resolve(load_dataset(data)), load_dataset(data).items)
    counts = forget(data, "P003")
    assert counts["people"] == 1 and counts["links"] > 0
    ds = load_dataset(data)
    assert "P003" not in ds.people
    assert all("P003" not in l.pair for l in ds.links)
    # importing the same public records again must not bring Marcus Bell back
    _import(data)
    res = resolve(load_dataset(data))
    assert "Marcus Bell" not in {n.full_name for n in res.new_people}
    assert res.dropped.get("openalex:A-FIX-1003") == "forgotten person"
    # and no plain-text name is kept in the tombstone file
    assert "Marcus" not in (data / "forgotten.csv").read_text(encoding="utf-8")
