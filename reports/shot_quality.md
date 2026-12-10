# Shot quality — out-of-sample check

Split by date: games 2026-10-20 … 2026-11-13 vs 2026-11-14 … 2026-12-08. Each half is scored against its own league zone FG%.

## Players (n = 205, ≥ 50.0 zone FGA in each half; mean 112 FGA per half)

| metric | split-half r |
|---|---|
| shot selection (xeFG − league) | 0.846 |
| shot making (eFG − xeFG, unshrunk) | 0.126 |
| eFG% (zones) | 0.210 |

Implied making shrinkage k = FGA·(1−r)/r = **780 FGA** (config `shot_quality.making_k_fga` = 780).

### Predicting second-half eFG% (FGA-weighted)

| predictor (first half) | r | RMSE |
|---|---|---|
| first-half eFG | 0.199 | 0.0876 |
| first-half xeFG (selection only) | 0.324 | 0.0683 |
| first-half xeFG + shrunk making | 0.354 | 0.0673 |

k is estimated on this same split, so the shrunk-making row is mildly in-sample; the selection-only row has no fitted parameter. Shot making is mostly noise at this sample size, which is why the site shows it shrunk.

## Teams (30)

| metric | offense | defense (allowed) |
|---|---|---|
| shot_selection | 0.636 | 0.505 |
| shot_making_raw | 0.038 | 0.331 |
| efg_zones | -0.004 | 0.350 |
