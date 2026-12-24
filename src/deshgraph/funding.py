"""Funding briefs: a short, checked list of funding possibilities for one company.

A brief is written as one YAML file (kept in data/private/ for real companies) and rendered to a
printable HTML page and a PDF. The loader enforces the rules that make a brief trustworthy:

  * every suggestion carries at least one source link and the date it was checked;
  * nothing marked unverified can be included;
  * nothing the company already told us about (the `already_known` list) can be suggested.

The research itself is done upstream (by a person or an agent); this module is the last gate.
"""

from __future__ import annotations

import datetime as dt
import html
import re
import shutil
import subprocess
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

STATUS_LABEL = {"checked": "Checked", "partly": "Partly checked"}
FEEDBACK = (("N", "new and useful"), ("K", "already knew"), ("X", "not a fit"))


class Source(BaseModel):
    label: str
    url: str

    @field_validator("url")
    @classmethod
    def _http(cls, v: str) -> str:
        if not re.match(r"https?://", v):
            raise ValueError(f"source url must start with http(s)://, got {v!r}")
        return v


class Fact(BaseModel):
    text: str
    source: str = ""  # e.g. "deck p.9", "email"


class TimelineRow(BaseModel):
    when: str
    need: str
    implication: str


class Item(BaseModel):
    name: str
    kind: str
    fit: str
    found: str = ""
    timing: str = ""
    next_step: str = ""
    caution: str = ""
    sources: list[Source] = Field(min_length=1)
    checked: dt.date
    status: Literal["checked", "partly"]


class Group(BaseModel):
    title: str
    intro: str = ""
    page: str = ""  # if set, this group starts a new printed page under this heading
    new_page: bool = False  # start a new printed page without a page heading
    with_comparables: bool = False  # print the comparables table at the top of this group
    items: list[Item]


class Comparable(BaseModel):
    company: str
    round: str
    lead: str = ""
    story: str = ""
    sources: list[Source] = Field(min_length=1)


class Comparables(BaseModel):
    title: str = "What comparable companies raised"
    intro: str = ""
    rows: list[Comparable] = Field(min_length=1)
    reading: str = ""  # our inference from the table, labelled as such


class LeftOut(BaseModel):
    name: str
    reason: str


class Brief(BaseModel):
    company: str
    prepared: dt.date
    prepared_by: str = ""
    stage: str = "First draft for review"
    in_short: list[str] = []
    understood: list[Fact] = []
    questions: list[str] = []
    timeline: list[TimelineRow] = []
    timeline_sources: list[Source] = []
    comparables: Comparables | None = None
    groups: list[Group]
    left_out: list[LeftOut] = []
    closing_page: bool = True  # "Also considered" and the method notes start a new printed page
    already_known: list[str] = []
    method: list[str] = []

    def items(self) -> list[Item]:
        return [it for g in self.groups for it in g.items]


def _key(name: str) -> str:
    """Normalise an organisation name for the already-known check."""
    name = re.sub(r"\(.*?\)", " ", name.lower())
    name = re.sub(r"\b(ventures?|capital|partners?|vc|fund|llc|inc|group|management|investments?)\b", " ", name)
    return re.sub(r"[^a-z0-9]+", "", name)


def already_known_hits(brief: Brief) -> list[tuple[str, str]]:
    """Suggestions whose name matches something the company already told us about."""
    known = {_key(k): k for k in brief.already_known if _key(k)}
    hits = []
    for it in brief.items():
        k = _key(it.name)
        if k and k in known:
            hits.append((it.name, known[k]))
    return hits


def load_brief(path: str | Path) -> Brief:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for g in raw.get("groups", []):
        for it in g.get("items", []):
            if it.get("status") == "unverified":
                raise ValueError(f"{it.get('name')!r} is marked unverified: check it or move it to left_out")
    brief = Brief.model_validate(raw)
    hits = already_known_hits(brief)
    if hits:
        raise ValueError("already known to the company, so not a suggestion: " + "; ".join(f"{a} (matches {b!r})" for a, b in hits))
    return brief


# ---------------------------------------------------------------------------
# rendering: a plain, standard document. Page 1 is the overview; each group with a `page` heading
# starts a new printed page (investors, grants, ...). Arial, black text, thin rules, page numbers.

