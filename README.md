# Forecast Tieout

Does the plan tie out? Forecast Tieout takes a revenue plan and the CRM history behind it,
and shows where the plan's target, the plan's own inputs and the evidence disagree, in
dollars, by segment, with the evidence behind every number.

![The Enterprise gap, split into four parts that add up exactly, with the evidence behind the win-rate assumption open beside it](docs/screenshots/tieout-bridge.png)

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

![Target, what the plan's own inputs imply, closed to date, forecast and gap, by segment](docs/screenshots/tieout-screen.png)

One page, `screen/`. For each segment: the target, what the plan's own inputs imply,
bookings closed to date, the forecast, and the gap. Every underlined number
opens what is behind it:

- **The gap** opens the four-part bridge and the list of plan assumptions against
  evidence, each with what it is worth this year.
- **An assumption** opens the plan's value, the modeled value and the evidence for it:
  deals, monthly flows, roster months or requisitions, depending on the input. A what-if
  shows the forecast with that one assumption set to the plan's value, and three rows
  show how much the estimate leans on the wider company where the segment's own history
  is thin.
- **Closed to date** opens the deals. **The forecast** opens its months and what it is
  made of: bookings to date, open deals, and modeled pipeline not yet created.

The engine computes every forecast, bridge and what-if; the page only formats them and
works out shares of target. It reads one JSON document, which the engine writes only if
every reconciliation check holds (637 of 637 in the demo). A figure the engine cannot
support is shown in words with its reason, never as zero. The range around the forecast
is on the scorecard, not yet on this page.

## How accurate is the forecast

![The scorecard: lean, typical miss and range for 40 synthetic companies, against three simple baselines](docs/screenshots/tieout-scorecard.png)

The forecast was scored on 40 generated companies, 20 where demand limits bookings and 20
where sales capacity does, at the plan date and at mid-year. It sees only what the CRM
held on each date; the generator's truth is read only by the scoring step.

| | Lean | Typical miss | Run-rate miss | Outcomes inside the range (built to hold 16 of 20) |
|---|---|---|---|---|
| Demand-limited, plan date | 1.7% low | 8.0% | 10.1% | 20 |
| Demand-limited, mid-year | 1.0% low | 4.0% | 6.8% | 17 |
| Capacity-constrained, plan date | 0.5% high | 9.4% | 15.0% | 16 |
| Capacity-constrained, mid-year | 3.2% high | 5.6% | 8.9% | 15 |

It beats the trailing run rate in every cell, and the plan target (24 to 26% miss) and
stage-weighted pipeline (20 to 77%; it counts no pipeline not yet created) by much more.

What this does not show, stated on the scorecard page as well:

- The companies are synthetic and made by this project. The generator never imports
  the forecast model (a test enforces it), but both come from one author's view of how a
  sales funnel works. This shows the forecast recovers a known process. It does not show how it
  does on a real company.
- These are the companies the forecast was developed against. A further 20 of each kind
  were held back and scored once, on an earlier version.
- Two known errors offset each other and flatter the lean: the lead trend runs about 7%
  high, and deals that are lost, reopened and then won (about 7% of bookings here) are
  mostly not modeled.
- The plan-date range is too wide in demand-limited companies, and the mid-year lean in
  capacity-constrained companies is past the 3% aim.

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
value). The only thing that writes that format today is the generator, and the only
catalog is the one for generated companies in `engine/harness/adapters/generated/`. A
real estate needs an export into the contract's files and a catalog of its own. That is
the next piece of work, and it is where the accuracy claims above get tested properly.

## The earlier app

The repo also holds the version that came before: a five-screen React app (`frontend/`)
on a separate Python core (`engine/tieout_core`), with three demo companies. It still
builds and CI still tests it. Its documentation is in
[docs/earlier-app.md](docs/earlier-app.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

## License

Apache 2.0. See [LICENSE](LICENSE).
