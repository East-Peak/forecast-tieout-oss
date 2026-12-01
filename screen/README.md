# Plan against model

A static page for the Enterprise decision: the plan against the model's forecast, the gap bridge, the evidence behind one assumption, and one what-if. Every figure is read from `data/demand_limited_1.json`; the data is a synthetic company.
Open it: `cd screen && python3 -m http.server 8000`, then browse to http://localhost:8000/ (the page fetches its JSON, so `file://` will not work).
Regenerate the data from the repo root: `PYTHONPATH=. python -m engine.harness.scripts.screen_data --variant demand_limited --seed 1 --workdir /tmp/screen-work --sensitivity --out screen/data/demand_limited_1.json` (about seven minutes).
Test the view model: `node --test screen/model.test.js` (Node 22 or later; no dependencies, no build step).
Layout: `model.js` (document to view model, pure), `screen.js` (rendering and events), `screen.css`, `index.html`.