CSS = """
@page { size: Letter; margin: 13mm 16mm 14mm 16mm;
        @bottom-left { content: "__FOOT__"; font: 7.5pt Arial, Helvetica, sans-serif; color: #555; }
        @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 7.5pt Arial, Helvetica, sans-serif; color: #555; } }
* { box-sizing: border-box; }
body { font: 9pt/1.32 Arial, Helvetica, sans-serif; color: #000; margin: 0 auto; max-width: 182mm; }
@media screen { body { padding: 24px 18px 60px; } .page { border-top: 1px dashed #999; margin-top: 28px; padding-top: 8px; } }
a { color: #1f3f86; text-decoration: none; }
h1 { font-size: 16pt; margin: 0 0 2px; }
.meta { font-size: 8.8pt; color: #333; padding-bottom: 6px; border-bottom: 1.2pt solid #000; margin-bottom: 4px; }
h2 { font-size: 11pt; margin: 9px 0 3px; padding-bottom: 2px; border-bottom: .6pt solid #000; break-after: avoid; }
h3 { font-size: 9.6pt; margin: 10px 0 3px; break-after: avoid; }
.page { break-before: page; }
.page > h2:first-child { margin-top: 0; }
.pb { break-before: page; height: 0; margin: 0; }
p { margin: 0 0 4px; }
ul { margin: 0 0 3px; padding-left: 14px; } li { margin: 0 0 1.5px; }
.intro { margin-bottom: 5px; }
.cols { display: grid; grid-template-columns: 1.15fr 1fr; gap: 16px; }
.cols h3 { margin-top: 2px; }
.ref { color: #555; font-size: 8pt; }
table { border-collapse: collapse; width: 100%; font-size: 8.5pt; margin: 2px 0 3px; }
th { text-align: left; font-weight: bold; background: #e9e9e9; border: .5pt solid #888; padding: 2px 5px; }
td { vertical-align: top; border: .5pt solid #888; padding: 2px 5px; }
tr { break-inside: avoid; }
td.when { white-space: nowrap; font-weight: bold; width: 12%; }
td.co { font-weight: bold; width: 17%; } td.srcs { width: 14%; font-size: 8pt; }
.small { font-size: 8pt; color: #333; }
.item { margin: 0 0 10px; break-inside: avoid; }
.ih { display: flex; align-items: baseline; gap: 6px; border-bottom: .4pt solid #bbb; margin-bottom: 3px; }
.ih .name { font-weight: bold; font-size: 9.8pt; }
.ih .kind { color: #444; font-size: 8.4pt; flex: 1; }
.marks { font-size: 7.6pt; color: #333; white-space: nowrap; }
.bx { display: inline-block; width: 7.5pt; height: 7.5pt; border: .7pt solid #333; margin: 0 2px -1px 7px; }
.item p { margin: 0 0 2px; }
.lab { font-weight: bold; }
.srcline { font-size: 8pt; color: #333; }
ul.out { columns: 2; column-gap: 18px; font-size: 8.6pt; } ul.out li { break-inside: avoid; margin-bottom: 3px; }
.respond { border: .6pt solid #000; padding: 4px 7px; margin: 10px 0 0; break-inside: avoid; }
.notes { font-size: 7.6pt; color: #444; margin-top: 6px; } .notes li { margin: 0 0 1px; }
"""


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def _date(d: dt.date, short: bool = False) -> str:
    return f"{d:%b}. {d.day}, {d.year}" if short else f"{d:%B} {d.day}, {d.year}"


def _short_url(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).split("/")[0]


def _links(sources: list[Source]) -> str:
    return ", ".join(f'<a href="{_e(x.url)}">{_e(x.label)}</a>' for x in sources)


def _marks() -> str:
    labels = {"N": "New", "K": "Knew", "X": "Not a fit"}
    return '<span class="marks">' + "".join(f'<span class="bx"></span>{labels[c]}' for c, _ in FEEDBACK) + "</span>"


def _item_html(n: int, it: Item) -> str:
    body = " ".join(x for x in (it.fit, it.found) if x)
    out = [f'<div class="item"><div class="ih"><span class="name">{n}. {_e(it.name)}</span>'
           f'<span class="kind">{_e(it.kind)}</span>{_marks()}</div><p>{_e(body)}</p>']
    for label, text in (("Timing", it.timing), ("Next step", it.next_step), ("Caution", it.caution)):
        if text:
            out.append(f'<p><span class="lab">{label}:</span> {_e(text)}</p>')
    srcs = ", ".join(f'<a href="{_e(s.url)}">{_e(s.label)}</a> ({_e(_short_url(s.url))})' for s in it.sources)
    out.append(f'<p class="srcline">Sources: {srcs}. {STATUS_LABEL[it.status]} {_date(it.checked, True)}'
               + (" (see caution)" if it.status == "partly" else "") + ".</p></div>")
    return "".join(out)


def _comparables_html(c: Comparables) -> str:
    rows = "".join(
        f'<tr><td class="co">{_e(r.company)}</td><td>{_e(r.round)}</td><td>{_e(r.lead)}</td><td>{_e(r.story)}</td>'
        f'<td class="srcs">{_links(r.sources)}</td></tr>' for r in c.rows)
    return (f"<h3>{_e(c.title)}</h3>" + (f'<p class="intro">{_e(c.intro)}</p>' if c.intro else "") +
            "<table><tr><th>Company</th><th>Round</th><th>Led by</th><th>Why it is comparable</th><th>Source</th></tr>"
            f"{rows}</table>" + (f'<p><span class="lab">Our reading:</span> {_e(c.reading)}</p>' if c.reading else ""))


