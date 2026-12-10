# Front Office preset: out-of-sample report

Fit on 2026-12-09 by `nba studio fit`. Target: a roster's next-season team net rating, predicted from this season's minutes-weighted Best Player scores. Each row's fitted r uses weights fit on the *other* season pairs only (leave-one-season-out), so it is out of sample.

## Block weights

| Block | Our default | Front Office |
|---|---:|---:|
| Offense | 0.350 | 0.586 |
| Defense | 0.200 | 0.312 |
| Impact | 0.350 | 0.050 |
| Workload | 0.100 | 0.052 |

## Next-season team net rating, correlation r

| Season -> next | Default | Front Office (out of sample) | Gain |
|---|---:|---:|---:|
| 2017-18 -> 2018-19 | 0.850 | 0.846 | -0.003 |
| 2018-19 -> 2019-20 | 0.775 | 0.749 | -0.026 |
| 2019-20 -> 2020-21 | 0.804 | 0.817 | +0.013 |
| 2020-21 -> 2021-22 | 0.660 | 0.658 | -0.002 |
| 2021-22 -> 2022-23 | 0.747 | 0.768 | +0.022 |
| 2022-23 -> 2023-24 | 0.811 | 0.802 | -0.009 |
| 2023-24 -> 2024-25 | 0.814 | 0.834 | +0.020 |
| 2024-25 -> 2025-26 | 0.786 | 0.782 | -0.004 |
| **Mean** | **0.781** | **0.782** | **+0.001** |

## Conclusion

The fit does not beat the hand-set weights out of sample (difference < 0.01), so config/weights.yaml stays as it is. Front Office is offered on the Weights Studio page as a lens, not a replacement.

Caveat: past seasons have no RAPM or DARKO, so the 'impact' block there is box-score based, which is why the fit gives it little weight. This says more about history's data than about today's impact block.
