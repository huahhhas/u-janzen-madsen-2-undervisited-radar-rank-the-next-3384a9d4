# Undervisited Radar — Rank the Next Roblox Breakout

A Python 3.13 (stdlib only) forecaster for the make.fun bounty
`u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4`.

## What it does

`main.py` reads one snapshot of Roblox game records from
`/input/<id>.in` and writes `{"ranked": [...]}` — at most 10 eligible
game ids (under 25,000 total visits) expected to pass 100,000 visits
within the 30 days after the snapshot, likeliest first.

## How it forecasts

- **Week gate.** The established games (25,000+ visits) reveal the
  week kind. When their daily visits drift down hard (last-3-day mean
  under 0.93x the first-3-day mean), the week is one where nothing
  breaks out, so the answer is the empty list.
- **Spike filter.** A day jumping to over 3.5x the median of the days
  before it (and over 2x the previous day) is a one-off spike that
  fades within days. The series is cut before the spike, so the spike
  never inflates the game's level or growth.
- **Growth.** Log-linear slope of daily visits over the days since
  release, requiring the recent 7 days to grow too, shrunk toward
  zero for short histories, projected exponentially for 30 days.
  A game's score is its visits plus that projected future.
- **New launches.** With at most 2 days of history (4 blended in),
  growth comes from staying power instead: favorites share and
  session length.
- **Old games.** Games 90+ days old are capped at zero growth.

Only games whose projected total reaches 100,000 are listed.

## Results on the public examples

Checked with the kit's own checker
(`node examples/reference/checker/pack/main.ts`): **9 of 13 pass**
at bar 0.4 — the worked example (score 1.0), 5 of 9 breakout weeks,
and all 3 nothing-broke-out weeks (empty list, score 1.0). Dev
points: 68 of 100. Runtime is about 45 ms per case, far under the
2-second cap. Deterministic, no network, no randomness.