def render_html(b: Brief) -> str:
    meta = " · ".join(x for x in ("Funding brief", b.stage, f"Prepared by {b.prepared_by}" if b.prepared_by else "",
                                  _date(b.prepared)) if x)
    parts = [f"<h1>{_e(b.company)}</h1>", f'<div class="meta">{_e(meta)}</div>']
    if b.in_short:
        parts.append("<h2>Summary</h2><ul>" + "".join(f"<li>{_e(s)}</li>" for s in b.in_short) + "</ul>")
    if b.understood or b.questions:
        facts = "".join(f"<li>{_e(f.text)}" + (f' <span class="ref">({_e(f.source)})</span>' if f.source else "") + "</li>"
                        for f in b.understood)
        qs = "".join(f"<li>{_e(q)}</li>" for q in b.questions)
        parts.append(f'<h2>What we understood</h2><div class="cols"><div><h3>From your materials</h3><ul>{facts}</ul></div>'
                     f"<div><h3>Please confirm or correct</h3><ul>{qs}</ul></div></div>")
    if b.timeline:
        rows = "".join(f'<tr><td class="when">{_e(r.when)}</td><td>{_e(r.need)}</td><td>{_e(r.implication)}</td></tr>'
                       for r in b.timeline)
        parts.append("<h2>Working backward from your dates</h2><table><tr><th>When</th><th>What has to be in place</th>"
                     f"<th>What it means for funding</th></tr>{rows}</table>" +
                     (f'<p class="small">Sources for this table: {_links(b.timeline_sources)}</p>' if b.timeline_sources else ""))
    parts.append('<p class="respond">Please mark each item on the pages that follow: <b>N</b> if it is new and useful, '
                 '<b>K</b> if you already knew it, <b>X</b> if it is not a fit. Tick the boxes, or reply with the numbers and '
                 'letters (for example <i>1 N, 2 K</i>). Anything we missed or got wrong is just as useful to hear.</p>')
    placed = any(g.with_comparables for g in b.groups)
    if b.comparables and not placed:
        parts.append(f'<section class="page"><h2>Comparable companies</h2>{_comparables_html(b.comparables)}</section>')
    n, open_page = 0, False
    for g in b.groups:
        if g.page:
            if open_page:
                parts.append("</section>")
            parts.append(f'<section class="page"><h2>{_e(g.page)}</h2>')
            open_page = True
        if g.new_page and not g.page:
            parts.append('<div class="pb"></div>')
        if g.with_comparables and b.comparables:
            parts.append(_comparables_html(b.comparables))
        parts.append(f"<h3>{_e(g.title)}</h3>" + (f'<p class="intro">{_e(g.intro)}</p>' if g.intro else ""))
        for it in g.items:
            n += 1
            parts.append(_item_html(n, it))
    if b.closing_page:
        parts.append('<div class="pb"></div>')
    if b.left_out:
        parts.append('<h3>Also considered, and why we left it out</h3><ul class="out">' +
                     "".join(f"<li><b>{_e(x.name)}:</b> {_e(x.reason)}</li>" for x in b.left_out) + "</ul>")
    if b.method:
        parts.append('<ul class="notes">' + "".join(f"<li>{_e(m)}</li>" for m in b.method) + "</ul>")
    if open_page:
        parts.append("</section>")
    title = f"Funding brief: {b.company}"
    foot = f"{b.company} · Funding brief · {b.stage}".replace("\\", "").replace('"', "'")
    css = CSS.replace("__FOOT__", foot)
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{_e(title)}</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><style>{css}</style></head>'
            f'<body>{"".join(parts)}</body></html>')


def pdf_pages(pdf_path: Path) -> int:
    """Count pages in a PDF written by Chromium (page objects are not compressed there)."""
    return len(re.findall(rb"/Type\s*/Page(?!s)", Path(pdf_path).read_bytes()))


BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
)


def find_browser() -> str | None:
    for p in BROWSERS:
        if Path(p).exists():
            return p
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def write_pdf(html_path: Path, pdf_path: Path) -> bool:
    """Print the HTML page to PDF with a locally installed Chromium-based browser. False if none is found."""
    browser = find_browser()
    if not browser:
        return False
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf_path.resolve()}", html_path.resolve().as_uri()],
                   check=True, capture_output=True, timeout=120)
    return pdf_path.exists()


def build(yaml_path: str | Path, out_dir: str | Path | None = None, pdf: bool = True) -> dict:
    src = Path(yaml_path)
    brief = load_brief(src)
    out = Path(out_dir) if out_dir else src.parent
    out.mkdir(parents=True, exist_ok=True)
    html_path = out / f"{src.stem}.html"
    html_path.write_text(render_html(brief), encoding="utf-8")
    result = {"html": html_path, "pdf": None, "items": len(brief.items()),
              "partly": sum(1 for it in brief.items() if it.status == "partly")}
    if pdf:
        pdf_path = out / f"{src.stem}.pdf"
        if write_pdf(html_path, pdf_path):
            result["pdf"] = pdf_path
            result["pages"] = pdf_pages(pdf_path)
    return result
