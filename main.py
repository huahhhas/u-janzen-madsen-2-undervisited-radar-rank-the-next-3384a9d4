#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to break out.

Reads one snapshot ({"snapshot_date": ..., "games": [...]}) from
/input/<id>.in and writes {"ranked": [...]} with at most 10 eligible
game ids (visits < 25,000) expected to pass 100,000 visits within the
30 days after the snapshot, likeliest first.

Method (fitted on the 12 public practice snapshots):
  * Week gate: the established games (visits >= 25,000) reveal the
    week kind. When their daily visits drift down hard (last-3-day
    mean under 0.93x the first-3-day mean) the week is a
    nothing-broke-out week, so the answer is the empty list.
  * Spike filter: a day that jumps to >3.5x the median of the days
    before it (and >2x the previous day) is a one-off spike that
    fades within days. The series is cut before the spike, so the
    spike never inflates the game's level or growth.
  * Growth: log-linear slope of daily visits over the days since
    release, requiring the recent 7 days to grow too (the smaller of
    the two slopes), shrunk toward zero for short histories
    (SHRINK_K = 2.5). Growth is projected exponentially for 30 days;
    a game's score is its visits plus that projected future.
  * Young games (<= 4 days of history) also get their growth capped
    at YOUNG_CAP = 0.06/day: a 3-4 day log slope is mostly noise, and
    extrapolating it for 30 days ranked flash launches above steady
    growers that actually broke out (practice p01: a 4-day-old game
    projected at 407k but finished at 22k, outranking the real
    breakout).
  * New launches (<= 2 days of history, or <= 4 blended in) carry
    almost no trend, so their growth is taken from staying power
    instead: favorites share and session length. The staying-power
    prior is halved (PRIOR_SCALE = 0.4): on the practice snapshots
    the full prior ranked fresh launches far above steady growers
    that actually broke out, while the launches mostly fizzled.
  * Very old games (90+ days) never break out in the practice data,
    so their growth is capped at zero.
Only games whose projected total reaches 100,000 are listed.

Deterministic, stdlib only, no network. Runs in milliseconds.
"""

import json
import math
import os
import sys

ELIGIBLE_MAX = 25000
BREAKOUT_TARGET = 100000
FORECAST_DAYS = 30
MAX_PICKS = 10
NOTHING_WEEK_RATIO = 0.93
G_MIN = -0.02
G_MAX = 0.30
SHRINK_K = 2.5
PRIOR_SCALE = 0.4
YOUNG_CAP = 0.06


def median(values):
    vals = sorted(values)
    n = len(vals)
    if n == 0:
        return 0.0
    if n % 2:
        return float(vals[n // 2])
    return (vals[n // 2 - 1] + vals[n // 2]) / 2.0


def log_slope(days):
    """Slope of log(daily + 1) against day index (per-day log growth)."""
    n = len(days)
    if n < 2:
        return 0.0
    xs = range(n)
    ys = [math.log(v + 1) for v in days]
    mx = sum(xs) / n
    my = sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def clean_series(days):
    """Cut the series before its first spike day, if any.

    A spike is a day over 3.5x the median of the days before it and
    over 2x the previous day: a one-off surge that fades, not growth.
    Returns (cleaned_series, had_spike).
    """
    for i in range(1, len(days)):
        prev = days[:i]
        med = median(prev)
        if med > 0 and days[i] > 3.5 * med and days[i] > 2 * days[i - 1]:
            return days[:i], True
    return days, False


def quality_growth(game):
    """Staying-power prior for a fresh launch: favorites share and
    session length are the only signals when there is no trend."""
    visits = max(game.get("visits", 0), 1)
    fav_share = game.get("favorites", 0) / visits
    sess = game.get("avg_session_min", 0)
    q = 0.02
    if fav_share >= 0.06:
        q += 0.05
    if fav_share >= 0.10:
        q += 0.03
    if sess >= 15:
        q += 0.03
    if sess >= 20:
        q += 0.02
    if fav_share < 0.03 and sess < 8:
        q -= 0.03
    return q * PRIOR_SCALE


def projected_total(game):
    """visits + projected visits over the next 30 days."""
    daily = game.get("daily_visits") or []
    if not daily:
        return float(game.get("visits", 0))
    age = game.get("days_since_release", len(daily))
    active = max(1, min(age, len(daily)))
    series = daily[-active:]
    series, _spiked = clean_series(series)
    if not series:
        series = daily[-active:]
    base = median(series[-3:])
    if base <= 0:
        return float(game.get("visits", 0))
    slope = log_slope(series)
    recent = log_slope(series[-7:])
    growth = min(slope, recent)
    n = len(series)
    growth *= n / (n + SHRINK_K)
    prior = quality_growth(game)
    if active <= 2:
        growth = prior
    elif active <= 4:
        growth = 0.5 * growth + 0.5 * prior
    growth = max(G_MIN, min(G_MAX, growth))
    if active <= 4:
        growth = min(growth, YOUNG_CAP)
    if age >= 90:
        growth = min(growth, 0.0)
    future = 0.0
    level = base
    step = math.exp(growth)
    for _ in range(FORECAST_DAYS):
        level *= step
        future += level
    return game.get("visits", 0) + future


def nothing_week(games):
    """True when the established games' daily visits drift down hard:
    the signature of a week where nothing breaks out."""
    established = [g for g in games if g.get("visits", 0) >= ELIGIBLE_MAX]
    if not established:
        return False
    ndays = len(established[0].get("daily_visits") or [])
    if ndays < 6:
        return False
    first = sum(
        sum((g.get("daily_visits") or [0] * ndays)[d] for g in established)
        for d in range(3)
    ) / 3.0
    last = sum(
        sum((g.get("daily_visits") or [0] * ndays)[d] for g in established)
        for d in range(ndays - 3, ndays)
    ) / 3.0
    if first <= 0:
        return False
    return (last / first) < NOTHING_WEEK_RATIO


def rank(snapshot):
    games = snapshot.get("games") or []
    if nothing_week(games):
        return []
    scored = []
    for game in games:
        if game.get("visits", 0) >= ELIGIBLE_MAX:
            continue
        total = projected_total(game)
        if total >= BREAKOUT_TARGET:
            scored.append((total, game["id"]))
    scored.sort(key=lambda item: -item[0])
    return [gid for _total, gid in scored[:MAX_PICKS]]


def find_paths():
    """Return (input_path, output_path).

    The grader mounts one case at /input/<id>.in and expects
    /output/<id>.out. Explicit argv paths win; otherwise scan /input;
    as a last resort read stdin (useful for local testing).
    """
    if len(sys.argv) >= 3:
        return sys.argv[1], sys.argv[2]
    input_dir = "/input"
    output_dir = "/output"
    if os.path.isdir(input_dir):
        names = sorted(
            name for name in os.listdir(input_dir) if name.endswith(".in")
        )
        if names:
            case = names[0][:-3]
            return (
                os.path.join(input_dir, names[0]),
                os.path.join(output_dir, case + ".out"),
            )
    if len(sys.argv) >= 2:
        return sys.argv[1], "/output/out.out"
    return None, None


def main():
    in_path, out_path = find_paths()
    if in_path is None:
        data = json.load(sys.stdin)
    else:
        with open(in_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    ranked = rank(data)
    payload = json.dumps({"ranked": ranked})
    if out_path is None:
        sys.stdout.write(payload + "\n")
        return
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(payload + "\n")


if __name__ == "__main__":
    main()
