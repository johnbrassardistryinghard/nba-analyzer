# Multi-season RAPM prior (mRAPM): out-of-sample check

Prior: 2025-26 RAPM from ESPN play-by-play (582 players, λ = 2000). mRAPM = this season's ridge with prior mean = scale × last season's O / D (players new to the league: 0). For each cut date the models are fit on this season's stints up to the cut and scored on the next 14 days of stints: possession-weighted mean squared error of points per 100 possessions (lower is better). Stint-level scoring is very noisy, so differences are small in absolute terms; what matters is the ordering and whether it holds at every cut.

| model | through 2026-11-01 | through 2026-11-15 | through 2026-12-01 | pooled |
|---|---|---|---|---|
| intercept only | 5098.2 | 5011.6 | 5288.1 | **5103.6** |
| RAPM (prior 0) | 5082.9 | 5003.9 | 5279.3 | **5092.6** |
| mRAPM, scale 0.25 | 5074.4 | 5002.8 | 5276.3 | **5088.0** |
| mRAPM, scale 0.5 | 5068.2 | 5003.4 | 5274.3 | **5085.3** |
| mRAPM, scale 0.75 | 5064.4 | 5005.7 | 5273.6 | **5084.4** |
| mRAPM, scale 1 | 5062.8 | 5009.7 | 5274.0 | **5085.3** |
| last season alone | 5064.6 | 5009.3 | 5283.7 | **5087.9** |

Chosen: **mRAPM, scale 0.5**, the lowest pooled error among scales that beat pure RAPM at every cut (+7.3 MSE vs pure RAPM pooled; intercept only is +18.3 worse). Lowest pooled overall: mRAPM, scale 0.75 (5084.4), but it loses to pure RAPM at one or more cuts. Config `prev_season_scale` is set from this.

## Stability: values at each cut vs the season-to-date fit

Correlation with the fit on every stint through the latest game (players with ≥ 250 offensive possessions by then). Higher = the early value already pointed where the player ended up. The reference is the pure fit, which contains the cut's own games, so this table leans toward pure RAPM.

| model | through 2026-11-01 | through 2026-11-15 | through 2026-12-01 |
|---|---|---|---|
| RAPM (prior 0) | 0.642 | 0.818 | 0.951 |
| mRAPM, scale 0.25 | 0.671 | 0.805 | 0.931 |
| mRAPM, scale 0.5 | 0.638 | 0.758 | 0.882 |
| mRAPM, scale 0.75 | 0.593 | 0.703 | 0.823 |
| mRAPM, scale 1 | 0.554 | 0.652 | 0.766 |

mRAPM is shown next to RAPM on the site. Rankings still use pure RAPM (impact ensemble, DPOY) until the owner decides otherwise.

Stints through 2026-12-12.
