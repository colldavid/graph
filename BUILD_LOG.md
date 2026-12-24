# Build log

A running record of what was built, in order, and why. Newest entries at the bottom.
Every entry matches one or more commits.

All data in this repository is **invented**. Real inputs go in `data/private/`, which git ignores.

---

## 1. Privacy guard first

- Added `.gitignore` before any code, as the handoff requires: `data/private/`, `out/`, `.env`, and every
  `.csv`, `.tsv`, `.zip`, `.graphml` file outside `data/fixtures/` are ignored.
- Why: the repository is public. Nothing derived from real people may be committed, even by accident.

## 2. Scoring core (handoff section 8)

- `pyproject.toml`, virtual-env setup, `config/scoring.yaml` holding **every** weight and limit, validated by
  pydantic (`src/deshgraph/config.py`) so a typo fails loudly instead of silently scoring 0.
- `src/deshgraph/store.py`: typed records for every table (people, orgs, affiliations, links, ratings, offers,
  asks, fit, request log, review decisions, mentions, items, tombstones) and a loader that applies person merges
  from review decisions at load time. Merges are never written back into files, so deleting a decision row
  undoes a merge. `Link` refuses rows without a proof and always stores the smaller ID first.
- `src/deshgraph/score.py`: steps 1-5 of the brief. Outputs keep every scored item so any weight can be explained.
- Tests use a **frozen copy** of the config (`tests/scoring_test.yaml`, pinned to 2026), so recalibrating the live
  config can never break them.
- **Tests: 20 passing.** All six section 8 checks, the >25-author rule, unknown-year rule, LinkedIn not fading,
  active founders not fading, plus property tests (hypothesis) that weights stay in [0, 1], that adding evidence
  never lowers a weight, and that weights are symmetric before ratings.

