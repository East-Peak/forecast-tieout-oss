# Walkthrough: reading the demo company

Five minutes with the screen, in the order a revenue operations lead would take it into a
mid-year review. The company is synthetic (generator seed 1, demand-limited). The plan,
FY25-v1, was frozen on January 24; the page is read as of July 31, 2025.

Open it with `cd screen && python3 -m http.server 8000` and browse to
http://localhost:8000/.

## 1. The headline

> The plan's own inputs fall $0.26M short of target in total, and $2.09M short in Enterprise.

Four numbers sit under it: target $13.57M, what the plan's own inputs imply $13.32M,
forecast today $12.20M, gap to target $1.37M.

The second number is the one most reviews never compute. It runs the plan's stated leads,
conversion, win rates, deal sizes, cycles and heads through the model, with nothing from
after the freeze date. In total the plan nearly ties: 98% of target. So the company-level
view says "a small planning shortfall and some slippage".

## 2. The segments tell a different story

![The grid by segment](screenshots/tieout-screen.png)

| Segment | Target | Plan's own inputs imply | Forecast | Gap |
|---|---|---|---|---|
| Enterprise | $5.48M | $3.39M (62%) | $2.37M | $3.11M short |
| Mid-Market | $5.13M | $6.20M (121%) | $6.41M | $1.28M ahead |
| SMB | $2.97M | $3.73M (126%) | $3.42M | $0.45M ahead |

The total tied only because two segments were set below what their inputs produce and
one was set far above. Enterprise carries 40% of the target, and its own inputs supported
62% of that on the day the plan was signed.

## 3. Where the Enterprise gap comes from

Click the Enterprise gap. The $3.11M splits into four parts that add up exactly:

| Part | Dollars | What it means |
|---|---|---|
| The plan never tied | +$2.09M | Target $5.48M against $3.39M from the plan's own rates and volumes |
| Behind on closed and open deals | +$1.03M | $1.12M closed; 15 open deals list $3.50M |
| Plan assumptions not holding | +$0.46M | 16 assumptions touch Enterprise; win rate is the largest |
| Model refresh since January | -$0.47M | Inputs the plan does not state, re-estimated on newer evidence |

Two thirds of the gap was never an execution problem. That changes the conversation:
the Enterprise team is $1.03M behind on deals, which is real, but closing that would
still leave the segment $2M short of a number its plan could not reach.

## 4. One assumption, down to the deals

![The Enterprise bridge with the win-rate evidence open](screenshots/tieout-bridge.png)

Click **Win rate, marketing-sourced**. The plan assumed 28%. Of 56 deals created in the
window, 8 were won, 40 lost and 8 are unresolved: 16.7% of resolved deals, and 13.3% as
modeled. The eight wins are listed with their amounts and dates, and the chart shows
wins by the quarter the deals were created: two a quarter at best, none in the last two.

The what-if sets this one assumption to the plan's value and holds everything else at
the evidence: running at 28% would add $447K this year.

Fifty-six deals is not many, so the estimate borrows from the wider company. The three
rows under the what-if show how much that matters: +$447K as modeled, +$1.06M leaning
least on the wider company, +$541K leaning most. The direction holds across all three;
the size does not, and the page says so rather than showing one confident figure.

## 5. What the page admits

At the foot of the page:

- **Plan inputs not used by the forecast.** Lines the plan states that no part of the
  model reads, such as the lag between an MQL and its opportunity. They are listed, with
  the reason, so nobody assumes they were tested.
- **637 of 637 checks pass.** Totals against the sum of their parts and the bridge
  against the gap, among others. The data file is not written if one fails.
- **How accurate is the forecast.** The scorecard: 40 synthetic companies, the forecast
  against three simple baselines, and a list of what the test does not show.

## What you would do with it

For this company: re-cut the Enterprise target or fund the inputs it needs, before
discussing rep performance; move the win-rate assumption to what two years of deals
support; and leave Mid-Market and SMB alone, since both are ahead of targets that were
set under their own inputs.
