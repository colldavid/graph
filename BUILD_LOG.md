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