### Decisions and deviations from the brief
- **Research bonus fades.** The brief's `strongest + 0.05 * (items - 1)` gives ten 30-year-old papers a weight
  of 0.456 from bonuses alone. The bonus for each extra item is now multiplied by that item's fade. Every brief
  test value is unchanged (they all use this year's evidence). Ten 1996 papers now score 0.013.
- **Two rating kinds.** The brief's rating is "would the rater introduce the contact to others" (the rater helps
  the contact). Connectors rating people at target organisations need the opposite question ("would this
  contact take my request?"), so `ratings.csv` has a `kind` column: `would_introduce` (default, the brief's)
  or `would_respond`.
- **Unknown author count** on a paper uses the lowest band score (0.2), to stay conservative.

## 3. Graph, routes and the invented demo community

- `src/deshgraph/graph.py`: directed graph, route search, routes into organisations, connector ranking,
  reach table, GraphML export for Gephi. `src/deshgraph/learn.py`: each connector's track record.
- `data/fixtures/demo/`: 20 invented people, 16 invented organisations (3 active startups, 1 acquired alumnus,
  4 labs, 3 investors, 3 corporates, 2 service providers), 63 evidence rows, 7 ratings, 11 offers, 5 asks, a
  6-row request log and one agent-supplied fit. Every proof ID contains `FIX`.
- **Tests: 33 passing.** New: the brief's example route (Dana -> Sam -> Lee = 0.30), direction of ratings on
  routes, hop limit, weight cap and floor, routes into organisations, responsiveness, connector-disjoint routes,
  and a randomized check that pruning never loses a route an exhaustive search would find.

### Decisions and deviations from the brief
- **Direction bug fixed.** Edge `u -> v` means "u asks v"; its weight is v's willingness. The brief stored
  "A rates B gladly" as A->B, which on a route would mean "A asks B". Ratings now land on the hop B -> A.
  A test proves a 'no' from the connector breaks the route, while a 'no' the other way does not.
- **Responsiveness, separate from tie strength.** Each connector gets a Beta estimate from the request log
  (accepted vs declined). Route score = product of hop weights x connector factors. The factor is exactly 1.0
  with no data, so routes equal the brief's plain product until the log says otherwise.
- **Exact bounded search instead of `all_simple_paths`.** Depth-limited enumeration with an optimistic bound
  for pruning. Same answers, no blow-up around well-connected people.
- **Connector-disjoint top-k.** The brief's top 3 is usually one route plus detours through the same person.
  Returned routes now share no connector, so they are real alternatives if someone says no.
- **Organisation targets.** Startups want "someone at Fund X". Routes start from any current founder and end
  at any current member of the target organisation.
- **Connector ranking counts what the Center needs.** "Brokerage" sums the reach of routes a person carries
  from active startups to target organisations. Weighted betweenness is reported alongside, as the brief asked.

## 4. Identity resolution, review queue and deletion (handoff sections 7 and 11)

- `src/deshgraph/names.py`: name parsing ("Last, First M.", titles, suffixes, accents, particles such as
  "van der"), about 60 nickname groups, compound last names, and organisation-name normalization.
- `src/deshgraph/match.py`: the resolver. Sources produce **mentions** (a name plus context) on **items**
  (a paper, patent, filing). People are recomputed from mentions and saved decisions on every run:
  1. automatic match only on a saved source ID or a saved review answer;
  2. a suggestion needs a compatible name **and** an agreeing fact (shared organisation, or appearing with
     people already linked to the candidate);
  3. every suggestion goes to `review_queue.csv`; answers move to `review_decisions.csv` and a "yes" also
     saves the source ID, so nothing is asked twice;
  4. otherwise people stay separate. New people only enter under the growth limit (linked to 2+ seed people,
     or at a target organisation). It also flags possible duplicate people already in `people.csv`.
- `src/deshgraph/ledger.py`: idempotent imports, regeneration of source-derived evidence (so reversing a
  decision removes the links it created), the review workflow, and `forget`.
- **Tests: 56 passing.** New: every resolution rule on an invented import with the hard cases (a saved ID, a
  new ID for a known person, a homonym, growth-limit in and out, a target-organisation contact), re-running
  creates no duplicates, a "yes" saves the ID and stops the question repeating, merges reverse when the row
  is deleted, a "no" beats a later "yes", and forget survives re-import.

### Decisions
- **Forget leaves hashes, not names.** `forgotten.csv` keeps only SHA-256 hashes of the normalized name and
  source IDs. Without this, the next import of public papers would quietly re-create the deleted person.
  Trade-off: someone with exactly the same name is also skipped by the growth rule until added by hand.
- **Homonyms are kept apart even when they qualify.** A second "Lee Novak" who links to two seed people
  becomes a new person; they are never merged into the existing one without a reviewed "yes".

## 5. Matching asks to resources, and monthly allocation

- `src/deshgraph/rank.py`: for each ask, candidates come from the offers table (organisations and people)
  plus any agent-supplied fit in `fit.csv`. **value = fit x reach.** The rule-based fit is transparent:
  category (or a related one, at a penalty), share of the ask's sectors covered, stage, and word overlap,
  with a plain-English rationale. Agent fit replaces the rule and is labeled with its source, so AI
  inference is never presented as fact. Candidates with no route are listed separately, not hidden.
- `src/deshgraph/allocate.py`: all open asks are matched together as an integer program
  (`scipy.optimize.milp`): serve as many asks as possible first, then maximize total value, subject to each
  connector's remaining monthly capacity (requests already logged this month count), a cap on introductions
  into one organisation, and at most one introduction per candidate per ask. Up to 3 connector-disjoint
  alternative routes per candidate let it move a request when the best connector is full. Two baselines are
  reported alongside: first-come greedy (respects limits) and greedy without limits.
- **Tests: 65 passing.** New: fit rules, agent fit overriding the rule, a startup never suggested to itself,
  ranking order, unreachable candidates kept, a constructed case where first-come greedy leaves an ask
  unserved and the optimizer serves both, organisation caps, direct requests using the person's capacity,
  and the demo month respecting every limit while the no-limits baseline overloads someone.

### Decisions
- **A right-category offer in an unrelated sector is not a lead.** The first version suggested a pharma
  company for a robotics pilot because "partnership" is related to "pilot". Rule-based candidates now need
  a shared sector and a minimum fit (`fit.min_fit`, 0.45). Agent-supplied fit is not filtered: it carries
  its own rationale.
- **Demo fixture tweaks:** two invented organisations gained a sector so the gap report has realistic
  unreachable candidates, and Sam's capacity is 2 a month, so the demo shows the allocator working.

## 6. Calibration and a simulated world with ground truth

- `src/deshgraph/calibrate.py`: re-estimates the formula's own numbers (one score per evidence type, plus
  the half-life) from people's ratings. A parameter is only freed when 5+ ratings involve it; a Gaussian prior
  keeps values near the starting ones unless the data clearly disagrees; 5-fold cross-validation (Brier and
  AUC on held-out ratings) decides whether the result is "recommended". It writes a separate proposed YAML
  file and never overwrites `config/scoring.yaml`. `plan()` picks which pairs to ask about, stratified by
  evidence type and weight level, skipping pairs already rated.
