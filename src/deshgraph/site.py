"""The demo site: one landing page plus a brief per ask. Self-contained HTML, no external assets.

Design rule for every example: separate what the startup GIVES (its ask) from what the
engine ADDS (the match, the warm route, the evidence, the draft note).

The hero art is the community's own graph, drawn as a constellation on a canvas, with the
example routes lighting up in turn. Role colours use the validated dark categorical palette
in fixed order; names are always text, never colour alone.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
from collections import Counter

import networkx as nx

from .allocate import Plan
from .graph import Network, Route, chance_any, connector_table, reach_table
from .rank import Suggestion, rank_ask
from .report import DARK, ROLE_ORDER, Namer, draft_request

HOP_WORDS = {
    "cofounder": "co-founded a company together",
    "same_filing": "named on the same funding filing",
    "coinventor": "co-inventors on a patent",
    "coauthor": "published together",
    "mentored": "mentored the team",
    "co_grantee": "held a grant together",
    "event": "met at a Center event",
    "linkedin": "connected on LinkedIn",
}
SOURCE_WORDS = {
    "openalex": "research papers",
    "patentsview": "patents",
    "formd": "funding filings",
    "deshpande": "Center records",
    "linkedin": "opt-in LinkedIn exports",
    "manual": "hand-entered records",
}


def esc(s) -> str:
    return html.escape(str(s))


def pct(x: float) -> str:
    return f"{round(x * 100)}%"


CSS = """
:root{--bg:#000;--s1:#0a0a0b;--s2:#111113;--line:#1d1d21;--ink:#f4f4f5;--ink2:#9a9aa2;--ink3:#5d5d66;--accent:#338ced;--glow:#9cc8ff;--crit:#eb6263;
%s}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Inter,ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
a{color:var(--ink);text-decoration:none;border-bottom:1px solid var(--ink3)}a:hover{border-color:var(--ink)}
.wrap{max-width:1160px;margin:0 auto;padding:0 28px}
.eyebrow{font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--ink2);margin:0 0 14px}
.eyebrow b{color:var(--accent);font-weight:600}
h1{font-size:clamp(40px,6.4vw,84px);line-height:1.0;letter-spacing:-.035em;margin:0 0 20px;font-weight:650}
h2{font-size:clamp(28px,3.6vw,46px);line-height:1.08;letter-spacing:-.025em;margin:0 0 14px;font-weight:620}
h3{font-size:20px;letter-spacing:-.01em;margin:0 0 6px;font-weight:600}
.lede{font-size:19px;color:var(--ink2);max-width:640px;margin:0}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;color:var(--ink3)}
section{padding:110px 0;border-top:1px solid var(--line)}
/* hero */
.hero{position:relative;min-height:min(100vh,980px);display:flex;flex-direction:column;justify-content:flex-end;overflow:hidden;border:0;padding:0}
.hero canvas{position:absolute;inset:0;width:100%%;height:100%%}
.hero::after{content:"";position:absolute;inset:0;pointer-events:none;background:linear-gradient(90deg,#000 18%%,transparent 52%%),linear-gradient(180deg,transparent 70%%,#000 100%%)}
.hero .wrap{position:relative;z-index:2;width:100%%;padding-bottom:56px;pointer-events:none}
.hero .wrap a,.hero .wrap .legend{pointer-events:auto}
.tag{display:inline-flex;gap:8px;align-items:center;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--ink2);border:1px solid var(--line);background:#0008;border-radius:99px;padding:6px 12px;margin-bottom:26px;backdrop-filter:blur(6px)}
.tag i{width:6px;height:6px;border-radius:50%%;background:var(--accent);box-shadow:0 0 10px var(--accent)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:0;margin-top:54px;border-top:1px solid var(--line)}
.stat{padding:22px 22px 0 0}.stat .v{font-size:clamp(30px,3.4vw,46px);font-weight:620;letter-spacing:-.03em;line-height:1}
.stat .v small{font-size:.5em;color:var(--ink2);font-weight:500;letter-spacing:0}
.stat .l{color:var(--ink2);font-size:13.5px;margin-top:8px;max-width:210px}
.legend{display:flex;flex-wrap:wrap;gap:16px;font-size:12.5px;color:var(--ink2);margin-top:26px}
.legend span{display:inline-flex;gap:7px;align-items:center}.dot{width:8px;height:8px;border-radius:50%%;display:inline-block}
#tip{position:fixed;z-index:9;pointer-events:none;background:#0c0c0ef2;border:1px solid var(--line);border-radius:8px;padding:8px 11px;font-size:13px;display:none;max-width:260px}
#tip small{display:block;color:var(--ink2)}
/* how */
.cols3{display:grid;grid-template-columns:1fr auto 1.25fr auto 1fr;gap:18px;align-items:stretch;margin-top:44px}
.card{background:var(--s1);border:1px solid var(--line);border-radius:16px;padding:26px}
.card.engine{background:linear-gradient(180deg,#0c1422,#0a0a0b 70%%);border-color:#1c2c44}
.arrow{align-self:center;color:var(--ink3);font-size:22px}
.card ul{margin:14px 0 0;padding:0;list-style:none}.card li{padding:8px 0;border-top:1px solid var(--line);color:var(--ink2);font-size:14.5px;display:flex;justify-content:space-between;gap:12px}
.card li b{color:var(--ink);font-weight:500}
/* examples */
.tabs{display:flex;gap:8px;flex-wrap:wrap;margin:34px 0 18px}
.tab{background:transparent;color:var(--ink2);border:1px solid var(--line);border-radius:99px;padding:9px 16px;font:inherit;font-size:14px;cursor:pointer}
.tab[aria-selected=true]{background:var(--ink);color:#000;border-color:var(--ink)}
.ex{display:none}.ex.on{display:grid;grid-template-columns:.8fr 1fr 1.2fr;gap:0;border:1px solid var(--line);border-radius:18px;overflow:hidden;background:var(--s1)}
.ex>div{padding:28px}.ex>div+div{border-left:1px solid var(--line)}
.ex .gives{background:#000}
.step{font-size:11.5px;letter-spacing:.14em;text-transform:uppercase;color:var(--ink3);margin-bottom:18px;display:flex;gap:8px;align-items:center}
.step b{color:var(--accent);font-weight:600}.step.in b{color:var(--ink2)}
.quote{font-size:20px;line-height:1.35;letter-spacing:-.01em;margin:8px 0 0}
.who{color:var(--ink2);font-size:14px}
.big{font-size:44px;font-weight:620;letter-spacing:-.03em;line-height:1}.big small{font-size:14px;color:var(--ink2);font-weight:400;letter-spacing:0;margin-left:8px}
.reasons{margin:16px 0 0;padding:0;list-style:none}.reasons li{font-size:14px;color:var(--ink2);padding:5px 0 5px 18px;position:relative}
.reasons li::before{content:"";position:absolute;left:2px;top:13px;width:6px;height:1.5px;background:var(--accent)}
.chip{display:inline-block;font-size:11.5px;border:1px solid var(--line);border-radius:99px;padding:2px 9px;color:var(--ink2);margin-top:14px}
.chain{margin-top:6px}
.node{display:flex;gap:12px;align-items:center}
.av{width:38px;height:38px;border-radius:50%%;display:grid;place-items:center;font-size:12.5px;font-weight:600;background:#000;border:2px solid var(--c,#555);flex:none}
.node .nm{font-weight:560}.node .rl{font-size:13px;color:var(--ink2)}
.hop{margin:4px 0 4px 18px;padding:10px 0 10px 30px;border-left:2px solid var(--line);font-size:13.5px;color:var(--ink2)}
.hop .w{color:var(--ink);font-weight:560;margin-right:6px}
.hop .mono{display:block;margin-top:2px}
.sub{grid-column:1/-1;border-top:1px solid var(--line);border-left:0!important;display:flex;gap:26px;flex-wrap:wrap;align-items:flex-start;padding:18px 28px!important;font-size:13.5px;color:var(--ink2)}
details{flex:1;min-width:300px}summary{cursor:pointer;color:var(--ink);list-style:none}summary::before{content:"+ ";color:var(--accent)}details[open] summary::before{content:"– "}
.draft{white-space:pre-wrap;margin-top:12px;padding:16px;border:1px dashed #2a2a30;border-radius:10px;color:var(--ink2);font-size:13.5px;background:#000}
/* reach */
.reach{display:grid;grid-template-columns:1fr 1fr;gap:6px 48px;margin-top:40px}
.rrow{display:grid;grid-template-columns:200px 1fr 44px;gap:12px;align-items:center;font-size:13.5px;padding:5px 0}
.rrow .nm{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.track{height:6px;background:var(--s2);border-radius:3px;position:relative}.track i{position:absolute;left:0;top:0;bottom:0;border-radius:3px;background:var(--accent)}
.rrow .v{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink2)}.rrow.none .nm{color:var(--ink2)}.rrow.none .gap{grid-column:2/4;color:var(--ink3);font-size:12.5px}
/* plan */
.duo{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-top:40px}
.duo .card .big{margin:6px 0 10px}
.load{margin-top:28px}.lrow{display:grid;grid-template-columns:190px 1fr auto;gap:14px;align-items:center;padding:9px 0;border-top:1px solid var(--line);font-size:14px}
.pips{display:flex;gap:5px}.pip{width:22px;height:8px;border-radius:2px;border:1px solid #2c2c33}.pip.on{background:var(--accent);border-color:var(--accent)}
.naive{font-size:12.5px;color:var(--ink2)}.naive b{color:var(--crit);font-weight:600}
table{border-collapse:collapse;width:100%%;font-size:13.5px;margin-top:14px}th,td{text-align:left;padding:8px 10px;border-top:1px solid var(--line);vertical-align:top}
th{color:var(--ink3);font-weight:500;font-size:12px;letter-spacing:.06em;text-transform:uppercase}td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
/* proof */
.grid4{display:grid;grid-template-columns:repeat(4,1fr);gap:18px;margin-top:40px}
.grid4 .card .big{margin:10px 0 8px}.vs{font-size:13.5px;color:var(--ink2)}.vs b{color:var(--ink)}
.next{display:grid;grid-template-columns:repeat(4,1fr);gap:0;margin-top:40px;border-top:1px solid var(--line)}
.next div{padding:22px 22px 0 0;color:var(--ink2);font-size:14.5px}.next b{display:block;color:var(--ink);font-size:15.5px;margin-bottom:4px;font-weight:560}
.next .n{font-size:12px;color:var(--accent);letter-spacing:.12em;margin-bottom:10px}
footer{border-top:1px solid var(--line);padding:34px 0 60px;color:var(--ink3);font-size:13px}
.back{display:inline-block;margin:36px 0 0;color:var(--ink2);font-size:14px}
@media(max-width:900px){.stats,.grid4,.next{grid-template-columns:1fr 1fr}.cols3{grid-template-columns:1fr}.arrow{display:none}.ex.on{grid-template-columns:1fr}.ex>div+div{border-left:0;border-top:1px solid var(--line)}.reach,.duo{grid-template-columns:1fr}section{padding:72px 0}}
""" % ";".join(f"--r{i}:{c}" for i, c in enumerate(DARK))

HERO_JS = """
(function(){
const D=JSON.parse(document.getElementById('net').textContent),cv=document.getElementById('sky'),cx=cv.getContext('2d'),tip=document.getElementById('tip');
const still=matchMedia('(prefers-reduced-motion: reduce)').matches;let W=0,H=0,P=[],mouse=null,t0=performance.now();
function fit(){const r=cv.getBoundingClientRect(),d=Math.min(devicePixelRatio||1,2);W=r.width;H=r.height;cv.width=W*d;cv.height=H*d;cx.setTransform(d,0,0,d,0,0);
 const wide=W>900,x0=wide?W*.47:30,x1=W-(wide?50:30),top=wide?50:40,bot=wide?60:H*.45;P=D.nodes.map(n=>[x0+n.x*(x1-x0),top+n.y*(H-top-bot)]);}
function rgba(h,a){const v=parseInt(h.slice(1),16);return `rgba(${v>>16},${v>>8&255},${v&255},${a})`}
function draw(now){const t=(now-t0)/1000;cx.clearRect(0,0,W,H);
 const ri=D.routes.length?Math.floor(t/5)%D.routes.length:-1,R=ri<0?[]:D.routes[ri],ph=(t%5)/5,on=new Set(R);
 cx.lineCap='round';
 for(const [a,b,w] of D.edges){cx.strokeStyle=`rgba(140,175,230,${.035+.22*w})`;cx.lineWidth=.4+1.3*w;cx.beginPath();cx.moveTo(P[a][0],P[a][1]);cx.lineTo(P[b][0],P[b][1]);cx.stroke();}
 if(R.length>1){const fade=Math.min(1,ph*6,(1-ph)*6);cx.save();cx.shadowColor='#9cc8ff';cx.shadowBlur=18;cx.strokeStyle=`rgba(255,255,255,${.9*fade})`;cx.lineWidth=2;cx.beginPath();
  R.forEach((i,k)=>k?cx.lineTo(P[i][0],P[i][1]):cx.moveTo(P[i][0],P[i][1]));cx.stroke();
  const segs=R.length-1,u=Math.min(.999,ph*1.6)*segs,s=Math.floor(u),f=u-s;if(ph<.62){const A=P[R[s]],B=P[R[s+1]];cx.fillStyle='#fff';cx.beginPath();cx.arc(A[0]+(B[0]-A[0])*f,A[1]+(B[1]-A[1])*f,3.6,0,7);cx.fill();}
  cx.restore();}
 D.nodes.forEach((n,i)=>{const c=D.colors[n.r],tw=still?1:.78+.22*Math.sin(t*1.3+i*1.7),r=(1.6+Math.sqrt(n.d)*.75)*(on.has(i)?1.5:1);
  const g=cx.createRadialGradient(P[i][0],P[i][1],0,P[i][0],P[i][1],r*5);g.addColorStop(0,rgba(c,.34*tw));g.addColorStop(1,rgba(c,0));cx.fillStyle=g;cx.beginPath();cx.arc(P[i][0],P[i][1],r*5,0,7);cx.fill();
  cx.fillStyle=on.has(i)?'#fff':rgba(c,.95*tw);cx.beginPath();cx.arc(P[i][0],P[i][1],r,0,7);cx.fill();});
 if(R.length){const fade=Math.min(1,ph*6,(1-ph)*6);cx.font='500 13px Inter,ui-sans-serif,system-ui,sans-serif';cx.textBaseline='middle';
  R.forEach(i=>{const s=D.nodes[i].l,x=P[i][0]+12,y=P[i][1]-12,w=cx.measureText(s).width;cx.fillStyle=`rgba(0,0,0,${.72*fade})`;cx.beginPath();cx.roundRect(x-7,y-11,w+14,22,11);cx.fill();cx.fillStyle=`rgba(255,255,255,${fade})`;cx.fillText(s,x,y);});}
 if(!still)requestAnimationFrame(draw);}
function hover(e){const r=cv.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;let best=-1,bd=18*18;P.forEach((p,i)=>{const d=(p[0]-x)**2+(p[1]-y)**2;if(d<bd){bd=d;best=i}});
 if(best<0){tip.style.display='none';return}const n=D.nodes[best];tip.innerHTML=n.l+'<small>'+n.s+'</small>';tip.style.display='block';tip.style.left=Math.min(innerWidth-270,e.clientX+14)+'px';tip.style.top=(e.clientY+14)+'px';}
addEventListener('resize',()=>{fit();if(still)draw(performance.now())});cv.addEventListener('mousemove',hover);cv.addEventListener('mouseleave',()=>tip.style.display='none');
fit();requestAnimationFrame(draw);
document.querySelectorAll('.tab').forEach(b=>b.addEventListener('click',()=>{document.querySelectorAll('.tab').forEach(x=>x.setAttribute('aria-selected',x===b));document.querySelectorAll('.ex').forEach(x=>x.classList.toggle('on',x.id===b.dataset.t));}));
})();
"""


def page(title: str, body: str, script: str = "") -> str:
    return (
        f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<meta name='color-scheme' content='dark'><title>{esc(title)}</title><style>{CSS}</style></head><body>{body}{script}</body></html>"
    )


def is_invented(net: Network) -> bool:
    return "fixtures" in str(net.ds.path).replace("\\", "/")


def initials(net: Network, pid: str, n: Namer) -> str:
    if n.redact:
        return pid[-3:]
    parts = net.ds.name(pid).split()
    return (parts[0][0] + parts[-1][0]).upper() if parts else "?"


def role_index(net: Network, pid: str) -> int:
    role = net.ds.role(pid)
    return ROLE_ORDER.index(role if role in ROLE_ORDER else "other")


def hop_plain(net: Network, asker: str, helper: str, n: Namer) -> tuple[str, str]:
    """(plain-language reason, source record) for one hop."""
    w = net.hop_basis(asker, helper)
    e = net.evidence(asker, helper)
    top = max(e.used, key=lambda i: i.score) if e and e.used else None
    record = ""
    words = "no recorded evidence"
    if top:
        l = top.link
        words = HOP_WORDS.get(l.link_type, l.link_type)
        if l.last_year and l.link_type != "linkedin":
            words += f", {l.last_year}"
        proof = n(l.proof) if l.link_type == "cofounder" else l.proof
        record = f"{l.source} · {proof}" + (f" · +{len(e.used) - 1} more" if len(e.used) > 1 else "")
    if w and w.basis.startswith("rating"):
        answer = w.basis.split(":")[1].split("(")[0].strip()
        words = f"their own answer: “{answer}”" + (f" · {words}" if top else "")
    return words, record


def chain_html(net: Network, r: Route, n: Namer) -> str:
    out = ["<div class='chain'>"]
    for i, pid in enumerate(r.nodes):
        org = n.org_of(pid)
        label = "startup founder" if i == 0 else "target" if i == len(r.nodes) - 1 else "connector"
        sub = f"{net.ds.role(pid)}{' · ' + org if org else ''} · {label}"
        out.append(
            f"<div class='node'><div class='av' style='--c:var(--r{role_index(net, pid)})'>{esc(initials(net, pid, n))}</div>"
            f"<div><div class='nm'>{esc(n(pid))}</div><div class='rl'>{esc(sub)}</div></div></div>"
        )
        if i < len(r.nodes) - 1:
            words, record = hop_plain(net, pid, r.nodes[i + 1], n)
            out.append(f"<div class='hop'><span class='w'>{pct(r.hops[i])}</span>{esc(words)}<span class='mono'>{esc(record)}</span></div>")
    out.append("</div>")
    return "".join(out)


def reasons(s: Suggestion) -> list[str]:
    if s.candidate.fit_source != "rule":
        return [s.candidate.rationale]
    out = []
    for part in s.candidate.rationale.split(";"):
        part = part.strip()
        if part.startswith("offers "):
            out.append("Offers " + part[7:])
        elif part.startswith("sectors "):
            out.append("Works in " + part[8:])
        elif part.startswith("invests/serves at "):
            out.append("Active at " + part[18:].replace("_", " ") + " stage")
        elif part.startswith("description mentions "):
            out.append("Their description mentions " + part[21:])
    return out[:4]


def example_html(net: Network, s: Suggestion, n: Namer, idx: int, on: bool, screened: tuple[int, int], brief: str | None = None) -> str:
    ask, r = s.ask, s.routes[0]
    startup = net.ds.orgs.get(ask.startup_id)
    sectors = ", ".join(startup.sectors) if startup else ""
    target_kind = net.ds.orgs[s.candidate.candidate_id].kind if s.candidate.candidate_id in net.ds.orgs else net.ds.role(s.candidate.candidate_id)
    src = "AI inference · not yet verified" if s.candidate.fit_source != "rule" else "rule-based estimate"
    alts = ""
    if len(s.routes) > 1:
        alts = "<div><b style='color:var(--ink)'>Backup routes</b><br>" + "<br>".join(
            " → ".join(esc(n(x)) for x in a.nodes) + f" · {pct(a.reach)}" for a in s.routes[1:]
        ) + "</div>"
    connector = n(r.connectors[0]) if r.connectors else n(r.nodes[0])
    return (
        f"<div class='ex{' on' if on else ''}' id='ex{idx}'>"
        f"<div class='gives'><div class='step in'><b>01</b> The startup gives</div><div class='who'>{esc(n(ask.startup_id))}{' · ' + esc(sectors) if sectors and not n.redact else ''}</div>"
        f"<p class='quote'>“{esc(ask.description)}”</p><span class='chip'>need: {esc(ask.category)}</span></div>"
        f"<div><div class='step'><b>02</b> The engine finds who can help</div><h3>{esc(n(s.candidate.candidate_id))}</h3><div class='who'>{esc(target_kind)}</div>"
        f"<div class='big' style='margin-top:18px'>{pct(s.candidate.fit)}<small>fit</small></div>"
        f"<ul class='reasons'>{''.join(f'<li>{esc(x)}</li>' for x in reasons(s))}</ul>"
        f"<span class='chip'>{esc(src)}</span> <span class='chip'>{screened[0]} offers screened · {screened[1]} matched</span></div>"
        f"<div><div class='step'><b>03</b> The engine finds the warm route</div><div class='big'>{pct(s.reach)}<small>estimated chance this route works</small></div>"
        f"<div style='height:18px'></div>{chain_html(net, r, n)}</div>"
        f"<div class='sub'>{alts}<details><summary>Draft note to {esc(connector)} (a person sends it; nothing is automatic)</summary><div class='draft'>{esc(draft_request(net, s, r, n))}</div></details>"
        f"{f'<div><a href={chr(34)}{esc(brief)}{chr(34)}>Full brief →</a></div>' if brief else ''}</div></div>"
    )


def hero_data(net: Network, n: Namer, routes: list[Route]) -> dict:
    und = nx.Graph()
    und.add_nodes_from(sorted(net.G.nodes))
    for u, v, d in net.G.edges(data=True):
        und.add_edge(u, v, weight=max(d["weight"], und[u][v]["weight"] if und.has_edge(u, v) else 0))
    ids = sorted(und.nodes)
    # Lay out the main connected network on its own; people with no links yet (or in tiny
    # separate groups) become faint background stars, so they cannot squash the picture.
    comps = sorted(nx.connected_components(und), key=lambda c: (-len(c), min(c)))
    main = und.subgraph(comps[0]) if comps else und
    core = nx.kamada_kawai_layout(main, weight=None) if main.number_of_nodes() > 2 else nx.spring_layout(main, seed=5)
    core = nx.spring_layout(main, pos=core, weight="weight", seed=5, k=1.5 / math.sqrt(max(1, main.number_of_nodes())), iterations=40)
    cx_, cy_ = [p[0] for p in core.values()], [p[1] for p in core.values()]
    rng = __import__("random").Random(5)
    pos = {}
    for pid in ids:
        if pid in core:
            pos[pid] = (0.04 + 0.92 * (core[pid][0] - min(cx_)) / ((max(cx_) - min(cx_)) or 1), 0.04 + 0.92 * (core[pid][1] - min(cy_)) / ((max(cy_) - min(cy_)) or 1))
        else:
            pos[pid] = (rng.random(), rng.random())
    xs, ys = [0.0, 1.0], [0.0, 1.0]
    nx_ = lambda v, lo, hi: (v - lo) / ((hi - lo) or 1)
    index = {pid: i for i, pid in enumerate(ids)}
    nodes = []
    for pid in ids:
        org = n.org_of(pid)
        nodes.append({
            "x": round(nx_(pos[pid][0], min(xs), max(xs)), 4), "y": round(nx_(pos[pid][1], min(ys), max(ys)), 4),
            "r": role_index(net, pid), "d": und.degree(pid), "l": n(pid),
            "s": f"{net.ds.role(pid)}{' · ' + org if org else ''} · {und.degree(pid)} links",
        })
    edges = [[index[u], index[v], round(d["weight"], 3)] for u, v, d in und.edges(data=True)]
    return {"nodes": nodes, "edges": edges, "colors": DARK, "routes": [[index[x] for x in r.nodes] for r in routes]}


def plan_rows(net: Network, plan: Plan, n: Namer) -> str:
    rows = []
    for o in sorted(plan.chosen, key=lambda o: (o.ask_id, -o.value)):
        ask = net.ds.asks[o.ask_id]
        rows.append(
            f"<tr><td>{esc(n(ask.startup_id))}</td><td>{esc(ask.category)}</td><td>{esc(n(o.candidate_id))}</td>"
            f"<td>{esc(' → '.join(n(x) for x in o.route.nodes))}</td><td class='num'>{pct(o.fit)}</td><td class='num'>{pct(o.route.reach)}</td></tr>"
        )
    return "<table><tr><th>Startup</th><th>Need</th><th>Introduce to</th><th>Route</th><th class='num'>Fit</th><th class='num'>Chance</th></tr>" + "".join(rows) + "</table>"


def summary_html(net: Network, plans: tuple[Plan, Plan, Plan], validation=None, redact: bool = False, brief_links: dict | None = None) -> str:
    n = Namer(net, redact)
    ds = net.ds
    best, fcfs, free = plans
    reach = reach_table(net)
    reached = [r for r in reach if r.value >= 0.05]
    sources = Counter(l.source for l in ds.links)

    # examples: one per startup, the best suggestion that goes through a connector
    picks: dict[str, tuple[Suggestion, tuple[int, int]]] = {}
    for aid in sorted(ds.asks):
        reachable, unreachable = rank_ask(net, ds.asks[aid])
        via = [s for s in reachable if s.routes[0].connectors and s.candidate.candidate_id in ds.orgs]
        if via:
            s = via[0]
            cur = picks.get(s.ask.startup_id)
            if cur is None or s.value > cur[0].value:
                picks[s.ask.startup_id] = (s, (len(ds.offers), len(reachable) + len(unreachable)))
    examples = sorted(picks.values(), key=lambda p: -p[0].value)[:4]
    hero = hero_data(net, n, [s.routes[0] for s, _ in examples])

    invented = is_invented(net)
    b = []
    # --- hero
    b.append(
        "<section class='hero'><canvas id='sky' aria-label='The community drawn as a network: each point is a person, each line a piece of evidence'></canvas><div class='wrap'>"
        f"<div class='tag'><i></i>{'Pilot demo · invented data' if invented else 'Internal · pilot'}</div>"
        "<h1>Every introduction,<br>backed by evidence.</h1>"
        "<p class='lede'>Tell it what a startup needs. It finds who can help, and the people in your own community who can open the door, with the record behind every link.</p>"
        "<div class='stats'>"
        f"<div class='stat'><div class='v'>{len(ds.people)}</div><div class='l'>people in the community graph</div></div>"
        f"<div class='stat'><div class='v'>{len(ds.links)}</div><div class='l'>pieces of evidence from {len(sources)} sources</div></div>"
        f"<div class='stat'><div class='v'>{len(reached)}<small> of {len(reach)}</small></div><div class='l'>target organisations within three introductions</div></div>"
        f"<div class='stat'><div class='v'>{len(best.served)}<small> of {len(best.asks)}</small></div><div class='l'>open startup asks matched this month</div></div>"
        "</div><div class='legend'>"
        + "".join(f"<span><i class='dot' style='background:var(--r{i})'></i>{r}</span>" for i, r in enumerate(ROLE_ORDER))
        + "<span>line = evidence two people know each other · bright path = an introduction route</span></div></div></section><div id='tip'></div>"
    )
    # --- how
    src_rows = "".join(f"<li><b>{esc(SOURCE_WORDS.get(k, k))}</b><span>{v}</span></li>" for k, v in sources.most_common())
    b.append(
        "<section><div class='wrap'><p class='eyebrow'><b>01</b> · What it does</p><h2>You bring the need.<br>The engine brings the way in.</h2>"
        "<p class='lede'>A founder knows what they need next. What they rarely know is who in the community is two handshakes from the right person. That is the part this adds.</p>"
        "<div class='cols3'>"
        "<div class='card'><div class='step in'><b>In</b> You provide</div><h3>A need, in one sentence</h3><ul><li><b>The startup's ask</b></li><li><b>The community list</b></li><li><b>What partners offer</b></li></ul></div>"
        "<div class='arrow'>→</div>"
        f"<div class='card engine'><div class='step'><b>Engine</b> It adds</div><h3>Evidence, scored and connected</h3><ul>{src_rows}"
        "<li><b>Same person across sources?</b><span>checked, never guessed</span></li><li><b>Each link</b><span>scored, faded with age</span></li></ul></div>"
        "<div class='arrow'>→</div>"
        "<div class='card'><div class='step'><b>Out</b> You get</div><h3>A warm route, with proof</h3><ul><li><b>Who can help</b><span>ranked by fit</span></li><li><b>Who can introduce</b><span>and why</span></li><li><b>A draft note</b><span>a person sends it</span></li></ul></div>"
        "</div></div></section>"
    )
    # --- examples
    tabs = "".join(
        f"<button class='tab' role='tab' data-t='ex{i}' aria-selected='{'true' if i == 0 else 'false'}'>{esc(n(s.ask.startup_id))} · {esc(s.ask.category)}</button>"
        for i, (s, _) in enumerate(examples)
    )
    panels = "".join(example_html(net, s, n, i, i == 0, scr, (brief_links or {}).get(s.ask.ask_id)) for i, (s, scr) in enumerate(examples))
    b.append(
        "<section><div class='wrap'><p class='eyebrow'><b>02</b> · Examples</p><h2>One sentence in.<br>A warm introduction out.</h2>"
        "<p class='lede'>Left: the only thing the startup had to say. Middle and right: everything the engine worked out, each step traceable to a record.</p>"
        f"<div class='tabs' role='tablist'>{tabs}</div>{panels}</div></section>"
    )
    # --- reach
    rows = []
    for r in reach:
        if r.best:
            via = " → ".join(n(x) for x in r.best.nodes)
            rows.append(f"<div class='rrow' title='{esc(via)}'><span class='nm'>{esc(n(r.org_id))}</span><span class='track'><i style='width:{max(2, r.value * 100):.0f}%'></i></span><span class='v'>{pct(r.value)}</span></div>")
        else:
            rows.append(f"<div class='rrow none'><span class='nm'>{esc(n(r.org_id))}</span><span class='gap'>{'no contact on file yet' if not r.n_members else 'no route yet'}</span></div>")
    gaps = len(reach) - len(reached)
    b.append(
        "<section><div class='wrap'><p class='eyebrow'><b>03</b> · Reach</p>"
        f"<h2>{len(reached)} of {len(reach)} organisations startups want<br>are already within reach.</h2>"
        f"<p class='lede'>Strength of the best route from any startup into each investor, corporate and service provider. The {gaps} it cannot reach well are a to-do list: where to recruit the next mentor.</p>"
        f"<div class='reach'>{''.join(rows)}</div></div></section>"
    )
    # --- plan
    over = free.overloaded()
    people_loaded = sorted(set(best.load) | set(over), key=lambda p: -max(free.load.get(p, 0), best.load.get(p, 0)))[:8]
    lrows = []
    for p in people_loaded:
        cap = best.capacity.get(p, 0)
        used = best.load.get(p, 0)
        pips = "".join(f"<i class='pip{' on' if i < used else ''}'></i>" for i in range(max(cap, used)))
        naive = free.load.get(p, 0)
        note = f"<span class='naive'>naive plan: <b>{naive} requests</b> (over limit)</span>" if naive > cap else f"<span class='naive'>naive plan: {naive}</span>"
        lrows.append(f"<div class='lrow'><span>{esc(n(p))}</span><span class='pips' title='{used} of {cap} requests this month'>{pips}</span>{note}</div>")
    b.append(
        "<section><div class='wrap'><p class='eyebrow'><b>04</b> · Fairness</p><h2>Helpful to everyone,<br>or it stops working.</h2>"
        "<p class='lede'>The best-connected mentors would get every request. So all asks are matched together, within each person's monthly limit, and no partner is approached by five startups at once.</p>"
        "<div class='duo'>"
        f"<div class='card'><div class='step in'><b>Without</b> each startup takes its best route</div><div class='big'>{len(over)}<small>people over their limit</small></div><div class='vs'>The same few connectors asked again and again.</div></div>"
        f"<div class='card engine'><div class='step'><b>With</b> the engine's monthly plan</div><div class='big'>0<small>people over their limit</small></div><div class='vs'><b>{len(best.chosen)} introductions</b> planned, <b>{len(best.served)} of {len(best.asks)}</b> asks served.</div></div>"
        "</div>"
        f"<div class='load'><div class='mono' style='margin-bottom:8px'>REQUESTS THIS MONTH · FILLED = PLANNED · EMPTY = ROOM LEFT</div>{''.join(lrows)}</div>"
        f"<details style='margin-top:26px'><summary>See the full plan ({len(best.chosen)} introductions)</summary>{plan_rows(net, best, n)}</details>"
        "</div></section>"
    )
    # --- proof
    if validation is not None:
        i, t, r, c = validation.identity, validation.ties, validation.routes, validation.calibration
        lift = (r["engine_true"] / r["baseline_true"] - 1) if r["baseline_true"] else 0
        cal = (1 - c["error_after"] / c["error_before"]) if c["error_before"] else 0
        b.append(
            "<section><div class='wrap'><p class='eyebrow'><b>05</b> · Does it work?</p><h2>Tested against a world<br>where the truth is known.</h2>"
            "<p class='lede'>We generate a community whose real relationships we know, hide them behind messy records, and see what the engine recovers. This tests the method, not yet the real network.</p>"
            "<div class='grid4'>"
            f"<div class='card'><div class='step'>Matching people</div><div class='big'>{i['wrong']}</div><div class='vs'>wrong merges. Matching on names alone made <b>{i['baseline_wrong']}</b>.</div></div>"
            f"<div class='card'><div class='step'>Real ties vs weak ones</div><div class='big'>{t['auc_engine']:.2f}</div><div class='vs'>ranking accuracy (1.0 is perfect). Counting shared records: <b>{t['auc_count']:.2f}</b>.</div></div>"
            f"<div class='card'><div class='step'>Route quality</div><div class='big'>+{pct(lift)}</div><div class='vs'>higher true success than the shortest route.</div></div>"
            f"<div class='card'><div class='step'>Learning from feedback</div><div class='big'>−{pct(cal)}</div><div class='vs'>scoring error after {c['labels']} quick ratings from people.</div></div>"
            "</div></div></section>"
        )
    # --- next
    b.append(
        "<section><div class='wrap'><p class='eyebrow'><b>06</b> · Next</p><h2>What the real pilot needs.</h2>"
        "<div class='next'>"
        "<div><div class='n'>01</div><b>A starting list</b>Two or three willing startups, their founders, faculty leads and mentors.</div>"
        "<div><div class='n'>02</div><b>Approval</b>Before any internal records or opt-in LinkedIn exports are used.</div>"
        "<div><div class='n'>03</div><b>Thirty ratings</b>“Would you introduce this person?” Five minutes each, to calibrate.</div>"
        "<div><div class='n'>04</div><b>An introductions log</b>What was asked, what happened. The only real test.</div>"
        "</div></div></section>"
    )
    b.append(footer(net))
    script = f"<script id='net' type='application/json'>{json.dumps(hero).replace('</', '<\\/')}</script><script>{HERO_JS}</script>"
    return page("Connection engine", "".join(b), script)


def footer(net: Network) -> str:
    note = "Every person, company and record on this page is invented. " if is_invented(net) else ""
    return (
        f"<footer><div class='wrap'>{note}Scores are estimates until checked against real introductions. The engine suggests; people decide, and nothing is ever sent automatically."
        f"<br><span class='mono'>generated {dt.date.today().isoformat()} · config {net.cfg.fingerprint()} · scoring year {net.cfg.year}</span></div></footer>"
    )


def brief_html(net: Network, ask_id: str, redact: bool = False) -> str:
    n = Namer(net, redact)
    ask = net.ds.asks[ask_id]
    reachable, unreachable = rank_ask(net, ask)
    scr = (len(net.ds.offers), len(reachable) + len(unreachable))
    b = [
        "<div class='wrap'><a class='back' href='../index.html'>← Back to overview</a>"
        f"<p class='eyebrow' style='margin-top:40px'><b>Brief</b> · {esc(ask.ask_id)} · {esc(ask.date)}</p>"
        f"<h2>{esc(n(ask.startup_id))}</h2><p class='lede'>“{esc(ask.description)}”</p>"
        f"<p class='who' style='margin-top:18px'>{scr[0]} offers screened · {scr[1]} matched · {len(reachable)} reachable through the community</p><div style='height:26px'></div>"
    ]
    for i, s in enumerate(reachable):
        b.append(example_html(net, s, n, i, True, scr) + "<div style='height:18px'></div>")
    if not reachable:
        b.append("<p class='lede'>No match is reachable within three introductions yet.</p>")
    if unreachable:
        rows = "".join(
            f"<tr><td>{esc(n(s.candidate.candidate_id))}</td><td class='num'>{pct(s.candidate.fit)}</td><td>{esc('; '.join(reasons(s)))}</td><td>{'no contact on file' if not s.n_contacts else 'no route yet'}</td></tr>"
            for s in sorted(unreachable, key=lambda s: -s.candidate.fit)
        )
        b.append(f"<h3 style='margin-top:40px'>Good fits the community cannot reach yet</h3><p class='who'>Cold-outreach candidates, and gaps worth closing.</p><table><tr><th>Candidate</th><th class='num'>Fit</th><th>Why</th><th>Status</th></tr>{rows}</table>")
    b.append("<div style='height:70px'></div></div>" + footer(net))
    return page(f"Brief {ask.ask_id}", "".join(b))
