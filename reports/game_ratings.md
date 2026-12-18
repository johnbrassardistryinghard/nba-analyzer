# Game ratings v2 — tuned on 2025-26, tested on 2026-27

Team rating = weighted ridge on margin per 100 possessions from final games (ESPN box scores), adjusted for opponents and recency, with fixed home-edge and back-to-back offsets (2 and 1.5 points, as configured) and a pull toward a share of last season's final rating. Every game is predicted from games before its day (walk-forward).

**Verdict: the new rating wins on both log loss and Brier, so it is live** (owner rule 2026-12-17).

Caveat: in the latest month (2026-12, 92 games) the published model did better (log loss 0.6587 vs 0.6848); the new rating's gain comes from October and November. Its high-confidence picks are also overconfident (calibration table). Worth watching; M2 (player-based strength) and a refit with more of this season are the next steps.

## 2026-27: out of sample (379 games 2026-10-23 → 2026-12-16)

Settings from 2025-26: half-life 45 d, λ 3 games, margin SD 12; carry-over 0.75 of last season's rating (picked on games before 2026-11-01 only).

| model | log loss | Brier | picks right |
|---|---|---|---|
| **new rating** | 0.6427 | 0.2236 | 65.4% |
| published model (as shipped, SD 12.5) | 0.6487 | 0.2287 | 60.2% |
| better record wins | 0.7028 | 0.2363 | 63.3% |

- Margin RMSE: new 14.61, published 14.56 points.
- 16 opening-night games have no published prediction (some team had no game yet); the new rating covers them through the carry-over prior but they are left out of every table here.

Games from 2026-11-01 on (nothing tuned on them, 307 games):

| model | log loss | Brier | picks right |
|---|---|---|---|
| new rating | 0.6406 | 0.2228 | 65.5% |
| published model | 0.6419 | 0.2254 | 60.6% |
| better record wins | 0.6717 | 0.2290 | 63.5% |

By month:

| month | games | new log loss | published | new picks | published picks |
|---|---|---|---|---|---|
| 2026-10 | 72 | 0.6514 | 0.6778 | 65.3% | 58.3% |
| 2026-11 | 215 | 0.6217 | 0.6346 | 67.4% | 62.8% |
| 2026-12 | 92 | 0.6848 | 0.6587 | 60.9% | 55.4% |

Against the DraftKings line (ESPN feed, stored before tip-off; 53 games):

| | Brier | log loss | margin MAE |
|---|---|---|---|
| new rating | 0.2420 | 0.6810 | 12.70 |
| published model | 0.2331 | 0.6565 | 12.04 |
| market | 0.2330 | 0.6576 | 12.08 |

Far too few games to separate these; it is a reference, not a verdict.

Calibration (favourite's probability):

| bin | games | new: predicted / won | published: predicted / won |
|---|---|---|---|
| 50%–60% | 99 / 199 | 54.9% / 57.6% | 54.5% / 52.8% |
| 60%–70% | 86 / 122 | 65.2% / 58.1% | 63.9% / 63.9% |
| 70%–80% | 84 / 53 | 75.6% / 65.5% | 73.9% / 77.4% |
| 80%–100% | 110 / 5 | 87.5% / 78.2% | 82.4% / 80.0% |

Carry-over share (games before the cut only):

| carry-over | log loss | games |
|---|---|---|
| 0 | 0.6732 | 88 |
| 0.25 | 0.6527 | 88 |
| 0.5 | 0.6409 | 88 |
| 0.75 | 0.6370 | 88 |

## 2025-26: tuning (1235 games, scored from 2025-11-04)

| setting | margin SD | log loss | Brier | picks right | margin RMSE |
|---|---|---|---|---|---|
| **best: half-life 45 d, λ 3** | 12 | 0.5886 | 0.2010 | 69.5% | 14.52 |
| half-life 45 d, λ 2 | 12.5 | 0.5886 | 0.2010 | 69.4% | 14.52 |
| half-life 60 d, λ 3 | 12 | 0.5887 | 0.2010 | 69.8% | 14.53 |
| half-life 60 d, λ 2 | 12.5 | 0.5887 | 0.2010 | 70.0% | 14.53 |
| half-life 45 d, λ 5 | 11 | 0.5888 | 0.2010 | 69.3% | 14.55 |
| half-life 60 d, λ 5 | 11.25 | 0.5888 | 0.2010 | 69.3% | 14.55 |
| half-life 30 d, λ 2 | 12.5 | 0.5890 | 0.2013 | 69.1% | 14.52 |
| half-life 30 d, λ 3 | 12 | 0.5891 | 0.2013 | 68.8% | 14.52 |
| … worst: half-life 10 d, λ 20 | 9 | 0.6273 | 0.2186 | 64.8% | 15.58 |
| published method (rebuilt from results, best SD) | 9 | 0.5921 | 0.2024 | 69.7% | 14.78 |
| published method at SD 12.5 | 12.5 | 0.5999 | 0.2058 | 69.7% | 14.78 |

Sensitivity on 2026-27 (diagnostic only: nothing here was used to choose; published model 0.6487 on all games, 0.6587 from 2026-12-01 (92 games)):

| λ | margin SD | log loss, all | Brier, all | log loss, recent |
|---|---|---|---|---|
| 2 | 12 | 0.6492 | 0.2250 | 0.6862 |
| 2 | 12.5 | 0.6448 | 0.2239 | 0.6818 |
| 2 | 13.5 | 0.6380 | 0.2220 | 0.6748 |
| 3 | 12 | 0.6427 | 0.2236 | 0.6848 |
| 3 | 12.5 | 0.6390 | 0.2225 | 0.6806 |
| 3 | 13.5 | 0.6336 | 0.2209 | 0.6740 |
| 5 | 12 | 0.6374 | 0.2224 | 0.6836 |
| 5 | 12.5 | 0.6346 | 0.2215 | 0.6797 |
| 5 | 13.5 | 0.6305 | 0.2202 | 0.6736 |

Fitted on all of 2025-26 (proposals, not applied): home edge +1.66 ± 0.40 per 100 (config 2), back-to-back +2.01 ± 0.80 (config 1.5).
