# Season sim backtest (`nba sim backtest`)

Generated 2026-12-27. The season sim (src/nba/model/sim.py) had never been scored before S22. Every prediction below uses only data from before its date; arms share the ratings and the random numbers and differ only in the sim settings.

## Settings now live (season.yaml `sim`)

- **drift 0.5** points per 100 per √day: each team's rating takes a weekly random walk, so a game in April is less certain than tomorrow's. Picked on 2025-26 (lowest final-wins CRPS), checked on 2026-27.
- **return dates on** (players ruled out stay out until ESPN expects them back; long-absent players are not added back).
- **preseason prior off** (game_ratings.preseason_weight 0).
- Unchanged: the starting uncertainty sd = game_margin_sd / √(games + regress_games) from weights.yaml (12.5, 20.0); see the grid below.

Scores: **CRPS** (continuous ranked probability score) measures the whole simulated distribution of wins against what happened, in wins; lower is better. **80% range** is the share of outcomes inside the sim's 10th–90th percentile (80% if calibrated). Log loss and Brier: lower is better.

## 2025-26: the rest of the season from 22 dates (2025-11-04 … 2026-03-31, every 7 days)

Ratings: game results only (ratings.fit_ratings, opponent and recency adjusted; no prior, 2024-25 is not on file). Outcomes: final wins and the final standings (top 6 = playoffs, top 10 = play-in; NBA tiebreakers). The NBA Cup final is excluded (it does not count). 2,000 sims per date.

| Arm | Wins CRPS | Wins MAE | 80% range | Top-6 Brier | Top-6 log loss | Top-10 Brier | Top-10 log loss | Seed MAE |
|---|---|---|---|---|---|---|---|---|
| drift 0 | 2.861 | 3.98 | 70.9% | 0.0885 | 0.2712 | 0.0429 | 0.1363 | 1.41 |
| drift 0.1 | 2.854 | 3.98 | 71.2% | 0.0884 | 0.2709 | 0.0428 | 0.1358 | 1.41 |
| drift 0.2 | 2.837 | 3.98 | 72.9% | 0.0878 | 0.2681 | 0.0427 | 0.1355 | 1.41 |
| drift 0.3 | 2.818 | 3.98 | 74.8% | 0.0873 | 0.2665 | 0.0425 | 0.1355 | 1.41 |
| drift 0.4 | 2.802 | 3.98 | 77.3% | 0.0867 | 0.2655 | 0.0426 | 0.1374 | 1.41 |
| drift 0.5 | 2.796 | 3.98 | 79.5% | 0.0865 | 0.2660 | 0.0428 | 0.1404 | 1.42 |
| drift 0.6 | 2.800 | 3.99 | 82.1% | 0.0866 | 0.2679 | 0.0435 | 0.1449 | 1.42 |
| drift 0.8 | 2.829 | 4.02 | 85.5% | 0.0870 | 0.2724 | 0.0457 | 0.1563 | 1.44 |
| drift 1 | 2.880 | 4.06 | 88.6% | 0.0885 | 0.2799 | 0.0484 | 0.1684 | 1.47 |

Drift 0.5 has the lowest CRPS (2.796 vs 2.861 with no drift) and brings the 80% range to 79.5% (from 70.9%: the current sim is overconfident about final records). It is also better on top-6 (log loss 0.2660 vs 0.2712) but slightly worse on top-10 log loss (0.1404 vs 0.1363) and seed MAE (1.42 vs 1.41).

### Starting uncertainty × drift (proposal only: weights.yaml is not changed)

The starting sd is scaled by the factor shown (weights.yaml game_margin_sd); the best 8 by CRPS:

| Arm | Wins CRPS | 80% range | Top-6 log loss | Top-10 log loss |
|---|---|---|---|---|
| sd x2, drift 0 | 2.793 | 83.2% | 0.2670 | 0.1432 |
| sd x2, drift 0.1 | 2.794 | 82.7% | 0.2670 | 0.1437 |
| sd x1.5, drift 0.4 | 2.795 | 81.2% | 0.2674 | 0.1419 |
| sd x1.5, drift 0.3 | 2.795 | 78.9% | 0.2665 | 0.1397 |
| sd x2, drift 0.2 | 2.796 | 83.5% | 0.2680 | 0.1449 |
| sd x1, drift 0.5 | 2.796 | 79.5% | 0.2660 | 0.1404 |
| sd x1.5, drift 0.5 | 2.798 | 83.3% | 0.2683 | 0.1460 |
| sd x0.5, drift 0.6 | 2.798 | 79.4% | 0.2669 | 0.1417 |

Best: sd x2, drift 0 (CRPS 2.793) against 2.796 for drift 0.5 with today's starting sd: a difference of 0.1%. Doubling the starting sd and adding drift do nearly the same job on one season; drift is the one that grows with the horizon, so no change to weights.yaml is proposed.

## 2026-27: the games played since each date (63 start dates, 2026-10-20 … 2026-12-26)

Ratings: the live blend (results + roster, season.yaml team_strength weights) rebuilt for each day from earlier games only (mRAPM refit on earlier stints, minutes from earlier box scores). Scored: each team's wins from that day to the last final game (CRPS, 80% range) and every game's P(home win) by days ahead. Caveat: the blend weights were fitted on this season's games (S19), the same for every arm.

