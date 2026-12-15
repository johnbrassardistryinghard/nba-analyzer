# Win drivers (2026-12-15)

Which team stats produce wins, from **892 team-seasons** (1996-97 to 2025-26, Basketball-Reference league pages). Target: net rating (points per 100 possessions). Features: the four factors on both ends, each minus that season's league average. Points, ORtg, DRtg, MOV and SRS are left out because they are the target restated.

- The eight factors explain **R² = 0.986** of net rating (in sample). Out of sample (leave one season out) the error is **0.59 points** of net rating, against 4.85 for guessing average.
- **2.51 wins per point of net rating** over 82 games (wins = 41.0 + 2.51 x net).

## The price of each factor

Per SD = net-rating points for a team one standard deviation better than average on that factor (how much the factor separates teams). Per +1 point = net-rating points for one percentage point.
Share of R² = Shapley (dominance) share: how much of the team-to-team spread each factor explains. Boosting = permutation importance of a gradient-boosting model on held-out seasons (rise in MSE).

| Factor | Per +1 point | 95% CI | Per SD | Wins per SD | Share of R² | Boosting | VIF |
|---|---:|---:|---:|---:|---:|---:|---:|
| Shooting (eFG%) | +1.48 | +1.46 to +1.51 | +2.65 | +6.7 | 36% | 41% | 1.30 |
| Turnovers (TOV%) | -1.44 | -1.48 to -1.39 | -1.34 | -3.4 | 10% | 9% | 1.12 |
| Offensive rebounding (ORB%) | +0.47 | +0.45 to +0.48 | +1.09 | +2.7 | 3% | 5% | 1.10 |
| Free throws (FT/FGA) | +0.30 | +0.28 to +0.31 | +0.65 | +1.6 | 3% | 2% | 1.10 |
| Opponent shooting (opp eFG%) | -1.45 | -1.48 to -1.42 | -2.23 | -5.6 | 32% | 33% | 1.39 |
| Forcing turnovers (opp TOV%) | +1.30 | +1.26 to +1.34 | +1.34 | +3.4 | 5% | 7% | 1.20 |
| Defensive rebounding (DRB%) | +0.43 | +0.41 to +0.46 | +0.72 | +1.8 | 8% | 2% | 1.29 |
| Opponent free throws (opp FT/FGA) | -0.29 | -0.30 to -0.27 | -0.65 | -1.6 | 3% | 1% | 1.30 |

**Against Dean Oliver's weights.** Offense only, share of the per-SD effect: shooting 46% (Oliver 40%), turnovers 23% (Oliver 25%), offensive rebounding 19% (Oliver 20%), free throws 11% (Oliver 15%).

## Out-of-sample error (net rating points, RMSE)

Leave one season out: fit on every other season, score the held-out one. Forward: fit only on earlier seasons (from the 11th season on).

| Model | Leave one season out | Forward | In wins (LOSO) |
|---|---:|---:|---:|
| League average (no model) | 4.85 | 4.89 | 12.2 |
| Oliver's fixed weights, one fitted scale | 0.81 | 0.79 | 2.0 |
| OLS on the eight factors (published) | 0.59 | 0.60 | 1.5 |
| Ridge | 0.59 | 0.60 | 1.5 |
| Lasso | 0.59 | 0.60 | 1.5 |
| Gradient boosting | 1.08 | 1.21 | 2.7 |

Adding style (3-point attempt rate, free-throw attempt rate, pace, opponent 3-point attempt rate) to the eight factors: LOSO RMSE 0.43 vs 0.59. Style changes how a team gets its factors, not what the factors are worth.

## Has the price changed? (rolling 5-season windows, points per SD)

