# Working in this repo (for coding agents)

Forecast Tieout is a public, open-source project. Read `README.md` for what it does and
`ARCHITECTURE.md` for how the parts fit. This file is the short list of things an agent
needs before changing anything.

## Layout

| Path | What it is |
|---|---|
| `screen/` | The live product: a static page of plain JavaScript modules, no build step. Each `*-model.js` is pure and has a `*.test.js` beside it; `*-view.js` turns a model into HTML. |
| `screen/data/` | Generated documents the screen reads. Never hand-edit them; they come from the engine. |
| `engine/` | Python: the seeded company generator, the forecast harness and its tests. |
| `frontend/` | An older React app, kept buildable. New work goes in `screen/`. |
| `docs/` | Walkthrough, method notes and screenshots. |

## Checks

- Screen: `node --test screen/*.test.js`. Fast; run it after every change to `screen/`.
- Engine: `pytest` under `engine/` (see `pyproject.toml`). The full suite is slow. While
  building, run the tests for the module you touched; run the full suite once, on the
  final commit.
- CI (`.github/workflows/ci.yml`) runs only the jobs for the parts a change touches.
  A change is merged when CI's conclusion is `success` for that exact commit.

## Rules

1. **Tests first.** Write the failing test, watch it fail, then write the code. A number
   on screen is asserted against the document it comes from, on all three demo companies.
2. **Every figure ties.** Two figures that claim to be the same quantity must be equal by
   test, and a figure that differs from a similar one elsewhere says why in its label.
   If a tie cannot hold, drop the claim rather than soften the test.
3. **Held-out seeds are closed.** Seeds 101 to 120 produced the published forecast-accuracy
   results. Do not run them again. Development uses seeds 1 to 20; the development scripts
   refuse the held-out range. Do not hand-edit `screen/data/scorecard.json` or
   `screen/scorecard-limits.txt`.
4. **Synthetic data only.** Every company in this repo comes from the seeded generator.
   No real company's data, names, screenshots or internal methods go in the code, the
   fixtures, the tests or the docs. Nothing is copied from another product's wording,
   demo data or look.
5. **No secrets.** No keys, tokens or `.env` files in the repo.
6. **Words on screen** are terse noun phrases in American English ("Forecast composition",
   not "What the forecast is made of").
7. **Small diffs.** One change per commit, with a message that says what a reader of the
   screen would now see. Split anything past roughly 1,500 lines.

## The screen's conventions

- State lives in the address. Every view, filter, period and open drawer round-trips
  through `decodeRoute` / `encodeRoute` (`screen/route.js`), with a test.
- One page filter (`screen/filter-model.js`) applies across Overview, Funnel and Pipeline.
- Every clickable element leads somewhere: `screen/no-dead-ends.test.js` classifies each
  action, and a new action must be added there.
- To look at a change, serve the folder (`python3 -m http.server --directory screen`) and
  open `?co=a`, `?co=b` and `?co=c` for the three demo companies.
