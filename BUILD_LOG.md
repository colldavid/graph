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
