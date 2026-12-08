"""Human-readable output: command-line text, per-ask briefs, and the one-page demo.

Every number is shown with the evidence behind it. `redact=True` replaces names with IDs,
so summaries of real data can be shared (or pasted into a chat) without names.
"""

from __future__ import annotations

import datetime as dt
import html
import math
from collections import Counter
from pathlib import Path

import networkx as nx

from .allocate import Plan
from .graph import Network, Route, chance_any, connector_table, reach_table
from .rank import Suggestion, rank_ask
from .score import ScoredItem

ROLE_ORDER = ["founder", "catalyst", "faculty", "investor", "corporate", "provider", "other"]
# Reference categorical palette, fixed order (validated light + dark; light needs visible labels).
LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
DARK = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef"]

LINK_WORDS = {
    "cofounder": "co-founders",
    "same_filing": "same Form D filing",
    "coinventor": "co-inventors",
    "coauthor": "co-authors",
    "mentored": "mentoring",
    "co_grantee": "co-investigators on a grant",
    "event": "same event",
    "linkedin": "LinkedIn connection",
}


class Namer:
    def __init__(self, net: Network, redact: bool = False):
        self.ds, self.redact = net.ds, redact

    def __call__(self, pid: str) -> str:
        return pid if self.redact else self.ds.name(pid)

    def org_of(self, pid: str) -> str:
        orgs = self.ds.orgs_of(pid, current_only=True)
        if not orgs or self.redact:
            return ""
        return orgs[0].name


def describe_item(net: Network, it: ScoredItem, n: Namer) -> str:
    l = it.link
    words = LINK_WORDS.get(l.link_type, l.link_type)
    if l.link_type == "cofounder":
        org = net.ds.orgs.get(l.proof)
        name = l.proof if (n.redact or not org) else org.name
        status = " (company active)" if it.ongoing else ""
        return f"{words} of {name}{status}, {l.last_year or 'year unknown'}"
    if l.link_type == "coauthor":
        extra = f", {l.n_people} authors" if l.n_people else ""
        return f"{words}, paper {l.proof}, {l.last_year or 'year unknown'}{extra}"
    if l.link_type == "coinventor":
        return f"{words}, patent {l.proof}, {l.last_year or 'year unknown'}"
    if l.link_type == "same_filing":
        return f"{words} {l.proof}, {l.last_year or 'year unknown'}"
    if l.link_type == "linkedin":
        return f"{words} ({l.proof})"
    return f"{words}, {l.last_year or 'year unknown'} ({l.proof})"


def hop_evidence(net: Network, asker: str, helper: str, n: Namer, max_items: int = 2) -> str:
    w = net.hop_basis(asker, helper)
    e = net.evidence(asker, helper)
    parts = []
    if e:
        used = sorted(e.used, key=lambda i: -i.score)
        parts = [describe_item(net, i, n) for i in used[:max_items]]
        if len(used) > max_items:
            parts.append(f"+{len(used) - max_items} more")
    text = "; ".join(parts) if parts else "no recorded evidence"
    if w and w.basis.startswith("rating"):
        text = f"their own {w.basis} (evidence alone: {w.calculated:.2f}); {text}"
    return text


def route_lines(net: Network, r: Route, n: Namer, target_label: str | None = None) -> list[str]:
    head = f"{n(r.nodes[0])} --> {target_label or n(r.nodes[-1])} (target)"
    lines = [f"{head:<52} estimate {r.reach:.2f}"]
    width = max(len(n(x)) for x in r.nodes)
    for i, (a, b) in enumerate(zip(r.nodes, r.nodes[1:]), start=1):
        lines.append(f"  {i}. {n(a):<{width}} -> {n(b):<{width}}  {r.hops[i - 1]:.2f}   {hop_evidence(net, a, b, n)}")
    for c, f in zip(r.connectors, r.factors):
        if f != 1.0:
            t = net.tracks[c]
            lines.append(f"     {n(c)}'s track record: {t.accepted} accepted, {t.declined} declined (x{f:.2f})")
    return lines


