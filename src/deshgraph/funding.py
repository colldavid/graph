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
# rendering

CSS = """
@page { size: Letter; margin: 12mm 14mm 13mm 14mm; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font: 9.7pt/1.4 "Segoe UI", "Inter", "Helvetica Neue", Arial, sans-serif; color: #161a22; margin: 0 auto;
       max-width: 188mm; padding: 0; }
@media screen { body { padding: 28px 20px 60px; } }
a { color: #1746b3; text-decoration: none; word-break: break-word; }
.eyebrow { font-size: 8pt; letter-spacing: .14em; text-transform: uppercase; color: #5b6472; font-weight: 600; }
h1 { font-size: 23pt; line-height: 1.1; margin: 3px 0 4px; letter-spacing: -.01em; }
.sub { color: #5b6472; font-size: 9.2pt; }
h2 { font-size: 12.5pt; margin: 16px 0 6px; padding-top: 8px; border-top: 1.5px solid #161a22; break-after: avoid; }
h3 { font-size: 10.6pt; margin: 12px 0 3px; break-after: avoid; }
p { margin: 0 0 6px; }
.intro { color: #3d4553; margin-bottom: 8px; }
.short { background: #f2f5fa; border-left: 3px solid #1746b3; padding: 9px 13px; margin: 12px 0 2px; }
.short ul { margin: 0; padding-left: 16px; } .short li { margin: 3px 0; }
.cols { display: grid; grid-template-columns: 1.25fr 1fr; gap: 18px; }
ul.facts { margin: 0; padding-left: 15px; } ul.facts li { margin: 2.5px 0; }
.src { color: #7a8391; font-size: 8pt; white-space: nowrap; }
.label { font-size: 8pt; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: #5b6472; margin-bottom: 4px; }
table { border-collapse: collapse; width: 100%; font-size: 9.4pt; }
th { text-align: left; font-size: 8pt; letter-spacing: .08em; text-transform: uppercase; color: #5b6472; font-weight: 700;
     border-bottom: 1px solid #c9cfd8; padding: 3px 8px 4px 0; }
td { vertical-align: top; padding: 5px 8px 5px 0; border-bottom: 1px solid #e6e9ee; }
td.when { white-space: nowrap; font-weight: 600; width: 13%; }
td.co { font-weight: 600; width: 17%; } td.srcs { width: 15%; } td.srcs a { word-break: normal; }
.item { border: 1px solid #d5dae2; border-radius: 6px; padding: 7px 11px 6px; margin: 6px 0; break-inside: avoid; }
.keep { break-inside: avoid; }
.ihead { display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }
.num { font-weight: 700; color: #1746b3; min-width: 20px; }
.iname { font-weight: 700; font-size: 11pt; flex: 1; }
.tag { font-size: 7.6pt; border: 1px solid #c9cfd8; border-radius: 9px; padding: 0 7px; color: #3d4553; white-space: nowrap; }
.tag.checked { border-color: #1c7a4b; color: #14603a; } .tag.partly { border-color: #a86a00; color: #7d4f00; }
.fb { font-size: 8pt; color: #5b6472; white-space: nowrap; } .fb b { display: inline-block; border: 1px solid #8a93a1;
     width: 15px; text-align: center; border-radius: 3px; margin-left: 3px; color: #3d4553; font-weight: 600; }
dl { display: grid; grid-template-columns: 78px 1fr; gap: 1px 10px; margin: 0; }
dt { color: #5b6472; font-size: 8.6pt; padding-top: 1px; } dd { margin: 0; }
.links { font-size: 8.4pt; }
ul.out { margin: 0; padding-left: 15px; columns: 2; column-gap: 22px; font-size: 9.2pt; } ul.out li { margin: 2px 0; break-inside: avoid; }
.reading { margin-top: 7px; }
.tsrc { color: #5b6472; margin-top: 5px; }
table { break-inside: auto; } tr { break-inside: avoid; }
.respond { border: 1px solid #161a22; border-radius: 6px; padding: 9px 13px; margin-top: 8px; break-inside: avoid; }
.foot { color: #5b6472; font-size: 8.4pt; margin-top: 14px; } .foot li { margin: 2px 0; }
"""


def _e(s) -> str:
    return html.escape(str(s), quote=True)


def _date(d: dt.date, short: bool = False) -> str:
    return f"{d:%b}. {d.day}, {d.year}" if short else f"{d:%B} {d.day}, {d.year}"


def _short_url(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).split("/")[0]


def _links(sources: list[Source]) -> str:
    return ", ".join(f'<a href="{_e(x.url)}">{_e(x.label)}</a>' for x in sources)


