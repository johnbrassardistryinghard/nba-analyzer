# Lineups: out-of-sample check (2026-12-09)

Games through 2026-11-13 (183 games) predict the 159 games after. RAPM is refit on the earlier games only, so nothing from the later games leaks in. Units need the minutes below in both halves; correlations and errors are weighted by later possessions.

## Five-man units (≥ 15 min in each half, n = 41)

| Predictor of later net rating | r | RMSE (pts / 100) |
|---|---:|---:|
| Earlier raw net rating | 0.29 | 22.1 |
| Players' earlier RAPM (sum) | 0.35 | 18.2 |
| 50/50 blend | 0.34 | 18.7 |

Best predictor here: **Players' earlier RAPM (sum)**.

## Two-man pairs (≥ 40 min in each half, n = 911)

| Predictor of later net rating | r | RMSE (pts / 100) |
|---|---:|---:|
| Earlier raw net rating | 0.24 | 15.4 |
| Players' earlier RAPM (sum) | 0.36 | 10.4 |
| 50/50 blend | 0.29 | 12.1 |

Best predictor here: **Players' earlier RAPM (sum)**.

**Honest limits.** Early in the season both halves are small, so these numbers move a lot from day to day. A lineup's raw net rating over a few dozen minutes is mostly noise; that is why the team pages show the RAPM-based expected net next to it.
