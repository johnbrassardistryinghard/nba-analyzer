# Games page — out-of-sample check (game odds and player props)

## Game odds: 326 games 2026-10-23 → 2026-12-08, scored on the 154 from 2026-11-15

Each game is predicted from the snapshot of its own date (stats through the night before). No injury information exists for past games, so these numbers are for full-strength teams; the live page also removes players ruled out on ESPN's injury report.

| model | Brier | log loss | picks right |
|---|---|---|---|
| **model** (Φ(margin / 12.5), b2b 1.5) | **0.228** | **0.647** | 57.1% |
| better record wins (0.5 + win% difference) | 0.233 | 0.669 | 61.0% |
| home team, at the first-half home win rate (51.7%) | 0.251 | 0.694 | 49.4% |

- Margin: RMSE **12.75** points vs 13.43 for "pick'em"; actual vs predicted margin slope 1.05 (1 = the spread is the right size).
- Total: MAE **15.2** points vs 15.4 for the league-average total (bias -2.4). Totals carry little signal beyond the league average.
- Back-to-back: this season's estimate +1.9 ± 1.7 points (72 games with one team on a second night); config keeps 1.5.
- Home court: home teams did -1.2 points per game worse than the model's home edge (weights.yaml `home_court_points`; owner-approved, not changed: one season's half is noisy).

Margin SD sensitivity (test-half log loss; the SD was not fitted: this season's first half is too small and gave 7.8 or 17.6 depending on the method):

| SD | 9 | 10.5 | 12 | 12.5 | 13 | 14.5 | 16 |
|---|---|---|---|---|---|---|---|
| log loss | 0.6521 | 0.6480 | 0.6470 | 0.6470 | 0.6471 | 0.6481 | 0.6495 |

Calibration (favourite's probability, test half):

| bin | games | predicted | favourite won |
|---|---|---|---|
| 50%–60% | 67 | 54.1% | 44.8% |
| 60%–70% | 52 | 63.9% | 59.6% |
| 70%–80% | 34 | 74.0% | 76.5% |
| 80%–100% | 1 | 82.8% | 100.0% |

## Player props: walk-forward from the game log, scored from 2026-11-19 (2495 player-games)

Each player-game is predicted from the player's earlier games only (games he played). The baseline is his season average to date; the 'line' for the over/under check is that average as x.5, a stand-in for a sportsbook line (none are available for past games).

| stat | MAE model | MAE season avg | 80% range covers | Brier P(over) | Brier 50/50 | dispersion |
|---|---|---|---|---|---|---|
| PTS | 4.50 | 4.51 | 83.0% | 0.248 | 0.250 | 3.56 |
| REB | 1.85 | 1.86 | 87.6% | 0.247 | 0.250 | 1.53 |
| AST | 1.32 | 1.33 | 90.5% | 0.244 | 0.250 | 1.42 |
| FG3M | 0.90 | 0.90 | 93.6% | 0.210 | 0.250 | 1.36 |
| PRA | 5.81 | 5.82 | 81.5% | 0.249 | 0.250 | 3.58 |

Honest reading: from box scores alone the projection is about as good as the season average (a fraction of a percent better). The real edge on props is minutes and news (who sits, who starts), which the page handles only through ESPN's injury statuses. Ranges cover a bit more than 80% because counts are whole numbers.

PTS calibration (P(over the season-average line)):

| bin | n | predicted | went over |
|---|---|---|---|
| 0%–35% | 247 | 30.3% | 40.1% |
| 35%–45% | 1279 | 41.2% | 43.2% |
| 45%–55% | 945 | 48.0% | 51.9% |
| 55%–65% | 24 | 56.7% | 54.2% |
| 65%–100% | 0 | — | — |

Settings grid (MAE ratio vs season average, mean over PTS/REB/AST/3PM; chosen on the train half):

| minutes half-life | rate half-life | rate k (min) | opp defense | train | test |
|---|---|---|---|---|---|
| 5 | 1000 | 0 | no | 0.9986 | 0.9995 |
| 5 | 40 | 0 | no | 0.9987 | 0.9992 |
| 5 | 1000 | 0 | yes | 0.9988 | 0.9987 |
| 3 | 1000 | 0 | no | 0.9988 | 1.0009 |
| 5 | 40 | 0 | yes | 0.9988 | 0.9984 |
| 3 | 40 | 0 | no | 0.9988 | 1.0007 |
| 3 | 1000 | 0 | yes | 0.9989 | 1.0001 |
| 10 | 1000 | 0 | no | 0.9989 | 0.9991 |
| … worst | | | | 1.0399 | 1.0295 |
