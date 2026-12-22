# Walkthrough: reading the demo company

Five minutes with the screen, in the order a revenue operations lead would take it into a
mid-year review. The company is synthetic (generator seed 1, demand-limited). The plan,
FY25-v1, was frozen on January 24; the page is read as of July 31, 2025.

Open it with `cd screen && python3 -m http.server 8000` and browse to
http://localhost:8000/.

## 1. The headline

> Bookings are forecast at $12.20M against a plan of $13.57M, 10% behind.

That is the headline of the Funnel page for the whole company; the Overview, where the demo
opens, leads with the same figures. Behind it are the plan of
$13.57M, the forecast of $12.20M and a gap of $1.37M.

The Plan assumptions page adds a number most reviews never compute: what the plan's own
inputs imply. It runs the plan's stated leads, conversion, win rates, deal sizes, cycles
and heads through the model, with nothing from after the freeze date. For the company as
a whole that is $13.32M, 98% of plan (the Overall tab; each segment has its own). So the company-level view says "a small planning shortfall and some slippage".

## 2. The segments tell a different story

![The funnel grid at rest: segments down, funnel stages across](screenshots/tieout-screen.png)

The grid shows each segment's plan and forecast. Open Plan assumptions and pick a segment
for what the plan's own inputs imply and the gap.

| Segment | Plan | Plan's own inputs imply | Forecast | Gap |
|---|---|---|---|---|
| Enterprise | $5.48M | $3.39M (62%) | $2.37M | $3.11M short |
| Mid-Market | $5.13M | $6.20M (121%) | $6.41M | $1.28M ahead |
| SMB | $2.97M | $3.73M (126%) | $3.42M | $0.45M ahead |

The total tied only because two segments were planned above what their inputs produce
and one was planned far below. Enterprise carries 40% of the plan, and its own inputs
supported 62% of that on the day the plan was signed.

To move around the grid: the period control above the grid switches between the full
year, year to date, a quarter or a month. Click a segment to open its source groups and
sources. Drag the Segment, Source group and Source chips to change the row order, or drag
a row label to move a lane among its siblings. The URL keeps the view, so a link opens the
same grid.

![An Enterprise bookings cell open: its figures, the monthly chart and the won deals behind it](screenshots/tieout-cell.png)

Click any cell and a drawer opens with the figures for the period, a chart of the cell's
months and the records behind it. Here Enterprise has $1.12M closed to date from 7 won
deals, against a $5.48M plan and a $2.37M forecast. The Pipeline page has the same lists for
the whole company, with filters.

## 3. Where the Enterprise gap comes from

Open Plan assumptions and pick Enterprise. The page leads with "Enterprise: $3.11M below plan", and the $3.11M splits into four parts that add up exactly:

| Part | Dollars | What it means |
|---|---|---|
| Modeled plan vs target | -$2.09M | Plan $5.48M against $3.39M from the plan's own rates and volumes |
| Results & pipeline | -$1.03M | $1.12M closed; 15 open deals list $3.50M |
| Estimates outside the plan | +$0.47M | Inputs the plan does not state, re-estimated on newer evidence |
| Plan assumptions vs evidence | -$0.46M | 16 inputs touch Enterprise; win rate is the largest |

Two thirds of the gap was never an execution problem. That changes the conversation:
the Enterprise team is $1.03M behind on deals, which is real, but closing that would
still leave the segment $2M short of a number its plan could not reach.

## 4. One assumption, down to the deals

![The Enterprise plan assumptions with the win-rate evidence open](screenshots/tieout-bridge.png)

Click **Win rate, marketing-sourced** in the list of assumptions. The plan assumed 28%.
Of 56 deals created in the window, 8 were won, 40 lost and 8 are unresolved: 16.7% of resolved deals, and 13.3% as
modeled. The eight wins are listed with their amounts and dates, and the chart shows
wins by the quarter the deals were created: two a quarter at best, none in the last two.

The scenario switch sets this one assumption to the plan's value and holds everything else
at the evidence: running at 28% would add $447K this year.

Fifty-six deals is not many, so the estimate borrows from the wider company. The three
rows under the switch show how much that matters: +$447K as modeled, +$1.06M leaning
least on the wider company, +$541K leaning most. The direction holds across all three;
the size does not, and the page says so rather than showing one confident figure.

## 5. What the screen admits

- **Plan inputs not used by the forecast.** At the foot of Plan assumptions, a link
  opens the lines the plan states that no part of the model reads, such as the lag
  between an MQL and its opportunity. They are listed, with the reason, so nobody assumes
  they were tested.
- **1,076 of 1,076 checks pass, and 16 are listed as not compared.** The Checks page groups them by family, such as "Parts sum
  to plan less forecast" and "Segments sum to total". The data file is not written if
  one fails.
- **Forecast accuracy.** 40 synthetic companies, the forecast against three simple
  baselines, and a list of what the test does not show.

## What you would do with it

For this company: re-cut the Enterprise plan or fund the inputs it needs, before
discussing rep performance; move the win-rate assumption to what two years of deals
support; and leave Mid-Market and SMB alone, since both are ahead of plans that were
set under their own inputs.
