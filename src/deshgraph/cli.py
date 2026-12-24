"""deshgraph command line.

Data directory: --data, else $DESHGRAPH_DATA, else the invented demo (data/fixtures/demo).
Real data belongs in data/private/ (git-ignored): run with --data data/private.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from .config import DEFAULT_CONFIG, REPO_ROOT, load_config
from .store import load_dataset

DEMO_DATA = REPO_ROOT / "data" / "fixtures" / "demo"
SHOWCASE_DATA = REPO_ROOT / "data" / "fixtures" / "showcase"


def _data_dir(args) -> Path:
    return Path(args.data or os.environ.get("DESHGRAPH_DATA") or DEMO_DATA)


def _guard_fixtures(path: Path, args) -> None:
    """Commands that write must not modify the committed demo data by accident."""
    if path.resolve() == DEMO_DATA.resolve() and not getattr(args, "allow_fixtures", False):
        sys.exit("This command writes to the data directory, and --data points at the committed demo fixtures.\n"
                 "Copy them first (e.g. to data/private/demo) and pass --data, or add --allow-fixtures.")


def _net(args):
    from .graph import Network

    cfg = load_config(args.config)
    ds = load_dataset(_data_dir(args))
    return Network.build(ds, cfg)


def _namer(net, args):
    from .report import Namer

    return Namer(net, args.redact)


def _id(net, token: str) -> str:
    """Accept an ID or an exact (case-insensitive) name."""
    ds = net.ds
    if token in ds.people or token in ds.orgs or token in ds.asks:
        return ds.resolve_id(token)
    hits = [pid for pid, p in ds.people.items() if p.full_name.lower() == token.lower()]
    hits += [oid for oid, o in ds.orgs.items() if o.name.lower() == token.lower()]
    if len(hits) == 1:
        return hits[0]
    sys.exit(f"unknown or ambiguous: {token!r}" + (f" (matches {', '.join(hits)})" if hits else ""))


# ---------------------------------------------------------------------------


def cmd_validate(args):
    from .graph import Network

    cfg = load_config(args.config)
    ds = load_dataset(_data_dir(args))
    problems = []
    for l in ds.links:
        for p in l.pair:
            if p not in ds.people:
                problems.append(f"links.csv: {p} is not in people.csv ({l.proof})")
        if l.link_type not in cfg.evidence:
            problems.append(f"links.csv: unknown link type {l.link_type!r} ({l.proof})")
        if l.link_type == "cofounder" and l.proof not in ds.orgs:
            problems.append(f"links.csv: cofounder proof {l.proof!r} should be an org_id in orgs.csv")
    for a in ds.affiliations:
        if a.person_id not in ds.people:
            problems.append(f"affiliations.csv: unknown person {a.person_id}")
        if a.org_id not in ds.orgs:
            problems.append(f"affiliations.csv: unknown org {a.org_id}")
    for r in ds.ratings:
        if r.rating not in cfg.ratings:
            problems.append(f"ratings.csv: unknown rating {r.rating!r}")
        for p in (r.rater, r.contact):
            if p not in ds.people:
                problems.append(f"ratings.csv: unknown person {p}")
    for a in ds.asks.values():
        if ds.orgs.get(a.startup_id) is None or ds.orgs[a.startup_id].kind != "startup":
            problems.append(f"asks.csv: {a.ask_id} startup {a.startup_id} is not a startup in orgs.csv")
        elif not ds.founders(a.startup_id):
            problems.append(f"asks.csv: {a.ask_id}: {a.startup_id} has no current founders in affiliations.csv")
    for o in ds.offers:
        if o.provider_id not in ds.people and o.provider_id not in ds.orgs:
            problems.append(f"offers.csv: unknown provider {o.provider_id}")
    for p in ds.people.values():
        if p.role not in ("founder", "faculty", "catalyst", "investor", "corporate", "provider", "other"):
            problems.append(f"people.csv: {p.person_id} has unknown role {p.role!r}")
    net = Network.build(ds, cfg)
    print(f"{len(ds.people)} people, {len(ds.orgs)} organisations, {len(ds.links)} evidence rows, "
          f"{net.G.number_of_edges()} directed links above {cfg.graph.min_weight}; config {cfg.fingerprint()}")
    if problems:
        print(f"{len(problems)} problem(s):")
        print("\n".join("  " + p for p in problems))
        return 1
    print("No problems found.")
    return 0


def cmd_path(args):
    from .graph import best_paths
    from .report import path_text

    net = _net(args)
    a, b = _id(net, args.start), _id(net, args.target)
    print(path_text(net, best_paths(net, a, b, k=args.k, max_links=args.max_hops), _namer(net, args)))


def cmd_why(args):
    from .report import why_text

    net = _net(args)
    print(why_text(net, _id(net, args.a), _id(net, args.b), _namer(net, args)))


def cmd_route(args):
    from .report import path_text

    net = _net(args)
    s, o = _id(net, args.startup), _id(net, args.org)
    targets = net.org_targets(o) if o in net.ds.orgs else {o}
    print(path_text(net, net.routes(net.startup_sources(s), targets, k=args.k), _namer(net, args)))


def cmd_match(args):
    from .rank import rank_ask

    net = _net(args)
    n = _namer(net, args)
    for aid in args.asks or sorted(net.ds.asks):
        ask = net.ds.asks[_id(net, aid)]
        reachable, unreachable = rank_ask(net, ask)
        print(f"{ask.ask_id}  {n(ask.startup_id)}: {ask.description}")
        for s in reachable:
            r = s.routes[0]
            print(f"   {s.value:.2f}  {n(s.candidate.candidate_id):<28} fit {s.candidate.fit:.2f} ({s.candidate.fit_source})  reach {s.reach:.2f}  via {' -> '.join(n(x) for x in r.nodes)}")
        for s in unreachable:
            print(f"   ----  {n(s.candidate.candidate_id):<28} fit {s.candidate.fit:.2f}  unreachable ({'no contacts on file' if not s.n_contacts else 'no route'})")
        print()


def cmd_plan(args):
    from .allocate import monthly_plan

    net = _net(args)
    n = _namer(net, args)
    month = args.month or dt.date.today().strftime("%Y-%m")
    best, fcfs, free = monthly_plan(net, month)
    print(f"Plan for {month}: {len(best.chosen)} introductions, {len(best.served)} of {len(best.asks)} asks served, value {best.value:.2f}")
    for o in sorted(best.chosen, key=lambda o: (o.ask_id, -o.value)):
        via = " -> ".join(n(x) for x in o.route.nodes)
        print(f"   {o.ask_id}  {n(o.candidate_id):<28} value {o.value:.2f}  {via}")
    print(f"\nFirst-come within limits: {len(fcfs.served)} asks served, value {fcfs.value:.2f}")
    over = free.overloaded()
    print("Without limits: " + (", ".join(f"{n(p)} gets {a} (limit {c})" for p, (a, c) in over.items()) or "nobody overloaded"))


def cmd_connectors(args):
    from .graph import connector_table

    net = _net(args)
    n = _namer(net, args)
    print(f"{'person':<24}{'role':<11}{'brokerage':>10}{'routes':>8}{'betweenness':>13}")
    for c in connector_table(net)[: args.top]:
        print(f"{n(c.person_id):<24}{net.ds.role(c.person_id):<11}{c.brokerage:>10.2f}{c.routes:>8}{c.betweenness:>13.3f}")


def cmd_gaps(args):
    from .graph import reach_table

    net = _net(args)
    n = _namer(net, args)
    for r in reach_table(net):
        if r.best:
            print(f"   {r.value:.2f}  {n(r.org_id):<30} best from {n(r.from_startup)} via {' -> '.join(n(x) for x in r.best.nodes)}")
        else:
            print(f"   ----  {n(r.org_id):<30} {'no contacts on file: find one' if not r.n_members else 'contacts on file but no route: recruit a connector'}")
    # who might close a gap: community members who used to work at an unreachable organisation
    unreachable = {r.org_id for r in reach_table(net) if not r.best}
    hints = [(a.person_id, a.org_id) for a in net.ds.affiliations if a.org_id in unreachable and not a.current]
    for pid, oid in hints:
        print(f"   hint: {n(pid)} used to work at {n(oid)}; ask them for a contact or a LinkedIn rating")


def cmd_brief(args):
    from .site import brief_html

    net = _net(args)
    aid = _id(net, args.ask)
    out = Path(args.out or f"out/brief_{aid}.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(brief_html(net, aid, args.redact), encoding="utf-8")
    print(f"Wrote {out}")


def cmd_demo(args):
    from .allocate import monthly_plan
    from .graph import export_graphml
    from .site import brief_html, summary_html

    if not args.data and not os.environ.get("DESHGRAPH_DATA") and SHOWCASE_DATA.exists():
        args.data = str(SHOWCASE_DATA)  # the larger invented community
    net = _net(args)
    out = Path(args.out)
    (out / "briefs").mkdir(parents=True, exist_ok=True)
    links = {}
    for aid in sorted(net.ds.asks):
        (out / "briefs" / f"{aid}.html").write_text(brief_html(net, aid, args.redact), encoding="utf-8")
        links[aid] = f"briefs/{aid}.html"
    validation = None
    if not args.no_validation:
        from .evaluate import evaluate
        from .simulate import simulate

        validation = evaluate(simulate(7), net.cfg)
    month = args.month or dt.date.today().strftime("%Y-%m")
    (out / "index.html").write_text(summary_html(net, monthly_plan(net, month), validation, args.redact, links), encoding="utf-8")
    export_graphml(net, out / "network.graphml", redact=args.redact)
    print(f"Wrote {out / 'index.html'}, {len(links)} briefs, and network.graphml (open in Gephi)")


def cmd_showcase(args):
    from .showcase import build

    print(build(DEMO_DATA, SHOWCASE_DATA, seed=args.seed), f"-> {SHOWCASE_DATA}")


def cmd_export(args):
    from .graph import export_graphml

    net = _net(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    export_graphml(net, out, redact=args.redact)
    print(f"Wrote {out}")


def cmd_resolve(args):
    from .ledger import apply_resolution
    from .match import resolve

    path = _data_dir(args)
    ds = load_dataset(path)
    res = resolve(ds)
    for k, v in res.summary().items():
        print(f"   {k}: {v}")
    for s in res.suggestions[:20]:
        print(f"   review: {s.left} ({s.left_name}) = {s.right} ({s.right_name})? {s.reason}")
    if not args.write:
        print("\nPreview only. Run with --write to save new people, regenerated links and review_queue.csv.")
        return
    _guard_fixtures(path, args)
    for k, v in apply_resolution(path, res, ds.items).items():
        print(f"   {k}: {v}")
    print(f"Answer the questions in {path / 'review_queue.csv'} (yes/no), then run `deshgraph review apply`.")


def cmd_review(args):
    from .ledger import apply_review

    path = _data_dir(args)
    _guard_fixtures(path, args)
    print(apply_review(path))


def cmd_forget(args):
    from .ledger import forget

    path = _data_dir(args)
    _guard_fixtures(path, args)
    if not args.yes:
        sys.exit(f"This deletes {args.person} and every record about them from {path}. Re-run with --yes to confirm.")
    for k, v in forget(path, args.person).items():
        print(f"   removed {k}: {v}")


def cmd_calibrate(args):
    from . import calibrate as C

    cfg = load_config(args.config)
    path = _data_dir(args)
    ds = load_dataset(path)
    if args.action == "plan":
        reqs = C.plan(ds, cfg, n=args.n)
        out = Path(args.out or path / "rating_requests.csv")
        import csv

        with open(out, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["rater", "contact", "rater_name", "contact_name", "kind", "evidence_type", "current_weight", "rating"])
            for r in reqs:
                w.writerow([r.rater, r.contact, "" if args.redact else ds.name(r.rater), "" if args.redact else ds.name(r.contact), r.kind, r.dominant, f"{r.weight:.2f}", ""])
        print(f"Wrote {len(reqs)} rating questions to {out}, spread over {len({r.dominant for r in reqs})} evidence types.")
        return
    cal = C.calibrate(C.labels_from(ds, cfg), cfg)
    print(f"{cal.n_labels} usable ratings; re-fitted: {', '.join(cal.free) or 'nothing'}")
    print(f"held-out Brier {cal.cv_brier_before:.4f} -> {cal.cv_brier_after:.4f}; AUC {cal.cv_auc_before:.3f} -> {cal.cv_auc_after:.3f}")
    for p in cal.free:
        print(f"   {p:<14} {cal.before[p]:.3f} -> {cal.after[p]:.3f}")
    for note in cal.notes:
        print("   note: " + note)
    if cal.free:
        out = C.write_config(cal, Path(args.out or path / "scoring.proposed.yaml"))
        print(f"{'RECOMMENDED' if cal.recommended else 'Not recommended'}; proposed config written to {out} (scoring.yaml unchanged)")


def cmd_simulate(args):
    from .simulate import simulate, write_world

    out = write_world(simulate(args.seed), args.out)
    print(f"Wrote a simulated community (seed {args.seed}) to {out}. Try: deshgraph --data {out} connectors")


def cmd_evaluate(args):
    from .evaluate import evaluate
    from .simulate import simulate

    print("\n".join(evaluate(simulate(args.seed), load_config(args.config)).lines()))


def cmd_openalex(args):
    from dataclasses import replace

    from .ledger import add_source_records
    from .sources import openalex
    from .store import read_table, write_table

    path = _data_dir(args)
    http = openalex.client(path)
    if args.action == "find":
        for c in openalex.search_authors(" ".join(args.rest), http):
            print(f"   {c['id']}  {c['name']}  | {', '.join(c['institutions']) or 'no institution'} | {c['works_count']} works | {', '.join(c['topics'])}")
        print("Confirm one by affiliation and field, then: deshgraph openalex link PERSON_ID AUTHOR_ID")
        return
    _guard_fixtures(path, args)
    if args.action == "link":
        pid, aid = args.rest
        people = read_table(path, "people")
        people = [replace(p, openalex_ids=tuple(dict.fromkeys(p.openalex_ids + (aid,)))) if p.person_id == pid else p for p in people]
        write_table(path, "people", people)
        print(f"Saved OpenAlex {aid} on {pid}")
        return
    ds = load_dataset(path)
    total = {}
    for p in ds.people.values():
        for aid in p.openalex_ids:
            mentions, items, stats = openalex.works_to_records(openalex.iter_works(aid, http))
            add_source_records(path, mentions, items)
            for k, v in stats.items():
                total[k] = total.get(k, 0) + v
    print(f"{total}; cache hits {http.hits}, network calls {http.misses}. Next: deshgraph resolve --write")


def cmd_formd(args):
    from .ledger import add_source_records
    from .sources import formd

    path = _data_dir(args)
    ds = load_dataset(path)
    if args.action == "status":
        for oid, s in formd.status(ds, path).items():
            print(f"   {oid}  {ds.name(oid):<30} {s}")
        return
    _guard_fixtures(path, args)
    keys = set(formd.startup_keys(ds))
    filings = [f for z in args.zips for f in formd.read_quarter(z, keys)]
    formd.merge_candidates(path, formd.candidates(ds, filings))
    mentions, items = formd.filings_to_records(ds, filings, formd.confirmed(path))
    add_source_records(path, mentions, items)
    print(f"{len(filings)} matching filing(s); {len(items)} confirmed and recorded. Review {path / formd.MATCHES_FILE}, then load again.")


def cmd_patents(args):
    from .ledger import add_source_records
    from .sources import patentsview

    path = _data_dir(args)
    _guard_fixtures(path, args)
    mentions, items, stats = patentsview.load(load_dataset(path), Path(args.inventors), Path(args.assignees), Path(args.patents))
    print({**stats, **add_source_records(path, mentions, items)})


def cmd_funding(args):
    from .funding import build

    try:
        r = build(args.file, args.out, pdf=not args.no_pdf)
    except ValueError as e:  # a rule was broken: unverified entry, no source, or already known to the company
        sys.exit(f"Brief refused: {e}")
    print(f"Wrote {r['html']} ({r['items']} suggestions, {r['partly']} only partly checked)")
    if r["pdf"]:
        print(f"Wrote {r['pdf']} ({r['pages']} pages)")
    elif not args.no_pdf:
        print("No Edge or Chrome found, so no PDF: open the HTML file and print it to PDF.")


def cmd_linkedin(args):
    from .ledger import add_source_records
    from .match import resolve
    from .sources import linkedin
    from .store import Rating, read_rows, read_table, today, write_table

    path = _data_dir(args)
    _guard_fixtures(path, args)
    ds = load_dataset(path)
    if args.action == "ratings":
        res = resolve(ds)
        new, skipped = linkedin.sheet_to_ratings(read_rows(Path(args.file)), res.assigned, set(load_config(args.config).ratings), today())
        write_table(path, "ratings", read_table(path, "ratings") + new)
        print(f"Added {len(new)} ratings ({skipped} skipped: unresolved contact or unknown rating)")
        return
    raw = Path(args.file)
    contacts = linkedin.parse_connections(raw.read_text(encoding="utf-8-sig"))
    mentions, items, sheet, stats = linkedin.import_contacts(ds, args.owner, contacts)
    add_source_records(path, mentions, items)
    sheet_path = linkedin.write_sheet(path / f"rating_sheet_{args.owner}.csv", sheet)
    print(stats)
    print(f"Rating sheet for {args.owner}: {sheet_path}")
    if args.delete_raw:
        raw.unlink()
        print(f"Deleted the raw export {raw}")
    else:
        print("Reminder: delete the raw export after import (or re-run with --delete-raw).")


# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="deshgraph", description="Evidence-weighted connection engine.")
    p.add_argument("--data", help="data directory (default: $DESHGRAPH_DATA or the invented demo)")
    p.add_argument("--config", default=str(DEFAULT_CONFIG), help="scoring config (default: config/scoring.yaml)")
    p.add_argument("--redact", action="store_true", help="show IDs instead of names")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(fn=fn)
        return sp

    add("validate", cmd_validate, "check the data directory for problems")
    sp = add("path", cmd_path, "best introduction routes from one person to another")
    sp.add_argument("start")
    sp.add_argument("target")
    sp.add_argument("--k", type=int, default=3)
    sp.add_argument("--max-hops", type=int, default=3)
    sp = add("why", cmd_why, "why the graph thinks two people know each other")
    sp.add_argument("a")
    sp.add_argument("b")
    sp = add("route", cmd_route, "routes from a startup into an organisation")
    sp.add_argument("startup")
    sp.add_argument("org")
    sp.add_argument("--k", type=int, default=3)
    sp = add("match", cmd_match, "ranked resources and routes for each open ask")
    sp.add_argument("asks", nargs="*")
    sp = add("plan", cmd_plan, "monthly introduction plan within connector limits")
    sp.add_argument("--month", help="YYYY-MM (default: this month)")
    sp = add("connectors", cmd_connectors, "strongest connectors in the community")
    sp.add_argument("--top", type=int, default=10)
    add("gaps", cmd_gaps, "target organisations the community cannot reach")
    sp = add("brief", cmd_brief, "HTML brief for one ask")
    sp.add_argument("ask")
    sp.add_argument("--out")
    sp = add("demo", cmd_demo, "one-page demo, briefs and GraphML")
    sp.add_argument("--out", default="out/demo")
    sp.add_argument("--month")
    sp.add_argument("--no-validation", action="store_true", help="skip the simulated-world check")
    sp = add("showcase", cmd_showcase, "rebuild the larger invented community used by the demo page")
    sp.add_argument("--seed", type=int, default=11)
    sp = add("export", cmd_export, "GraphML export for Gephi")
    sp.add_argument("--out", default="out/network.graphml")
    sp = add("resolve", cmd_resolve, "match source mentions to people (preview unless --write)")
    sp.add_argument("--write", action="store_true")
    sp.add_argument("--allow-fixtures", action="store_true")
    sp = add("review", cmd_review, "save answers from review_queue.csv")
    sp.add_argument("action", choices=["apply"])
    sp.add_argument("--allow-fixtures", action="store_true")
    sp = add("forget", cmd_forget, "delete a person and every record about them")
    sp.add_argument("person")
    sp.add_argument("--yes", action="store_true")
    sp.add_argument("--allow-fixtures", action="store_true")
    sp = add("calibrate", cmd_calibrate, "plan rating questions, or fit weights from ratings")
    sp.add_argument("action", choices=["plan", "fit"])
    sp.add_argument("--n", type=int, default=30)
    sp.add_argument("--out")
    sp = add("simulate", cmd_simulate, "write a simulated community with known truth")
    sp.add_argument("--seed", type=int, default=7)
    sp.add_argument("--out", default="out/simulated")
    sp = add("evaluate", cmd_evaluate, "score the engine against a simulated community")
    sp.add_argument("--seed", type=int, default=7)
    sp = add("openalex", cmd_openalex, "OpenAlex: find NAME | link PERSON AUTHOR | pull")
    sp.add_argument("action", choices=["find", "link", "pull"])
    sp.add_argument("rest", nargs="*")
    sp.add_argument("--allow-fixtures", action="store_true")
    sp = add("formd", cmd_formd, "SEC Form D: load ZIP... | status")
    sp.add_argument("action", choices=["load", "status"])
    sp.add_argument("zips", nargs="*")
    sp.add_argument("--allow-fixtures", action="store_true")
    sp = add("patents", cmd_patents, "PatentsView bulk files")
    sp.add_argument("--inventors", required=True)
    sp.add_argument("--assignees", required=True)
    sp.add_argument("--patents", required=True)
    sp.add_argument("--allow-fixtures", action="store_true")
    sp = add("funding", cmd_funding, "render a funding brief (YAML) to HTML and PDF, enforcing the source rules")
    sp.add_argument("file")
    sp.add_argument("--out")
    sp.add_argument("--no-pdf", action="store_true")
    sp = add("linkedin", cmd_linkedin, "LinkedIn: import FILE --owner P | ratings SHEET")
    sp.add_argument("action", choices=["import", "ratings"])
    sp.add_argument("file")
    sp.add_argument("--owner")
    sp.add_argument("--delete-raw", action="store_true")
    sp.add_argument("--allow-fixtures", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
