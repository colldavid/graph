# Build log

A running record of what was built, in order, and why. Newest entries at the bottom.
Every entry matches one or more commits.

All data in this repository is **invented**. Real inputs go in `data/private/`, which git ignores.

---

## 1. Privacy guard first

- Added `.gitignore` before any code, as the handoff requires: `data/private/`, `out/`, `.env`, and every
  `.csv`, `.tsv`, `.zip`, `.graphml` file outside `data/fixtures/` are ignored.
- Why: the repository is public. Nothing derived from real people may be committed, even by accident.
