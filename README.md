# Forecast Tieout

Does the plan tie out? Forecast Tieout takes a revenue plan and the CRM history behind it,
and shows where the plan's target, the plan's own inputs and the evidence disagree, in
dollars, by segment, with the evidence behind every number.

![The Plan assumptions page for Enterprise: the gap split into four parts that add up exactly, with the evidence behind the win-rate assumption open beside it](docs/screenshots/tieout-bridge.png)

Live demo: https://tieout.eastpeak.cc/ (the screen) and https://tieout.eastpeak.cc/scorecard (how accurate the forecast is).

Built by Stuart Watson, [East Peak Advisors](https://eastpeak.cc).

**Every company shown here is synthetic.** The data comes from this repo's own seeded
generator. No real business is in the repo, and the numbers say nothing about any real one.

## The question it answers

A plan states a bookings target. It also states the inputs that are meant to produce it:
leads, conversion rates, win rates, deal sizes, sales cycles, heads. Three things can go
wrong, and they call for different responses:

1. **The plan never tied.** The target was set above what the plan's own inputs produce.
   No amount of execution closes that; it was there on day one.
2. **The team is behind on deals.** Closed and open business sits below where the plan's
   phasing put it by this date.
3. **Plan assumptions are not holding.** The plan said a 28% win rate; resolved deals say
   something else.

A fourth part keeps the arithmetic exact: inputs the plan does not state, re-estimated on
evidence that arrived after the plan was frozen. The four parts sum to the gap to target,
to the cent, for every segment. In the demo company the gap is $1.37M in total and $3.11M
in Enterprise, of which $2.09M was in the plan from the start.

## The screen

A five-minute reading of the demo company is in [docs/walkthrough.md](docs/walkthrough.md).

![The funnel grid: segments down, funnel stages across, with actual to date, annual forecast and annual plan in every cell](docs/screenshots/tieout-screen.png)

One page, `screen/`, with a sidebar: Overview, Funnel, Pipeline, Plan assumptions, Forecast
accuracy and Checks. It opens on the Overview: bookings against plan by month, what the
forecast is made of, how the plan becomes the forecast by segment, and each month end's
forecast re-run with today's model. The Funnel grid has the segments down the side and the funnel across: MQLs,
opportunities created, win rate, won deals, average deal and bookings (two more columns,
MQL to opportunity and sales cycle, sit behind the Columns button). Each cell shows the
actual to date, the annual forecast and the annual plan, and how far the forecast is from
the plan.

- **Period.** The control above the grid changes what the grid covers: the full year
  with forecast, year to date, any fiscal quarter or any month. Cells recompute from their
  monthly figures.
- **Rows.** Click a segment to open its source groups, and a source group to open its
  sources. Drag the Segment, Source group and Source chips to change the row order:
  with Source group first, the rows regroup by source group and the total row reads "All
  source groups". Drag a row label to move a lane among its siblings. The view is kept
  in the URL, so a link opens the same grid.
- **A cell** opens a drawer: the figures for the period, a chart of the cell's months
  (monthly or cumulative, actual, forecast and plan), and the records behind it: opportunities,
  won deals or open deals, with filters. A rate opens its evidence instead.
  Bookings also show what the forecast is made of: bookings to date, open deals, and
  modeled pipeline not yet created.

![An Enterprise bookings cell open: its figures, the monthly chart and the won deals behind it](docs/screenshots/tieout-cell.png)

- **Plan assumptions** has the bridge. For each segment it splits the gap to plan into
  four parts that add up exactly, and lists the plan assumptions against evidence, each
  with what it is worth this year.
- **An assumption** opens the plan's value, the modeled value and the evidence for it:
  deals, monthly flows, roster months or requisitions, depending on the input. A scenario
  switch shows the forecast with that one assumption set to the plan's value, and three
  rows show how much the estimate leans on the wider company where the segment's own
  history is thin.
- **Pipeline** charts opportunities by week or month created, and lists open and closed won deals, with filters for segment, source, close
  month, amount and stage, and a search by opportunity ID.
- **Checks** groups the engine's reconciliation checks by family, with how many passed;
  a failed one would lead the list.

The engine computes every forecast, bridge and what-if; the page only formats them and
works out shares of target. It reads one JSON document, which the engine writes only if
every reconciliation check holds (1,076 in the demo company, with 16 more listed as not compared). A figure the engine cannot
support is shown in words with its reason, never as zero. The range around the forecast
is on the Forecast accuracy page, not yet on the grid.

## How accurate is the forecast

![The Forecast accuracy page: high or low, average miss and range for 40 synthetic companies, against three simple baselines](docs/screenshots/tieout-scorecard.png)

The forecast was scored on 40 generated companies that were held back while it was
built: 20 where demand limits bookings and 20 where sales capacity does, at the plan date
and at mid-year. They were scored once, at this version. The forecast sees only what the
CRM held on each date; the generator's truth is read only by the scoring step.

| | Lean | Average miss | Run-rate miss | Outcomes inside the range (built to hold 16 of 20) |
|---|---|---|---|---|
| Demand-limited, plan date | 3.5% high | 9.6% | 14.1% | 20 |
| Demand-limited, mid-year | 1.1% high | 5.2% | 9.5% | 16 |
| Capacity-constrained, plan date | 3.1% high | 14.4% | 27.4% | 14 |
| Capacity-constrained, mid-year | 3.3% high | 7.6% | 11.7% | 10 |

It beats the trailing run rate in every cell, and the plan target (28 to 39% miss) and
stage-weighted pipeline (20 to 76%; it counts no pipeline not yet created) by much more.

What this does not show, stated on the Forecast accuracy page as well:

- The companies are synthetic and made by this project. The generator never imports
  the forecast model (a test enforces it), but both come from one author's view of how a
  sales funnel works. This shows the forecast recovers a known process. It does not show
  how it does on a real company.
- On the 40 companies it was built against the forecast does better (average miss 4.0%
  and 5.6% at mid-year), as expected.
- It runs high: past the 3% aim in three of four cells, and 17% high for Enterprise at
  the plan date in demand-limited companies.
- The range cannot be relied on yet: it holds all 20 outcomes in one cell and 10 in
  another.

### One dataset it did not design

The Maven Analytics "CRM Sales Opportunities" dataset (a fictitious company, public
domain; not in this repo) has 8,800 opportunities over about 14 months, with no leads, no
stage history, no roster dates and no plan. An adapter in
[`engine/harness/adapters/maven_crm/`](engine/harness/adapters/maven_crm/README.md) maps
it into the harness's format. Bookings from the forecast date to the end of 2017:

| | From June 30 | From September 30 |
|---|---|---|
| Actual | $5.78M | $2.80M |
| Forecast | $5.03M (13.1% low) | $3.05M (9.0% high) |
| Forecast range | $3.93M to $8.13M | $2.50M to $3.60M |
| Trailing run rate | 9.4% high | 10.2% high |

The run rate wins at June and the two are level at September. The first September run
was 64% low: the engine was slowing deal cycles for a workload inflated by about 1,500
deals that never close in the file. That was an engine inconsistency and is fixed; the
forecasts of the generated companies did not change. Still open from this dataset: the
forecast expects wins from deals that have been open more than 90 days (in this file
none ever win), and it assumes one sales team per segment.

## How it works

```
CRM extracts (JSON Lines, one file per object, with a manifest)
        |
   evidence/    as-of queries: what was known on date T, never what was learned later
        |
   catalog/     a YAML mapping from the estate's fields to segments, sources and lanes
        |
   planning/    estimate, forecast, tie-out, solve and gap bridge (numpy only)
        |
   scripts/screen_data.py  -->  screen/data/*.json  -->  screen/
```

All of it lives in `engine/harness/`; its [README](engine/harness/README.md) has the
package rules. The parts that matter for trusting the numbers:

- **As-of discipline.** Field history is replayed so that a forecast made at a past date
  sees only what the business had recorded by then. Late edits, backdated close dates,
  deleted records and reopened deals each have a stated rule, checked against a small
  hand-built fixture.
- **Pooling with the dial shown.** A segment with few deals borrows from the wider
  company. How far the estimate moves if it borrowed least or most is on the screen
  beside the number.
- **Capacity.** Where the history identifies a ceiling, bookings are limited by ramped
  heads and the load they have carried.
- **Reconciliation before output.** Totals equal the sum of their parts exactly, and the
  screen data is not written if a check fails.

## Run it

The screen needs no build step and no dependencies:

```bash
cd screen && python3 -m http.server 8000     # then open http://localhost:8000/
```

The engine and its tests (Python 3.12, Node 22 for the screen's tests):

```bash
pip install -r engine/requirements-dev.txt
python -m pytest engine/harness/tests -n auto
node --test screen/*.test.js
ruff check engine/harness && ruff format --check engine/harness
```

Generate a company and rebuild the screen's data (about seven minutes):

```bash
python -m engine.harness.synth --variant demand_limited --seed 1 --out /tmp/company
python -m engine.harness.scripts.screen_data --variant demand_limited --seed 1 \
  --workdir /tmp/screen-work --sensitivity --out screen/data/demand_limited_1.json
```

[`screen/README.md`](screen/README.md) covers the scorecard's data.

## Using it on a real company

Not yet a one-command job, and this section says what is missing. The engine reads
extracts in the format `engine/harness/contract/` defines: Salesforce-shaped records with
field history, a roster, and the plan as stated lines (a metric, a lane, a month, a
value). Two things write that format today: the generator, and the Maven adapter above,
which shows what a mapping takes for a dataset with far less in it. A real estate needs
an export into the contract's files and a catalog of its own. A dataset with no plan gets
a forecast but no tie-out. That is the next piece of work, and it is where the accuracy
claims above get tested properly.

## The earlier app

The repo also holds the version that came before: a five-screen React app (`frontend/`)
on a separate Python core (`engine/tieout_core`), with three demo companies. It still
builds and CI still tests it. Its documentation is in
[docs/earlier-app.md](docs/earlier-app.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

## License

Apache 2.0. See [LICENSE](LICENSE).