| Seasons ending | Shooting | Turnovers | Offensive rebounding | Free throws | Opponent shooting | Forcing turnovers | Defensive rebounding | Opponent free throws | R² |
|---|---|---|---|---|---|---|---|---|---|
| 2001 | +2.77 | -1.33 | +0.91 | +0.76 | -2.38 | +1.67 | +0.79 | -0.95 | 0.990 |
| 2002 | +2.73 | -1.37 | +0.96 | +0.77 | -2.29 | +1.64 | +0.73 | -0.90 | 0.990 |
| 2003 | +2.61 | -1.51 | +0.96 | +0.74 | -2.15 | +1.50 | +0.66 | -0.82 | 0.989 |
| 2004 | +2.42 | -1.53 | +0.92 | +0.69 | -2.03 | +1.43 | +0.68 | -0.74 | 0.988 |
| 2005 | +2.39 | -1.50 | +0.92 | +0.70 | -2.03 | +1.38 | +0.65 | -0.71 | 0.984 |
| 2006 | +2.32 | -1.58 | +0.98 | +0.74 | -2.14 | +1.30 | +0.71 | -0.71 | 0.983 |
| 2007 | +2.31 | -1.59 | +0.95 | +0.75 | -2.21 | +1.23 | +0.76 | -0.68 | 0.980 |
| 2008 | +2.45 | -1.50 | +1.01 | +0.78 | -2.35 | +1.20 | +0.75 | -0.71 | 0.983 |
| 2009 | +2.44 | -1.44 | +0.97 | +0.72 | -2.31 | +1.16 | +0.80 | -0.70 | 0.984 |
| 2010 | +2.51 | -1.42 | +0.99 | +0.73 | -2.31 | +1.16 | +0.82 | -0.71 | 0.987 |
| 2011 | +2.56 | -1.35 | +0.99 | +0.74 | -2.28 | +1.15 | +0.78 | -0.65 | 0.988 |
| 2012 | +2.61 | -1.32 | +1.00 | +0.75 | -2.35 | +1.26 | +0.74 | -0.66 | 0.990 |
| 2013 | +2.61 | -1.19 | +1.02 | +0.76 | -2.32 | +1.23 | +0.73 | -0.61 | 0.989 |
| 2014 | +2.77 | -1.15 | +1.07 | +0.77 | -2.37 | +1.26 | +0.66 | -0.59 | 0.988 |
| 2015 | +2.88 | -1.24 | +1.10 | +0.73 | -2.35 | +1.25 | +0.62 | -0.58 | 0.987 |
| 2016 | +2.91 | -1.26 | +1.16 | +0.68 | -2.35 | +1.30 | +0.71 | -0.56 | 0.985 |
| 2017 | +2.98 | -1.27 | +1.19 | +0.64 | -2.23 | +1.23 | +0.70 | -0.56 | 0.985 |
| 2018 | +2.85 | -1.31 | +1.11 | +0.60 | -2.18 | +1.20 | +0.72 | -0.59 | 0.985 |
| 2019 | +2.73 | -1.34 | +1.08 | +0.61 | -2.13 | +1.19 | +0.72 | -0.55 | 0.987 |
| 2020 | +2.53 | -1.23 | +1.05 | +0.60 | -2.20 | +1.20 | +0.71 | -0.53 | 0.986 |
| 2021 | +2.63 | -1.26 | +0.98 | +0.55 | -2.10 | +1.18 | +0.64 | -0.52 | 0.987 |
| 2022 | +2.57 | -1.23 | +0.93 | +0.52 | -2.15 | +1.20 | +0.63 | -0.48 | 0.987 |
| 2023 | +2.63 | -1.23 | +1.03 | +0.53 | -2.09 | +1.35 | +0.59 | -0.51 | 0.988 |
| 2024 | +2.75 | -1.25 | +1.14 | +0.50 | -2.13 | +1.33 | +0.53 | -0.50 | 0.987 |
| 2025 | +2.87 | -1.27 | +1.21 | +0.40 | -2.04 | +1.40 | +0.62 | -0.47 | 0.989 |
| 2026 | +2.69 | -1.22 | +1.36 | +0.46 | -2.10 | +1.45 | +0.69 | -0.53 | 0.989 |

## This season: factors vs record

First-half factors priced by this model, first-half win% and first-half margin, each correlated with second-half margin per game (30 teams, split 2026-11-16): factors r = 0.57, record r = 0.55, margin r = 0.58.

**Honest limits.** The four factors are close to an accounting identity for points per possession, so a high R² is expected; the useful output is the relative price of each factor. Prices are averages over teams: they say what a factor has been worth, not what one more offensive rebound is worth to a team built around avoiding them.