- `src/deshgraph/simulate.py`: an invented community of about 75 people with hidden **true** relationships
  (true parameters deliberately different from the starting config, unrecorded friendships, personal
  generosity) and noisy observations (missing papers, LinkedIn only for exporters, 40-author papers, name
  variants, OpenAlex splitting one person into two IDs, homonyms).
- `src/deshgraph/evaluate.py`: scores each part against the truth, each next to a naive baseline.
- **Tests: 74 passing.** New: the fast calibration predictor equals the scoring module exactly; the simulator
  gives identical output under different hash seeds; and the evaluation thresholds below.

### Results on simulated data (seed 7; seeds 11 and 23 are similar)
| Part | Engine | Naive baseline |
|---|---|---|
| Identity resolution | precision 1.000, **0 wrong merges**, recall 0.85 after review | name-only: 3 wrong merges |
| Tie strength (AUC, real working ties) | 0.92 | counting shared records: 0.77 |
| Routes (true success of chosen route) | 0.071 | shortest-hop route: 0.059 |
| Calibration (mean param error) | 0.083 -> 0.058; held-out Brier 0.036 -> 0.028 | |

An honest finding: **before calibration the engine is optimistic** about routes (estimate 0.13 vs true
0.07). Calibration on ~160 ratings narrows that (0.105 vs 0.073). The real pilot should expect the same,
which is one more reason to collect ratings early.

### Fixes found by the simulation
- **The simulator was not deterministic across runs.** It iterated over Python sets, whose order changes per
  process. All such loops are sorted now; a test runs it under two hash seeds and compares.
- **The optimizer silently returned the starting values on one seed.** The loss has kinks (strongest item per
  category), which stalled L-BFGS-B's line search on its first step. Calibration now uses Powell
  (derivative-free, bounded) and keeps a gradient polish only when it lowers the loss.

## 7. Source importers (built and tested on invented files; not run on real data)

- `sources/http.py`: cached HTTP client. Cache keys exclude API keys, so keys never reach disk or logs.
  `DESHGRAPH_OFFLINE=1` forbids the network, which proves a rerun uses only the cache (Milestone 3 check).
- `sources/openalex.py`: author search for the user to confirm an ID, cursor-paged works for saved IDs, author
  lists to mentions and items. Papers with more than 25 authors are skipped entirely.
- `sources/formd.py`: reads the SEC quarterly ZIPs (joins submission, issuer and related-person tables on
  accession number; address columns are never read). Issuer matches go to `formd_matches.csv` for a yes/no;
  only confirmed filings are recorded. `status` reports a confirmed filing or "none found" per startup
  (Milestone 4's done-check). ZIPs are downloaded by hand, so no contact details live in code.
- `sources/patentsview.py`: streams the three USPTO bulk tables in chunks (Milestone 5: never loads a whole
  file). Narrows to patents with a saved inventor ID, a name-compatible inventor, or an assignee in `orgs.csv`.
- `sources/linkedin.py`: detects the header row, drops emails and profile URLs as rows are read, keeps only
  contacts who could be a known person or work at a target organisation, and writes a rating sheet asking the
  volunteer about target-organisation contacts, plus a converter from the filled sheet to `ratings.csv`.
- Column names for Form D and PatentsView are in one constant per module, and loading stops with the list of
  columns it found if a release differs, rather than silently reading nothing.
- **Tests: 82 passing.** New: one or two per source on invented files in the real formats.

### Decision
- **New people at a known organisation become members of it.** A LinkedIn contact at Fernhollow Capital is
  only useful if routes into Fernhollow can end at them, so the resolver's new people get an affiliation (and
  role) from the organisation named in their source record.

