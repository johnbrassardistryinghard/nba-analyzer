# Report card: stored picks and props graded against the box scores

Built 2026-12-20. Every prediction here was frozen before tip-off (snapshots/<date>/games.parquet and props.parquet) and is graded against the ESPN box store. Nothing is refitted from these games.

## Picks: 72 games, 2026-12-10 → 2026-12-19

| measure | value |
|---|---|
| picks right | 62.5% |
| Brier | 0.2342 |
| log loss | 0.6601 |
| margin MAE | 11.16 |
| total MAE | 12.37 (bias +2.5) |

### Against the market (72 games with a stored line)

- Margin MAE: model 11.16 vs market 11.35; model closer in 40, market closer in 32.
- Total MAE: model 12.37 vs market 12.44.
- Win probability on 72 games with a moneyline: Brier 0.2342 vs 0.2393, log loss 0.6601 vs 0.6726.
- Model's side vs the market spread (where they differ by ≥ 0.5 points): 38-25-0 (9 games within 0.5). A record this short is mostly noise: 52.4% is break-even at standard prices, and a coin flipped 63 times lands between 38% and 62% 95% of the time.

### Calibration (favourite's probability)

| bin | games | predicted | favourite won |
|---|---|---|---|
| 50%–60% | 48 | 55.1% | 62.5% |
| 60%–70% | 15 | 64.7% | 53.3% |
| 70%–80% | 5 | 73.2% | 80.0% |
| 80%–100% | 4 | 82.6% | 75.0% |

### By day

| date | games | right | Brier |
|---|---|---|---|
| 2026-12-19 | 4 | 4 | 0.163 |
| 2026-12-18 | 12 | 7 | 0.274 |
| 2026-12-17 | 3 | 1 | 0.307 |
| 2026-12-16 | 13 | 9 | 0.211 |
| 2026-12-15 | 2 | 1 | 0.210 |
| 2026-12-14 | 11 | 7 | 0.217 |
| 2026-12-13 | 6 | 5 | 0.201 |
| 2026-12-12 | 8 | 4 | 0.236 |
| 2026-12-10 | 13 | 7 | 0.259 |

## Props: 1,507 player-games graded

490 of 1,997 stored props were for players who did not take the floor (255 listed in the box score as DNP, the rest inactive or not listed); they are not graded. The page lists props for every player with enough games who is not ruled out, so deep bench players are included: those who sat were projected for 11.5 minutes on average, against 22.3 for those who played.

MAE baseline = the player's season average stored with the prop. P(over) is at the page's default line, floor(season average) + 0.5.

| stat | n | MAE | MAE season avg | bias | in range | Brier P(over) | Brier 50/50 | went over |
|---|---|---|---|---|---|---|---|---|
| PTS | 1,507 | 4.44 | 4.47 | +0.10 | 83.2% | 0.250 | 0.250 | 46.9% |
| REB | 1,507 | 1.82 | 1.83 | -0.13 | 88.0% | 0.241 | 0.250 | 44.0% |
| AST | 1,507 | 1.32 | 1.33 | -0.00 | 90.8% | 0.239 | 0.250 | 43.2% |
| FG3M | 1,507 | 0.86 | 0.86 | +0.03 | 93.4% | 0.212 | 0.250 | 38.0% |
| PRA | 1,507 | 5.74 | 5.84 | -0.03 | 81.4% | 0.245 | 0.250 | 47.8% |

PTS: P(over the default line)

| bin | n | predicted | went over |
|---|---|---|---|
| 0%–35% | 179 | 29.9% | 40.2% |
| 35%–45% | 744 | 41.0% | 44.2% |
| 45%–55% | 547 | 48.1% | 51.6% |
| 55%–65% | 35 | 57.1% | 65.7% |
| 65%–100% | 2 | 67.8% | 50.0% |

## Reading it

- This is a live sample of a few weeks: a few dozen games and a couple of thousand props. The walk-forward backtests (reports/games.md, reports/team_strength.md, reports/props_box.md) cover far more games and are what settings are chosen on; this card only checks that the live pipeline behaves like them.
- Each stored pick was made by the team rating that was live that morning (season net ratings until 2026-12-17, game-results ratings on 12-17, the results + roster blend from 12-18); the card grades what the page actually showed.