def path_text(net: Network, routes: list[Route], n: Namer) -> str:
    if not routes:
        return "No route within the hop limit. The graph cannot show whether two people know each other unless a source links them."
    out = []
    for k, r in enumerate(routes, 1):
        out.append(f"Route {k}")
        out.extend(route_lines(net, r, n))
        out.append("")
    if len(routes) > 1:
        out.append(f"Chance at least one route works (routes share no connector): {chance_any(routes):.2f}")
    out.append("Weights are estimates; none has been tested against real introductions yet.")
    return "\n".join(out)


def why_text(net: Network, a: str, b: str, n: Namer) -> str:
    e = net.evidence(a, b)
    lines = [f"Why the graph links {n(a)} and {n(b)}"]
    if not e:
        lines.append("  No evidence links them.")
    else:
        lines.append(f"  Calculated weight {e.weight:.3f} = 1 - product of (1 - category):")
        for cat, v in sorted(e.categories.items(), key=lambda kv: -kv[1]):
            lines.append(f"    {cat:<10} {v:.3f}")
        lines.append("  Evidence (score = base x fade):")
        for it in sorted(e.items, key=lambda i: -i.score):
            if it.ignored:
                lines.append(f"    ignored  {describe_item(net, it, n)}  [over the author limit]")
            else:
                fade = "no fade" if it.fade == 1.0 else f"fade {it.fade:.3f}"
                lines.append(f"    {it.score:.3f}  {describe_item(net, it, n)}  [{it.base} x {fade}] ({it.link.source})")
    for helper, asker in ((a, b), (b, a)):
        w = net.will.get((helper, asker))
        if w:
            lines.append(f"  {n(helper)} helping {n(asker)}: {w.weight:.2f} ({w.basis})")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

CSS = """
:root{--bg:#f7f7f5;--surface:#ffffff;--ink:#191919;--ink2:#666666;--line:#e3e3e0;--accent:#257de0;--edge:#8a8a8a;--route:#191919;
--r0:%s;--r1:%s;--r2:%s;--r3:%s;--r4:%s;--r5:%s;--r6:%s;--bar:#257de0}
@media (prefers-color-scheme:dark){:root{--bg:#111;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--line:#333;--accent:#338ced;--edge:#777;--route:#efefef;
--r0:%s;--r1:%s;--r2:%s;--r3:%s;--r4:%s;--r5:%s;--r6:%s;--bar:#338ced}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:1000px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:36px 0 10px}h3{font-size:15px;margin:0 0 6px}
.sub{color:var(--ink2);margin:0 0 20px}.note{color:var(--ink2);font-size:13px}
.banner{background:var(--surface);border:1px solid var(--line);border-left:4px solid var(--accent);padding:10px 14px;border-radius:6px;font-size:14px}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-top:16px}
.tile{background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:14px}
.tile .v{font-size:28px;font-weight:600}.tile .l{color:var(--ink2);font-size:13px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:8px;padding:16px;margin:12px 0}
table{border-collapse:collapse;width:100%%;background:var(--surface);border:1px solid var(--line);border-radius:8px;overflow:hidden;font-size:14px}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--ink2);font-weight:600;font-size:13px}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
ol.hops{margin:8px 0 0;padding-left:22px}ol.hops li{margin:3px 0}
.pill{display:inline-block;font-size:12px;padding:1px 8px;border-radius:10px;border:1px solid var(--line);color:var(--ink2)}
.draft{white-space:pre-wrap;background:var(--bg);border:1px dashed var(--line);border-radius:6px;padding:10px;font-size:13px}
svg text{fill:var(--ink);font-size:11px;paint-order:stroke;stroke:var(--surface);stroke-width:3px;stroke-linejoin:round}svg .muted{fill:var(--ink2)}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;color:var(--ink2);margin:6px 0}
.legend span{display:inline-flex;align-items:center;gap:6px}.sw{width:10px;height:10px;border-radius:50%%;display:inline-block}
a{color:var(--accent)}
""" % (*LIGHT, *DARK)