## 8. Command line, briefs and the demo page

- `src/deshgraph/cli.py`: `deshgraph validate | path | why | route | match | plan | connectors | gaps | brief |
  demo | export | resolve | review | forget | calibrate | simulate | evaluate | openalex | formd | patents |
  linkedin`. People and organisations can be given by ID or exact name. `--redact` shows IDs instead of names
  everywhere, including the HTML and GraphML.
- `src/deshgraph/report.py`: route text in the brief's format, `why` explanations (every item with base x fade),
  per-ask HTML briefs (fit with its source and rationale, reach, routes with evidence, alternatives, good fits
  the network cannot reach, and a **draft note for the Center to send to the connector, never sent
  automatically**), and the one-page demo: headline tiles, three example introductions, a network picture,
  reach into each target organisation, this month's plan vs the overload a naive plan causes, strongest
  connectors, the simulated-world validation, and what the pilot needs next.
- Charts follow the dataviz method: role colours from a fixed categorical order, validated with the palette
  script for light and dark (light mode warns on contrast for 4 slots, so every node carries a visible name
  label and every chart has a table alongside), thin marks, hover tooltips, a separate dark palette.
- **Milestone 1 done-check:** `deshgraph path P001 P014` prints
  `Dana Ortiz -> Sam Reyes 0.60 mentoring, 2026` then `Sam Reyes -> Lee Novak 0.50 co-inventors, patent
  US-FIX-0201, 2026`, estimate 0.30, exactly the brief's example.
- Commands that write refuse to touch the committed fixtures unless told to (`--allow-fixtures`), and `forget`
  needs `--yes`.
- **Tests: 90 passing.** New: the Milestone 1 check, names as arguments, validation, **no name leaks in any
  redacted output** (text, HTML, briefs, GraphML), the demo builds every file, the fixture guard, and calibrate
  plan/fit from the command line.

### Fixes found by rendering the page and looking at it
- Two of the three "example introductions" were "you already know this Catalyst", which shows no introduction.
  Examples now prefer the best suggestion that goes through a connector.
- The draft note pasted raw evidence text into a message meant for a person. It now says it plainly
  ("you told us they would take a request from you", "you are co-inventors on a patent").
- Lines ran through name labels in the network picture; labels now have a surface-coloured halo.
- With only 7 ratings, calibration freed one parameter: Brier improved but ranking got worse, and the
  safeguard correctly refused to recommend it. The note now says which check failed.

## 9. README and environment template

- `README.md`: quick start, the questions and their commands, how it works, the data directory, the exact steps
  from the demo to real data (each one marked by what input it needs), privacy, development.
- `.env.example`: `OPENALEX_API_KEY`, `DESHGRAPH_DATA`, `DESHGRAPH_OFFLINE`. `.env` itself is git-ignored.

## Where this stops

Everything that can be built without real input is built and tested (90 tests). The next steps need people:
the pilot's starting list, approval for internal records and LinkedIn exports, about 30 ratings, and a log of
real introductions. See "From the demo to real data" in the README.

## 10. Larger community and a redesigned demo site

- `src/deshgraph/showcase.py` + `data/fixtures/showcase/`: a deterministic generator that keeps the 20 hand-built
  people as the core and grows an invented community around them: **126 people, 50 organisations, 433 evidence
  rows, 19 asks, 53 ratings** (7 more labs, 10 more startups, 13 more Catalysts, 6 funds, 7 corporates, 4 service
  providers). `deshgraph showcase` rebuilds it; `deshgraph demo` uses it by default. The brief's example route
  (Dana -> Sam -> Lee, 0.30) is unchanged in it.
