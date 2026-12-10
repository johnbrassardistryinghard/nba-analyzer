# Trade machine — calibration and out-of-sample check

## Calibration (latest snapshot, 2026-12-09)

- replacement level = **-0.98** (minutes-weighted impact outside each team's top 9)
- team net rating ≈ **1.36** × strength (r = 0.93, 30 teams)

## Out of sample: does a change in who plays predict a change in results? (midpoint 2026-11-14)

Impacts, replacement level and slope frozen at the midpoint snapshot. For each team, strength from first-half minutes vs second-half minutes (injuries, rotation changes, trades) predicts the change in average margin between the halves.

- midpoint fit: replacement -0.50, slope 0.93 (r 0.98)
- predicted vs actual change in margin: **r = 0.49** over 30 teams
- RMSE 5.65 points per game (model) vs 6.20 (predict no change)

| team | strength 1st half | strength 2nd half | predicted Δ margin | actual Δ margin |
|---|---|---|---|---|
| SAS | +19.49 | +16.25 | -3.0 | -5.3 |
| POR | +11.71 | +9.26 | -2.3 | -4.7 |
| DET | +9.79 | +7.38 | -2.2 | -5.5 |
| MIN | +17.54 | +15.54 | -1.9 | -8.2 |
| GSW | +6.55 | +5.09 | -1.4 | -12.5 |
| NYK | +6.90 | +5.58 | -1.2 | -6.4 |
| PHI | +3.51 | +2.21 | -1.2 | -0.3 |
| LAC | -3.15 | -4.14 | -0.9 | -0.6 |
| NOP | -7.41 | -8.19 | -0.7 | +6.1 |
| IND | -1.09 | -1.76 | -0.6 | +1.6 |
| CHA | -9.73 | -10.40 | -0.6 | +7.0 |
| HOU | +14.15 | +13.53 | -0.6 | +1.1 |
| LAL | +14.13 | +13.66 | -0.4 | -5.2 |
| OKC | +7.73 | +7.96 | +0.2 | -4.9 |
| WAS | -5.15 | -4.89 | +0.2 | -1.1 |
| BOS | +13.11 | +13.44 | +0.3 | -5.2 |
| TOR | +2.83 | +3.17 | +0.3 | -0.6 |
| MIA | -0.35 | +0.29 | +0.6 | +6.6 |
| DEN | +5.83 | +6.49 | +0.6 | -3.0 |
| MEM | +8.52 | +9.36 | +0.8 | -3.5 |
| UTA | -5.68 | -4.68 | +0.9 | +12.8 |
| ATL | +2.54 | +3.80 | +1.2 | +3.0 |
| MIL | -10.97 | -9.58 | +1.3 | +10.0 |
| DAL | +4.75 | +6.19 | +1.3 | -3.9 |
| CLE | +3.03 | +4.55 | +1.4 | -3.9 |
| ORL | -0.99 | +0.80 | +1.7 | +6.9 |
| PHX | -2.24 | -0.38 | +1.7 | +5.3 |
| CHI | -8.72 | -6.80 | +1.8 | +13.7 |
| SAC | -8.12 | -6.09 | +1.9 | -0.6 |
| BKN | -2.26 | +0.16 | +2.2 | -1.9 |
