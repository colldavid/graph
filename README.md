# deshgraph

**Who can introduce a startup to the people it needs, and why.**

deshgraph combines public research, patent and fundraising records with a community's own
records into one weighted graph. Given a startup and what it needs (a manufacturer, a pilot
site, an investor), it ranks who could help, finds the warm route to each of them, and shows
the source record behind every link. It suggests; people decide. Nothing is ever sent to
anyone automatically.

> All data in this repository is **invented**. Real data goes in `data/private/`, which git ignores.
> Every weight is an **estimate** until checked against real introductions.

## Quick start

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows   (macOS/Linux: source .venv/bin/activate)
pip install -e ".[dev]"

deshgraph path P001 P014          # best introduction routes, with evidence
deshgraph demo                    # writes out/demo/index.html (uses the larger invented community)
pytest                            # 101 tests
```

`deshgraph path P001 P014` on the demo community:

```
Dana Ortiz --> Lee Novak (target)                    estimate 0.30
  1. Dana Ortiz -> Sam Reyes   0.60   mentoring, 2026 (DC-FIX-MENTOR-2026-01)
  2. Sam Reyes  -> Lee Novak   0.50   co-inventors, patent US-FIX-0201, 2026
```

## What it answers

| Question | Command |
|---|---|
| Who can introduce person A to person B, and through whom? | `deshgraph path A B` |
| Who can get startup X into organisation Y? | `deshgraph route X Y` |
| For each startup's ask: who could help, how well they fit, and the route to them | `deshgraph match` |
| This month's introductions, without overloading any connector | `deshgraph plan --month 2026-12` |
| Who are the strongest connectors? | `deshgraph connectors` |
| Which target organisations can the community not reach? | `deshgraph gaps` |
| Why does the graph think two people know each other? | `deshgraph why A B` |
| A brief for one ask, or the full demo page | `deshgraph brief A001`, `deshgraph demo` |
| A funding brief for one company, with every entry sourced and dated | `deshgraph funding brief.yaml` |
| Export for Gephi | `deshgraph export` |

Add `--redact` to any command to show IDs instead of names (safe to share or paste into a chat).
People and organisations can be given by ID or exact name.

## How it works

```
sources --> mentions --> resolve (+ your review answers) --> evidence --> score (+ ratings) --> directed graph
                                                                                   |
                       asks + offers --> fit x reach --> monthly allocation --> briefs, demo, Gephi
                                                    request log --> responsiveness, calibration