- `src/deshgraph/site.py` replaces the old HTML in `report.py` (which now holds only text output and shared
  wording). The page is black, single-file, no external assets:
  - **Hero:** the community's own graph drawn as a constellation on a canvas; the example introduction routes
    light up in turn; hover any point for the person. Respects reduced-motion.
  - **Examples restructured around one rule:** left = what the startup gives (one sentence); middle and right =
    what the engine adds (who can help and why, then the warm route as a chain of people, each hop with its
    strength, a plain-language reason and the source record). Draft note and backup routes are tucked below.
    One example at a time, switched by tabs.
  - Reach as a two-column bar list, fairness as "without / with" plus per-connector request pips, validation as
    four headline tiles, and what the real pilot needs.
- With 19 asks the allocator now matters visibly: taking each startup's best route would put 6 people over their
  monthly limit; the plan serves 16 of 19 asks with nobody over.
- **Tests: 91 passing.** New: the showcase rebuilds byte-identically, validates, and keeps the core 20. The
  redaction test now checks the larger community's names.

### Fixes found by rendering and looking
- People with no links were flung to the edge of the layout, squashing the real network into a small blob. The
  main connected network is now laid out on its own; unlinked people are faint background stars.
- The shortest-route baseline in the validation depended on set ordering, so its number moved between runs. It
  is sorted now (engine routes: +24% true success over the shortest route on seed 7).

## 11. Funding briefs: the output stage of the agent, with its rules in code

The pilot's first deliverable is a funding brief per company. The research is done upstream (in a session for
now, by the agent later); this is the gate every brief passes through before anyone reads it.

- `src/deshgraph/funding.py` + `deshgraph funding FILE.yaml`: one YAML file per company renders to a printable
  HTML page and a PDF (through a local Edge or Chrome; no new dependency). Sections: in short, what we
  understood (each fact tagged with where it came from, plus questions to confirm), working backward from the
  company's dates, numbered suggestions, looked at and left out, how to respond.
- **Rules enforced by the loader, not by good intentions:**
  - every suggestion needs at least one source link and the date it was checked;
  - anything marked `unverified` is refused (check it, or move it to "left out");
  - anything matching the company's `already_known` list is refused, so a brief cannot suggest an investor the
    company is already talking to (names are compared without "Ventures", "Capital", "Partners" and the like).
- Every suggestion carries three boxes (N new and useful, K already knew, X not a fit). That is the pilot's
  success measure, collected per suggestion.
- `data/fixtures/funding/example_brief.yaml` is an invented company with invented funders (all links point at
  example.org). Real briefs live in `data/private/cases/`, which git ignores.
- Added after the first two real briefs: an optional table of comparable companies (every row sourced, with our
  own inference printed under it and labelled as ours), source links under the timeline, and a tighter print
  layout that keeps each table and each heading with what follows it.
- **Tests: 101 passing.** New: the example renders; unverified, unsourced, undated and already-known entries
  are each refused; a comparable without a source is refused; the command reports a refusal.

### 11b. Briefs reworked into a plain three-page document

Feedback on the first real briefs: they should read like a standard document, not a generated report, with
sections separated by page and a length under four pages.

- New layout: Arial, black text, ruled headings and tables, page numbers in the footer, tick boxes beside each
  item. Page 1 is the overview (summary, what we understood, questions, the timeline, how the brief was
  prepared). Each group can open a new printed page (`page:` in the YAML), so investors and grants each get
  their own page; `with_comparables: true` puts the comparables table at the top of the investors page.
- `deshgraph funding` now reports the PDF's page count, so a brief that runs long is visible at once.
- **Tests: 102 passing.** New: overview, investors and grants each start a page, and the comparables table sits
  with the investors.

### 11c. Closing page, group breaks, and the request moved to page 1

- "Also considered" and the method notes open their own final page (`closing_page`, on by default); a group can
  start a new page without a heading (`new_page: true`). Items get more room between them.
- The request for feedback now closes page 1 as a plain sentence ("Please mark each item on the pages that
  follow...") instead of a boxed "How to respond" at the end. Readers see what is asked of them before the
  items, and the tone is a request, not instructions.
- Method notes should be two short bullets: how items were checked, and the usual caveats. Process detail
  (which searches ran, what they covered) stays out of the document.
- **Tests: 103 passing.** New: the closing page break is emitted once and sits before "Also considered"; a group
  with `new_page` and no heading breaks the page without opening a section.
