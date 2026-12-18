# Lineups: out-of-sample check (2026-12-17)

Games through 2026-11-16 (205 games) predict the 190 games after. RAPM is refit on the earlier games only, so nothing from the later games leaks in. Units need the minutes below in both halves; correlations and errors are weighted by later possessions.

## Five-man units (≥ 15 min in each half, n = 52)

| Predictor of later net rating | r | RMSE (pts / 100) |
|---|---:|---:|
| Earlier raw net rating | 0.36 | 22.7 |
| Players' earlier RAPM (sum) | 0.30 | 19.6 |
| 50/50 blend | 0.38 | 19.4 |
| Players' earlier mRAPM (sum; last season's RAPM as prior) | 0.30 | 19.6 |
| 50/50 blend with mRAPM | 0.38 | 19.7 |

Best predictor here: **50/50 blend**.

## Two-man pairs (≥ 40 min in each half, n = 1027)

| Predictor of later net rating | r | RMSE (pts / 100) |
|---|---:|---:|
| Earlier raw net rating | 0.23 | 15.2 |
| Players' earlier RAPM (sum) | 0.32 | 10.5 |
| 50/50 blend | 0.27 | 12.1 |
| Players' earlier mRAPM (sum; last season's RAPM as prior) | 0.32 | 10.9 |
| 50/50 blend with mRAPM | 0.27 | 12.3 |

Best predictor here: **Players' earlier RAPM (sum)**.

**Honest limits.** Early in the season both halves are small, so these numbers move a lot from day to day. A lineup's raw net rating over a few dozen minutes is mostly noise; that is why the team pages show the RAPM-based expected net next to it.
