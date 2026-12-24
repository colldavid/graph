"""Funding briefs: the renderer, and the rules it refuses to break."""

import copy

import pytest
import yaml

from deshgraph.cli import main
from deshgraph.config import REPO_ROOT
from deshgraph.funding import build, load_brief, render_html

EXAMPLE = REPO_ROOT / "data" / "fixtures" / "funding" / "example_brief.yaml"


def variant(tmp_path, change):
    raw = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    raw = copy.deepcopy(raw)
    change(raw)
    p = tmp_path / "brief.yaml"
    p.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    return p


def test_example_renders_with_every_entry_numbered_and_sourced():
    brief = load_brief(EXAMPLE)
    page = render_html(brief)
    assert len(brief.items()) == 5
    for it in brief.items():
        assert it.name in page and it.sources[0].url in page
    assert "Partly checked" in page and "checked Dec. 1, 2026" in page
    assert "new and useful" in page and "Also considered" in page
    # the comparables table and the timeline's sources are rendered, with our inference labelled as ours
    assert "Gridline Sensing" in page and "Our reading:" in page and "Sources for this table" in page


def test_each_section_starts_its_own_page_and_comparables_sit_with_investors():
    page = render_html(load_brief(EXAMPLE))
    assert page.count('<section class="page">') == 2  # overview is page 1; investors and grants each start a page
    investors = page.split('<section class="page"><h2>Investors</h2>')[1].split("</section>")[0]
    assert "Gridline Sensing" in investors and "Harbor Row Climate Seed" in investors
    assert "Arial" in page and "counter(pages)" in page


def test_a_comparable_without_a_source_is_refused(tmp_path):
    p = variant(tmp_path, lambda r: r["comparables"]["rows"][0].update(sources=[]))
    with pytest.raises(ValueError):
        load_brief(p)


def test_unverified_entries_are_refused(tmp_path):
    p = variant(tmp_path, lambda r: r["groups"][0]["items"][0].update(status="unverified"))
    with pytest.raises(ValueError, match="unverified"):
        load_brief(p)


def test_an_entry_without_a_source_is_refused(tmp_path):
    p = variant(tmp_path, lambda r: r["groups"][0]["items"][0].update(sources=[]))
    with pytest.raises(ValueError):
        load_brief(p)
    p = variant(tmp_path, lambda r: r["groups"][0]["items"][0].update(sources=[{"label": "site", "url": "see their site"}]))
    with pytest.raises(ValueError, match="http"):
        load_brief(p)


def test_an_entry_without_a_checked_date_is_refused(tmp_path):
    p = variant(tmp_path, lambda r: r["groups"][0]["items"][0].pop("checked"))
    with pytest.raises(ValueError):
        load_brief(p)


@pytest.mark.parametrize("known", ["Harbor Row Climate Seed", "harbor row climate seed fund", "Harbor Row Climate Seed (HRCS)"])
def test_something_the_company_already_knows_cannot_be_suggested(tmp_path, known):
    p = variant(tmp_path, lambda r: r["already_known"].append(known))
    with pytest.raises(ValueError, match="already known"):
        load_brief(p)


def test_cli_writes_html_and_reports_a_refusal(tmp_path, capsys):
    assert main(["funding", str(EXAMPLE), "--out", str(tmp_path), "--no-pdf"]) == 0
    assert "5 suggestions, 2 only partly checked" in capsys.readouterr().out
    assert (tmp_path / "example_brief.html").exists()
    bad = variant(tmp_path, lambda r: r["groups"][0]["items"][0].update(status="unverified"))
    with pytest.raises(SystemExit, match="Brief refused"):
        main(["funding", str(bad), "--no-pdf"])


def test_build_without_pdf(tmp_path):
    r = build(EXAMPLE, tmp_path, pdf=False)
    assert r["pdf"] is None and r["items"] == 5 and r["partly"] == 2


def test_closing_page_and_group_breaks(tmp_path):
    page = render_html(load_brief(EXAMPLE))
    assert page.count('<div class="pb"></div>') == 1  # "Also considered" opens its own page by default
    assert page.index('<div class="pb"></div>') < page.index("Also considered")
    p = variant(tmp_path, lambda r: (r.update(closing_page=False), r["groups"][1].update(page="", new_page=True)))
    page = render_html(load_brief(p))
    assert page.count('<section class="page">') == 1 and page.count('<div class="pb"></div>') == 1
