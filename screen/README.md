# Plan against model

A static page for the Enterprise decision: the plan against the model's forecast, the gap bridge, the evidence behind one assumption, and one what-if. Every figure is read from `data/demand_limited_1.json`; the data is a synthetic company.
Open it: `cd screen && python3 -m http.server 8000`, then browse to http://localhost:8000/ (the page fetches its JSON, so `file://` will not work).
Regenerate the data from the repo root: `PYTHONPATH=. python -m engine.harness.scripts.screen_data --variant demand_limited --seed 1 --workdir /tmp/screen-work --sensitivity --out screen/data/demand_limited_1.json` (about seven minutes).
Test the view model: `node --test screen/*.test.js` (Node 22 or later; no dependencies, no build step).
Layout: `model.js` (document to view model, pure), `screen.js` (rendering and events), `screen.css`, `index.html`.
Accuracy scorecard: `scorecard.html` (view model in `scorecard-model.js`, tested by `scorecard-model.test.js` against `scorecard.fixture.json`, invented numbers) reads `data/scorecard.json`, which is not committed until a backtest has been run.
Regenerate it: run `backtest_dev` (or `backtest_final`) with `--json bt.json` and `backtest_baselines` with `--json baselines.json`, then `PYTHONPATH=. python -m engine.harness.scripts.scorecard_data --backtest bt.json --baselines baselines.json --out screen/data/scorecard.json [--limits limits.txt]`.
Deployed as a static folder: the Vercel project's root directory is `screen/` (`vercel.json`, `.vercelignore`); there is no build step.