def esc(s) -> str:
    return html.escape(str(s))


def page(title: str, body: str) -> str:
    return f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{esc(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>"


def route_html(net: Network, r: Route, n: Namer) -> str:
    items = []
    for i, (a, b) in enumerate(zip(r.nodes, r.nodes[1:])):
        items.append(f"<li><b>{esc(n(a))}</b> &rarr; <b>{esc(n(b))}</b> <span class='pill'>{r.hops[i]:.2f}</span> <span class='note'>{esc(hop_evidence(net, a, b, n))}</span></li>")
    notes = []
    for c, f in zip(r.connectors, r.factors):
        if f != 1.0:
            t = net.tracks[c]
            notes.append(f"<div class='note' style='margin-left:22px'>{esc(n(c))}'s track record: {t.accepted} accepted, {t.declined} declined (route score x{f:.2f})</div>")
    return f"<ol class='hops'>{''.join(items)}</ol>{''.join(notes)}"


def draft_request(net: Network, s: Suggestion, r: Route, n: Namer) -> str:
    """Text for the Center to send to the first connector. Never sent automatically."""
    ask = s.ask
    startup = net.ds.orgs.get(ask.startup_id)
    sname = ask.startup_id if (n.redact or not startup) else startup.name
    target = n(r.nodes[-1])
    org = n.org_of(r.nodes[-1])
    if not r.connectors:
        return f"Direct contact: {n(r.nodes[0])} already knows {target}{' at ' + org if org else ''}. Suggest they reach out themselves."
    c, nxt_id = r.connectors[0], r.nodes[2]
    nxt = n(nxt_id)
    org = n.org_of(nxt_id)
    w = net.hop_basis(c, nxt_id)
    if w and w.basis.startswith("rating"):
        how = "you told us they would take a request from you"
    else:
        e = net.evidence(c, nxt_id)
        top = max(e.used, key=lambda i: i.score) if e and e.used else None
        how = f"our records show {PLAIN.get(top.link.link_type, 'a shared record')}" if top else ""
    further = f" (from there, {n(r.nodes[-1])} is the person to reach)" if len(r.nodes) > 3 else ""
    return (
        f"Hi {n(c).split()[0] if not n.redact else c},\n\n"
        f"{n(r.nodes[0])} at {sname} is working on this: {ask.description}\n\n"
        f"We think {nxt}{' at ' + org if org else ''} could help{further}"
        f"{', and ' + how if how else ''}.\n\n"
        f"Would you be willing to make an introduction? A no is completely fine, and you don't need to explain.\n"
    )


PLAIN = {
    "cofounder": "you co-founded a company together",
    "same_filing": "you were both named on a company's funding filing",
    "coinventor": "you are co-inventors on a patent",
    "coauthor": "you have published together",
    "mentored": "you mentored their team",
    "co_grantee": "you held a grant together",
    "event": "you met at a Center event",
    "linkedin": "you are connected on LinkedIn",
}


def suggestion_html(net: Network, s: Suggestion, n: Namer, with_draft: bool = True) -> str:
    cid = s.candidate.candidate_id
    label = n(cid)
    src = "AI inference, unverified" if s.candidate.fit_source != "rule" else "rule-based estimate"
    best = s.routes[0]
    body = [
        f"<div class='card'><h3>{esc(label)} <span class='pill'>value {s.value:.2f}</span></h3>",
        f"<div class='note'>Fit {s.candidate.fit:.2f} ({esc(src)}): {esc(s.candidate.rationale)}</div>",
        f"<div class='note'>Reach {s.reach:.2f} via the best of {len(s.routes)} route(s); chance at least one works {chance_any(s.routes):.2f}</div>",
        route_html(net, best, n),
    ]
    if len(s.routes) > 1:
        alts = "; ".join(" &rarr; ".join(esc(n(x)) for x in r.nodes) + f" ({r.reach:.2f})" for r in s.routes[1:])
        body.append(f"<div class='note' style='margin-top:6px'>Alternatives (no shared connector): {alts}</div>")
    if with_draft:
        body.append("<div class='note' style='margin-top:8px'>Draft for the Center to send to the connector (nothing is sent automatically):</div>")
        body.append(f"<div class='draft'>{esc(draft_request(net, s, best, n))}</div>")
    body.append("</div>")
    return "".join(body)


def brief_html(net: Network, ask_id: str, redact: bool = False) -> str:
    n = Namer(net, redact)
    ask = net.ds.asks[ask_id]
    startup = net.ds.orgs.get(ask.startup_id)
    reachable, unreachable = rank_ask(net, ask)
    title = f"{n(ask.startup_id) if redact else (startup.name if startup else ask.startup_id)}: {ask.category}"
    parts = [
        f"<h1>{esc(title)}</h1>",
        f"<p class='sub'>Ask {esc(ask.ask_id)} ({esc(ask.date)}): {esc(ask.description)}</p>",
        "<div class='banner'>Suggestions only. People decide: always ask the connector first. Weights are estimates.</div>",
        "<h2>Who could help, and the warm route to them</h2>",
    ]
    parts += [suggestion_html(net, s, n) for s in reachable] or ["<p>No candidate is reachable within three introductions.</p>"]
    if unreachable:
        rows = "".join(
            f"<tr><td>{esc(n(s.candidate.candidate_id))}</td><td class='num'>{s.candidate.fit:.2f}</td><td>{esc(s.candidate.rationale)}</td><td>{'no contacts on file' if not s.n_contacts else 'contacts on file, no route'}</td></tr>"
            for s in sorted(unreachable, key=lambda s: -s.candidate.fit)
        )
        parts.append("<h2>Good fits the network cannot reach yet</h2><p class='note'>Cold-outreach candidates, and gaps worth closing.</p>")
        parts.append(f"<table><tr><th>Candidate</th><th class='num'>Fit</th><th>Why</th><th>Status</th></tr>{rows}</table>")
    parts.append(footer(net))
    return page(title, "".join(parts))


def footer(net: Network) -> str:
    invented = "fixtures" in str(net.ds.path).replace("\\", "/")
    return (
        f"<p class='note' style='margin-top:32px'>Generated {dt.date.today().isoformat()} · config {net.cfg.fingerprint()} · "
        f"scoring year {net.cfg.year}{' · <b>all people and records are invented</b>' if invented else ''}</p>"
    )


def network_svg(net: Network, n: Namer, highlight: Route | None = None, width: int = 940, height: int = 560) -> str:
    und = nx.Graph()
    und.add_nodes_from(net.G.nodes)
    for u, v, d in net.G.edges(data=True):
        w = max(d["weight"], und[u][v]["weight"] if und.has_edge(u, v) else 0)
        und.add_edge(u, v, weight=w)
    if not und.number_of_nodes():
        return ""
    pos = nx.spring_layout(und, weight="weight", seed=3, k=1.6 / math.sqrt(und.number_of_nodes()), iterations=300)
    xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
    pad = 70

    def sx(x):
        return pad + (x - min(xs)) / ((max(xs) - min(xs)) or 1) * (width - 2 * pad)

    def sy(y):
        return 30 + (y - min(ys)) / ((max(ys) - min(ys)) or 1) * (height - 60)

    hl = set(zip(highlight.nodes, highlight.nodes[1:])) if highlight else set()
    hl |= {(b, a) for a, b in hl}
    out = [f"<svg viewBox='0 0 {width} {height}' width='100%' role='img' aria-label='Network of people linked by evidence'>"]
    for u, v, d in sorted(und.edges(data=True), key=lambda e: e[2]["weight"]):
        w = d["weight"]
        on = (u, v) in hl
        stroke = "var(--route)" if on else "var(--edge)"
        sw = 3 if on else 0.6 + 2.4 * w
        op = 1 if on else 0.18 + 0.6 * w
        out.append(
            f"<line x1='{sx(pos[u][0]):.1f}' y1='{sy(pos[u][1]):.1f}' x2='{sx(pos[v][0]):.1f}' y2='{sy(pos[v][1]):.1f}' "
            f"stroke='{stroke}' stroke-width='{sw:.2f}' stroke-opacity='{op:.2f}' stroke-linecap='round'>"
            f"<title>{esc(n(u))} – {esc(n(v))}: weight {w:.2f}</title></line>"
        )
    for pid in sorted(und.nodes):
        p = net.ds.people.get(pid)
        role = p.role if p and p.role in ROLE_ORDER else "other"
        x, y = sx(pos[pid][0]), sy(pos[pid][1])
        deg = und.degree(pid)
        tip = f"{n(pid)} ({role}{', ' + n.org_of(pid) if n.org_of(pid) else ''}) · {deg} links"
        out.append(
            f"<g><circle cx='{x:.1f}' cy='{y:.1f}' r='9' fill='var(--r{ROLE_ORDER.index(role)})' stroke='var(--surface)' stroke-width='2'><title>{esc(tip)}</title></circle>"
            f"<text x='{x + 12:.1f}' y='{y + 4:.1f}'>{esc(n(pid))}</text></g>"
        )
    out.append("</svg>")
    legend = "".join(f"<span><i class='sw' style='background:var(--r{i})'></i>{r}</span>" for i, r in enumerate(ROLE_ORDER))
    return f"<div class='legend'>{legend}<span>line thickness = link weight{'; dark line = example route' if highlight else ''}</span></div>" + "".join(out)


def reach_bars(rows, n: Namer, width: int = 940) -> str:
    """Horizontal bars: best route strength into each target organisation."""
    bar_h, gap, label_w, value_w = 16, 10, 230, 160
    plot_w = width - label_w - value_w
    h = len(rows) * (bar_h + gap) + 24
    out = [f"<svg viewBox='0 0 {width} {h}' width='100%' role='img' aria-label='Best route strength into each target organisation'>"]
    for t in (0, 0.25, 0.5, 0.75, 1.0):
        x = label_w + t * plot_w
        out.append(f"<line x1='{x:.1f}' y1='0' x2='{x:.1f}' y2='{h - 20}' stroke='var(--line)' stroke-width='1'/><text class='muted' x='{x:.1f}' y='{h - 6}' text-anchor='middle'>{t:.2f}</text>")
    for i, r in enumerate(rows):
        y = i * (bar_h + gap) + 4
        name = n(r.org_id)
        out.append(f"<text x='{label_w - 10}' y='{y + bar_h - 4}' text-anchor='end'>{esc(name)}</text>")
        if r.best:
            wpx = max(4.0, r.value * plot_w)
            x0, rad = label_w, min(4, wpx / 2)
            path = f"M{x0},{y} H{x0 + wpx - rad} Q{x0 + wpx},{y} {x0 + wpx},{y + rad} V{y + bar_h - rad} Q{x0 + wpx},{y + bar_h} {x0 + wpx - rad},{y + bar_h} H{x0} Z"
            via = " → ".join(n(x) for x in r.best.nodes)
            out.append(f"<path d='{path}' fill='var(--bar)'><title>{esc(name)}: {r.value:.2f} via {esc(via)}</title></path>")
            out.append(f"<text x='{x0 + wpx + 8:.1f}' y='{y + bar_h - 4}'>{r.value:.2f}</text>")
        else:
            out.append(f"<text class='muted' x='{label_w + 4}' y='{y + bar_h - 4}'>{'no contacts on file' if not r.n_members else 'no route'}</text>")
    out.append("</svg>")
    return "".join(out)


def plan_table(net: Network, plan: Plan, n: Namer) -> str:
    rows = []
    for o in sorted(plan.chosen, key=lambda o: (o.ask_id, -o.value)):
        ask = net.ds.asks[o.ask_id]
        via = n(o.route.connectors[0]) if o.route.connectors else "direct"
        rows.append(
            f"<tr><td>{esc(o.ask_id)}</td><td>{esc(n(ask.startup_id))}</td><td>{esc(n(o.candidate_id))}</td><td>{esc(via)}</td><td class='num'>{o.fit:.2f}</td><td class='num'>{o.route.reach:.2f}</td><td class='num'>{o.value:.2f}</td></tr>"
        )
    return "<table><tr><th>Ask</th><th>Startup</th><th>Introduce to</th><th>First connector</th><th class='num'>Fit</th><th class='num'>Reach</th><th class='num'>Value</th></tr>" + "".join(rows) + "</table>"


def summary_html(net: Network, plans: tuple[Plan, Plan, Plan], validation=None, redact: bool = False, brief_links: dict | None = None) -> str:
    n = Namer(net, redact)
    best, fcfs, free = plans
    ds = net.ds
    reach = reach_table(net)
    threshold = 0.05
    reached = [r for r in reach if r.value >= threshold]
    sources = Counter(l.source for l in ds.links)
    # three example introductions: for three different asks, the best suggestion that goes
    # through a connector (a real introduction), falling back to a direct contact
    examples = []
    for aid in sorted(ds.asks):
        reachable, _ = rank_ask(net, ds.asks[aid])
        via = [s for s in reachable if s.routes[0].connectors]
        if via or reachable:
            examples.append((via or reachable)[0])
    examples = sorted(examples, key=lambda s: -s.value)[:3]
    top_route = examples[0].routes[0] if examples else None

    parts = [
        "<h1>Connection engine: pilot demo</h1>",
        f"<p class='sub'>Who can introduce a startup to the people it needs, and why. {len(ds.people)} people, {len(ds.orgs)} organisations, {len(ds.links)} pieces of evidence.</p>",
        "<div class='banner'><b>Invented data.</b> Every person, company and record on this page is made up, to show how the engine works before any real data is used. Weights are estimates until checked against real introductions.</div>"
        if "fixtures" in str(ds.path).replace("\\", "/")
        else "<div class='banner'>Internal. Weights are estimates until checked against real introductions.</div>",
        "<div class='tiles'>",
        f"<div class='tile'><div class='v'>{len(reached)} of {len(reach)}</div><div class='l'>target organisations reachable (route ≥ {threshold})</div></div>",
        f"<div class='tile'><div class='v'>{len(best.served)} of {len(best.asks)}</div><div class='l'>open asks matched this month</div></div>",
        f"<div class='tile'><div class='v'>{len(best.chosen)}</div><div class='l'>introductions planned, no connector over their limit</div></div>",
        f"<div class='tile'><div class='v'>{len(sources)}</div><div class='l'>evidence sources: {esc(', '.join(sorted(sources)))}</div></div>",
        "</div>",
        "<h2>Three example introductions</h2>",
        "<p class='note'>The strongest suggestion for three different asks. Each link shows the record it comes from.</p>",
    ]
    for s in examples:
        ask = s.ask
        link = (brief_links or {}).get(ask.ask_id)
        head = f"<p style='margin:18px 0 0'><b>{esc(n(ask.startup_id))}</b>: {esc(ask.description)}{f' · <a href={chr(39)}{esc(link)}{chr(39)}>full brief</a>' if link else ''}</p>"
        parts.append(head + suggestion_html(net, s, n, with_draft=True))
    parts += [
        "<h2>The network</h2>",
        "<p class='note'>People linked by evidence. Hover a person or a line for details.</p>",
        f"<div class='card'>{network_svg(net, n, top_route)}</div>",
        "<h2>Can the community reach the organisations startups want?</h2>",
        "<p class='note'>Best route from any active startup into each target organisation. Unreachable targets show where to recruit a connector.</p>",
        f"<div class='card'>{reach_bars(reach, n)}</div>",
    ]
    over = free.overloaded()
    over_txt = ", ".join(f"{n(p)} ({a} requests, limit {c})" for p, (a, c) in over.items()) or "nobody"
    parts += [
        "<h2>This month's plan</h2>",
        f"<p class='note'>All open asks matched together so nobody is overloaded. Picking each startup's best routes separately would overload: <b>{esc(over_txt)}</b>. "
        f"First-come matching within limits serves {len(fcfs.served)} of {len(fcfs.asks)} asks (value {fcfs.value:.2f}); the optimized plan serves {len(best.served)} (value {best.value:.2f}).</p>",
        plan_table(net, best, n),
    ]
    conns = connector_table(net)[:6]
    rows = "".join(
        f"<tr><td>{esc(n(c.person_id))}</td><td>{esc(ds.role(c.person_id))}</td><td class='num'>{c.brokerage:.2f}</td><td class='num'>{c.routes}</td><td class='num'>{c.betweenness:.3f}</td></tr>"
        for c in conns
    )
    parts += [
        "<h2>Strongest connectors</h2>",
        "<p class='note'>Brokerage = summed strength of the startup-to-target routes a person carries. These are the people to thank, and to protect from overload.</p>",
        f"<table><tr><th>Person</th><th>Role</th><th class='num'>Brokerage</th><th class='num'>Routes</th><th class='num'>Betweenness</th></tr>{rows}</table>",
    ]
    if validation is not None:
        i, t, r, c = validation.identity, validation.ties, validation.routes, validation.calibration
        cal_row = (
            f"<tr><td>Calibration from {c['labels']} ratings</td><td>parameter error {c['error_before']:.3f} → {c['error_after']:.3f}; route estimate {r['engine_estimate']:.3f} → {r.get('calibrated_estimate', r['engine_estimate']):.3f} (true {r.get('calibrated_true', r['engine_true']):.3f})</td><td>starting values</td></tr>"
        )
        parts += [
            "<h2>Does it work? Checked against a simulated community with known truth</h2>",
            "<p class='note'>A generated community of ~75 people where the true relationships are known, observed through noisy sources (missing papers, name variants, homonyms, partial LinkedIn). This tests the method, not the real network.</p>",
            "<table><tr><th>Part</th><th>Engine</th><th>Naive baseline</th></tr>"
            f"<tr><td>Matching people across sources</td><td>{i['wrong']} wrong merges, precision {i['precision']:.2f}, recall {i['recall']:.2f}</td><td>name only: {i['baseline_wrong']} wrong merges</td></tr>"
            f"<tr><td>Telling real ties from weak ones (AUC)</td><td>{t['auc_engine']:.2f}</td><td>counting shared records: {t['auc_count']:.2f}</td></tr>"
            f"<tr><td>True success of the chosen route</td><td>{r['engine_true']:.3f}</td><td>shortest route: {r['baseline_true']:.3f}</td></tr>"
            f"{cal_row}</table>",
        ]
    parts += [
        "<h2>What this needs next</h2>",
        "<ul><li>The pilot's startups, founders, faculty leads and Catalysts (the starting list).</li>"
        "<li>Approval before using internal Center records or LinkedIn exports.</li>"
        "<li>About 30 quick ratings (\"would you introduce this person?\") to calibrate the weights.</li>"
        "<li>A log of introductions made and what happened, which is the only real test.</li></ul>",
        footer(net),
    ]
    return page("Connection engine: pilot demo", "".join(parts))