def _item_html(n: int, it: Item) -> str:
    rows = [("Why it fits", it.fit), ("What we found", it.found), ("Timing", it.timing), ("First step", it.next_step),
            ("Watch out", it.caution)]
    dl = "".join(f"<dt>{_e(k)}</dt><dd>{_e(v)}</dd>" for k, v in rows if v)
    links = " &nbsp;·&nbsp; ".join(f'<a href="{_e(s.url)}">{_e(s.label)}</a> <span class="src">({_e(_short_url(s.url))})</span>' for s in it.sources)
    dl += f'<dt>Sources</dt><dd class="links">{links} <span class="src">· checked {_date(it.checked, True)}</span></dd>'
    fb = "".join(f"<b>{c}</b>" for c, _ in FEEDBACK)
    return (f'<div class="item"><div class="ihead"><span class="num">{n}</span><span class="iname">{_e(it.name)}</span>'
            f'<span class="tag">{_e(it.kind)}</span><span class="tag {it.status}">{STATUS_LABEL[it.status]}</span>'
            f'<span class="fb">{fb}</span></div><dl>{dl}</dl></div>')


def render_html(b: Brief) -> str:
    parts = [f'<div class="eyebrow">Funding brief · {_e(b.stage)}</div><h1>{_e(b.company)}</h1>',
             f'<div class="sub">Prepared {_date(b.prepared)}' + (f" · {_e(b.prepared_by)}" if b.prepared_by else "") + "</div>"]
    if b.in_short:
        parts.append('<div class="short"><ul>' + "".join(f"<li>{_e(s)}</li>" for s in b.in_short) + "</ul></div>")
    if b.understood or b.questions:
        facts = "".join(f"<li>{_e(f.text)}" + (f' <span class="src">[{_e(f.source)}]</span>' if f.source else "") + "</li>" for f in b.understood)
        qs = "".join(f"<li>{_e(q)}</li>" for q in b.questions)
        parts.append('<h2>What we understood</h2><div class="cols"><div><div class="label">From your materials</div>'
                     f'<ul class="facts">{facts}</ul></div><div><div class="label">Please confirm or correct</div>'
                     f'<ul class="facts">{qs}</ul></div></div>')
    if b.timeline:
        rows = "".join(f'<tr><td class="when">{_e(r.when)}</td><td>{_e(r.need)}</td><td>{_e(r.implication)}</td></tr>' for r in b.timeline)
        parts.append('<div class="keep"><h2>Working backward from your dates</h2><table><tr><th>When</th><th>What has to be in place</th>'
                     f"<th>What that means for funding</th></tr>{rows}</table>" +
                     (f'<p class="links tsrc">Sources for this table: {_links(b.timeline_sources)}</p>' if b.timeline_sources else "") + "</div>")
    if b.comparables:
        c = b.comparables
        rows = "".join(
            f'<tr><td class="co">{_e(r.company)}</td><td>{_e(r.round)}</td><td>{_e(r.lead)}</td><td>{_e(r.story)}</td>'
            f'<td class="links srcs">{_links(r.sources)}</td></tr>' for r in c.rows)
        parts.append(f'<div class="keep"><h2>{_e(c.title)}</h2>' + (f'<p class="intro">{_e(c.intro)}</p>' if c.intro else "") +
                     "<table><tr><th>Company</th><th>Round</th><th>Led by</th><th>Raised on</th><th>Source</th></tr>"
                     f"{rows}</table></div>" + (f'<p class="reading"><b>Our reading:</b> {_e(c.reading)}</p>' if c.reading else ""))
    codes = ", ".join(f"<b>{c}</b> = {t}" for c, t in FEEDBACK)
    parts.append(f'<h2>Suggestions</h2><p class="intro">Each entry was checked against the linked page on the date shown. '
                 f"Please mark each one: {codes}.</p>")
    n = 0
    for g in b.groups:
        head = f"<h3>{_e(g.title)}</h3>" + (f'<p class="intro">{_e(g.intro)}</p>' if g.intro else "")
        for i, it in enumerate(g.items):
            n += 1
            card = _item_html(n, it)
            parts.append(f'<div class="keep">{head}{card}</div>' if i == 0 else card)
        if not g.items:
            parts.append(head)
    if b.left_out:
        parts.append('<h2>Looked at and left out</h2><ul class="out">' +
                     "".join(f"<li><b>{_e(x.name)}</b>: {_e(x.reason)}</li>" for x in b.left_out) + "</ul>")
    parts.append('<div class="respond"><div class="label">How to respond</div>Reply with each number and a letter '
                 f"({codes}), for example <i>1 N, 2 K, 3 X</i>. Then tell us what we missed, and correct anything in "
                 "<i>What we understood</i>. Your marks are how this gets better for the next company.</div>")
    if b.method:
        parts.append('<ul class="foot">' + "".join(f"<li>{_e(m)}</li>" for m in b.method) + "</ul>")
    title = f"Funding brief: {b.company}"
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{_e(title)}</title>'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><style>{CSS}</style></head>'
            f'<body>{"".join(parts)}</body></html>')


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
    return result
