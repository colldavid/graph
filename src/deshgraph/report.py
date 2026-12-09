"""Human-readable text output for the command line, and wording shared with the HTML pages (site.py).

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