```

1. **Evidence.** Each co-authored paper, shared patent, Form D filing, mentoring assignment, grant, event or
   LinkedIn connection is one row in `links.csv`, with a proof (paper ID, patent number, filing number, record).
2. **Identity.** Sources produce *mentions* (a name plus context). A mention matches a person automatically
   only through a saved source ID or a saved review answer. A compatible name plus one agreeing fact makes a
   *suggestion* for you to answer yes or no in `review_queue.csv`. A wrong merge creates false connections, so
   nothing merges on name alone, and every merge can be undone by deleting one row.
3. **Scoring** (`config/scoring.yaml`). Each item scores by type, fades with a 5-year half-life, combines within
   a category, then across categories: `weight = 1 - product(1 - category)`. People's own ratings replace the
   calculated weight in one direction.
4. **Routes.** Edge `u -> v` means "u asks v"; its weight is v's willingness. Route strength is the product of
   hop weights, times each connector's track record from the request log. Routes are at most 3 hops, go into
   *organisations* (any current member), and the top routes share no connector, so each one is a real
   alternative.
5. **Matching.** `value = fit x reach`. Fit comes from an agent (`fit.csv`, labeled as AI inference) or a
   transparent rule over category, sector, stage and description. Good fits with no route are listed, not
   hidden.
6. **Allocation.** All open asks are matched together as a small integer program: serve as many asks as
   possible, then maximize value, within each connector's monthly limit and a cap per target organisation.
7. **Calibration.** `deshgraph calibrate plan` picks ~30 pairs to ask about (spread across evidence types).
   `deshgraph calibrate fit` re-estimates the scores from ratings, cross-validates against the current values,
   and writes a *proposed* config. It never overwrites `scoring.yaml`.

`deshgraph evaluate` tests all of this against a simulated community whose true relationships are known
(results in [BUILD_LOG.md](BUILD_LOG.md#6-calibration-and-a-simulated-world-with-ground-truth)).

## Data directory

One CSV per table. People edit the first group; importers fill the second.

| File | What it holds |
|---|---|
| `people.csv` | `person_id` (never reused), name, aliases, role, saved OpenAlex/PatentsView IDs, `is_seed`, optional `monthly_capacity` |
| `orgs.csv` | startups, labs, investors, corporates, providers: sectors, stage, status, state |
| `affiliations.csv` | who is (or was) at which organisation; `end_year` blank = current |
| `asks.csv`, `offers.csv`, `fit.csv` | what startups need, what others offer, agent-supplied fit |
| `ratings.csv` | people's own answers (`gladly`, `could_ask`, `barely_know`, `no`) |
| `request_log.csv` | introductions requested and what happened |
| `review_decisions.csv` | saved yes/no answers to identity questions |
| `links.csv` | the evidence ledger, one row per item per pair |
| `mentions.csv`, `items.csv` | raw records from importers, before identity resolution |
| `forgotten.csv` | hashes only, so deleted people are not re-imported |

Run `deshgraph validate` after editing anything.

## From the demo to real data

Everything up to here runs on invented data. These steps need real input:

1. **Starting list.** Put the pilot's startups, founders, faculty leads and Catalysts in
   `data/private/people.csv`, `orgs.csv` and `affiliations.csv` (copy the demo files for the format), then
   `deshgraph --data data/private validate`. Or `export DESHGRAPH_DATA=data/private`.
2. **OpenAlex** (no account needed; a free key in `OPENALEX_API_KEY` raises limits):
   `deshgraph openalex find "Name"`, confirm by affiliation, `deshgraph openalex link P003 A123...`, then
   `deshgraph openalex pull`. Responses are cached; `DESHGRAPH_OFFLINE=1` proves a rerun uses only the cache.
3. **Identity review.** `deshgraph resolve --write`, answer `review_queue.csv`, `deshgraph review apply`, repeat
   until the queue is empty. Rerunning creates no duplicates.
4. **Form D.** Download quarterly ZIPs from the SEC's Form D data sets page, then `deshgraph formd load *.zip`,
   answer `formd_matches.csv`, load again, and check `deshgraph formd status`.
5. **PatentsView** (needs a USPTO.gov account): download the disambiguated inventor, assignee and patent tables,
   then `deshgraph patents --inventors ... --assignees ... --patents ...` (streamed in chunks).
6. **Only with approval:** internal records (add rows to `links.csv` with `source=deshpande`) and volunteers'
   LinkedIn exports: `deshgraph linkedin import Connections.csv --owner P004 --delete-raw`, then the volunteer
   fills the generated rating sheet and `deshgraph linkedin ratings rating_sheet_P004.csv`.
7. **Calibrate** once there are ratings, and keep `request_log.csv` up to date: it is the only real test.

## Privacy

- Stores only what introductions need: name, role, organisation and professional links. Form D addresses are
  never read; LinkedIn emails and profile URLs are dropped as rows are read; LinkedIn contacts who are neither
  known people nor at target organisations are discarded on import.
- `deshgraph forget P012 --yes` deletes a person and every record about them, and stops re-imports.
- Real data stays in `data/private/` (git-ignored, with every `.csv`, `.zip`, `.tsv` and `.graphml` outside
  `data/fixtures/`). Run the code on private data locally; share `--redact` output.
- Never contacts anyone. Briefs include a draft note for the Center to send to the connector first.
- No scraping of LinkedIn or Facebook, and no scraped or bought copies of their data.

## Development

- `pytest` runs 101 tests: the handoff's scoring checks, property tests (weights stay in [0, 1], more evidence
  never lowers a weight), identity rules, importers on invented files, allocation, calibration, the simulated
  world, and a check that redacted output leaks no names.
- `tests/scoring_test.yaml` is a frozen copy of the starting values; recalibrating the live config never breaks
  tests.
- [BUILD_LOG.md](BUILD_LOG.md) records what was built, in order, and every deliberate deviation from the brief.