| Arm | Window CRPS | 80% range | Log loss | Brier | 0–7 days | 8–21 days | 22–42 days | 43+ days |
|---|---|---|---|---|---|---|---|---|
| drift 0 | 1.4122 | 81.2% | 0.6687 | 0.2374 | 0.6372 | 0.6519 | 0.6882 | 0.7124 |
| drift 0.1 | 1.4118 | 81.7% | 0.6686 | 0.2374 | 0.6372 | 0.6519 | 0.6881 | 0.7122 |
| drift 0.2 | 1.4098 | 81.9% | 0.6683 | 0.2373 | 0.6372 | 0.6518 | 0.6877 | 0.7115 |
| drift 0.3 | 1.4071 | 82.3% | 0.6680 | 0.2372 | 0.6372 | 0.6517 | 0.6871 | 0.7104 |
| drift 0.4 | 1.4039 | 83.4% | 0.6675 | 0.2370 | 0.6372 | 0.6515 | 0.6863 | 0.7090 |
| drift 0.5 | 1.4003 | 84.1% | 0.6669 | 0.2368 | 0.6372 | 0.6513 | 0.6854 | 0.7073 |
| drift 0.6 | 1.3965 | 85.3% | 0.6662 | 0.2365 | 0.6371 | 0.6511 | 0.6843 | 0.7055 |
| drift 0.8 | 1.3903 | 86.8% | 0.6648 | 0.2360 | 0.6371 | 0.6506 | 0.6820 | 0.7018 |
| drift 1 | 1.3865 | 88.0% | 0.6634 | 0.2354 | 0.6371 | 0.6500 | 0.6797 | 0.6983 |

Games per horizon (over all start dates, overlapping): 0–7 days 3,299, 8–21 days 4,726, 22–42 days 4,693, 43+ days 2,091.

Out of sample, drift 0.5 beats no drift: window CRPS 1.4003 vs 1.4122, log loss 0.6669 vs 0.6687, Brier 0.2368 vs 0.2374; the gain grows with the horizon. Larger drifts score better still on 2026-27 (its windows are at most ~9 weeks), but 2025-26's whole-season test picks 0.5.

## Return dates: 12 days with a cached ESPN injury report (2026-12-10 … 2026-12-26)

ESPN gives every listed player an expected return date (a structured field; no news text is stored). Three ways to use it, against the same days without it. 'Outs until return': a player ruled out today is off his team's roster rating until that date. 'Absent rejoin': a player missing more than roster_days (so not in today's roster rating) is added back on that date. Small sample: the start dates overlap and share most games.

| Arm | Window CRPS | Log loss | Brier | 0–7 days | 8–21 days | Log loss half 1 | Log loss half 2 |
|---|---|---|---|---|---|---|---|
| drift 0 | 0.6728 | 0.6649 | 0.2366 | 0.6525 | 0.6950 | 0.6639 | 0.6672 |
| drift 0 + absent rejoin only | 0.6748 | 0.6661 | 0.2372 | 0.6529 | 0.6982 | 0.6650 | 0.6685 |
| drift 0 + outs + absent rejoin | 0.6733 | 0.6656 | 0.2369 | 0.6523 | 0.6980 | 0.6644 | 0.6683 |
| drift 0 + outs until return | 0.6710 | 0.6643 | 0.2364 | 0.6518 | 0.6947 | 0.6632 | 0.6669 |
| drift 0.5 | 0.6724 | 0.6647 | 0.2365 | 0.6525 | 0.6943 | 0.6636 | 0.6671 |
| drift 0.5 + absent rejoin only | 0.6744 | 0.6658 | 0.2371 | 0.6528 | 0.6974 | 0.6647 | 0.6685 |
| drift 0.5 + outs + absent rejoin | 0.6730 | 0.6654 | 0.2368 | 0.6523 | 0.6972 | 0.6641 | 0.6682 |
| drift 0.5 + outs until return | 0.6708 | 0.6641 | 0.2363 | 0.6518 | 0.6940 | 0.6629 | 0.6668 |

Only 'outs until return' wins, on both halves of the days. Adding long-absent players back loses on both (possible reasons, not tested: minutes restrictions on return, dates that slip, absences that were not injuries). The variant was chosen on these same days (one choice out of three, no fitted values).

## Preseason prior (opening roster + age curve)

The game-results rating (M1) starts each season from a prior. Today: carryover × last season's final rating. Tested: + preseason_weight × the opening roster's strength (last season's RAPM o + d plus the age-curve change from win_drivers.yaml surplus.aging, weighted by last season's minutes per game; opening rosters = each player's team in his first game in the season's first 14 days). Walk-forward M1 predictions of every 2026-27 game; weights picked on games before 2026-11-01 (as the carry-over was), tested on the rest.

| Last season | Preseason | Log loss (tune) | Log loss (test) | Brier (test) | Log loss (all) |
|---|---|---|---|---|---|
| 0.00 | 1.00 | 0.6177 | 0.6477 | 0.2259 | 0.6421 |
| 0.25 | 0.75 | 0.6186 | 0.6466 | 0.2254 | 0.6413 |
| 0.25 | 1.00 | 0.6191 | 0.6499 | 0.2264 | 0.6441 |
| 0.50 | 0.50 | 0.6222 | 0.6458 | 0.2251 | 0.6413 |
| 0.00 | 0.75 | 0.6224 | 0.6451 | 0.2252 | 0.6408 |
| 0.50 | 0.75 | 0.6225 | 0.6491 | 0.2260 | 0.6440 |
| 0.75 | 0.00 | 0.6336 | 0.6426 | 0.2240 | 0.6409 |

The tuned pick (last season 0, preseason 1) helps the opening weeks a lot (log loss 0.6177 vs 0.6336) but loses to today's prior after them (0.6477 vs 0.6426): the prior's weight does not fade fast enough once results arrive. It stays off; a prior that fades with games played is in BACKLOG.

## Reproduce

`uv run nba sim backtest` (about 4 min; `--no-grid` skips the proposal grid). Return dates need the local ESPN cache (data/raw/espn/<date>/), so that section runs on the PC only.
