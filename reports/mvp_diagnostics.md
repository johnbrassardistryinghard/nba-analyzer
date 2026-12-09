# MVP diagnostics — 2026-12-09

Why our 'who deserves it' ranking (70% Best Player + 30% Most Valuable) and the real MVP vote differ,
and how well a voter model fitted to real ballots predicts the winner. All results are
leave-one-season-out: each season is predicted by a model that never saw it. (The feature set
itself was chosen among three candidates on these same seasons, so treat the numbers as slightly
optimistic.)

## Summary

| | winner hits | top-5 overlap |
|---|---|---|
| Voter model | 7/9 | 0.78 |
| Who deserves it | 2/9 | 0.67 |

## What voters reward (coefficients on within-season z-scores)

| feature | weight |
|---|---|
| Points per game | +0.65 |
| Conference seed | +0.50 |
| BPM | +0.46 |
| VORP (full-season pace) | +0.40 |
| Team win % | +0.38 |
| Best Player score | +0.37 |
| Most Valuable score | +0.34 |
| Best player on his team | +0.21 |

Positive = more of it raises a candidate's vote share, holding the rest equal. Features are
correlated (Best Player, BPM and VORP overlap), so read the group, not one coefficient.

## Season by season

| season | actual | voter model | P(actual) | who deserves it |
|---|---|---|---|---|
| 2017-18 | james harden | james harden ✓ | 85% | anthony davis |
| 2018-19 | giannis antetokounmpo | james harden | 8% | james harden |
| 2019-20 | giannis antetokounmpo | giannis antetokounmpo ✓ | 52% | james harden |
| 2020-21 | nikola jokic | nikola jokic ✓ | 86% | giannis antetokounmpo |
| 2021-22 | nikola jokic | nikola jokic ✓ | 54% | giannis antetokounmpo |
| 2022-23 | joel embiid | nikola jokic | 17% | shai gilgeous alexander |
| 2023-24 | nikola jokic | nikola jokic ✓ | 74% | shai gilgeous alexander |
| 2024-25 | shai gilgeous alexander | shai gilgeous alexander ✓ | 86% | shai gilgeous alexander ✓ |
| 2025-26 | shai gilgeous alexander | shai gilgeous alexander ✓ | 65% | shai gilgeous alexander ✓ |

## Each season explained

### 2017-18: winner **James Harden**

| feature (z within season) | Actual winner: James Harden | Voter model #1: James Harden | 'Who deserves it' #1: Anthony Davis |
|---|---|---|---|
| Best Player score | +2.18 | +2.18 | +2.29 |
| Most Valuable score | +1.83 | +1.83 | +1.84 |
| Points per game | +3.40 | +3.40 | +2.98 |
| Team win % | +1.97 | +1.97 | +0.58 |
| Conference seed | +1.53 | +1.53 | +0.85 |
| BPM | +3.78 | +3.78 | +2.59 |
| VORP (full-season pace) | +4.44 | +4.44 | +3.29 |
| Best player on his team | +2.92 | +2.92 | +2.92 |

Why voters preferred James Harden over our 'deserves' pick Anthony Davis: higher bpm (+3.8 vs +2.6 SD); higher team win % (+2.0 vs +0.6 SD); higher vorp (full-season pace) (+4.4 vs +3.3 SD).

### 2018-19: winner **Giannis Antetokounmpo**

| feature (z within season) | Actual winner: Giannis Antetokounmpo | Voter model #1: James Harden | 'Who deserves it' #1: James Harden |
|---|---|---|---|
| Best Player score | +2.29 | +2.28 | +2.28 |
| Most Valuable score | +1.85 | +1.88 | +1.88 |
| Points per game | +2.76 | +4.22 | +4.22 |
| Team win % | +1.60 | +1.02 | +1.02 |
| Conference seed | +1.59 | +1.13 | +1.13 |
| BPM | +3.81 | +4.03 | +4.03 |
| VORP (full-season pace) | +4.09 | +5.31 | +5.31 |
| Best player on his team | +2.98 | +2.98 | +2.98 |

Why voters preferred Giannis Antetokounmpo over our 'deserves' pick James Harden: higher conference seed (+1.6 vs +1.1 SD); higher team win % (+1.6 vs +1.0 SD); higher best player score (+2.3 vs +2.3 SD).

### 2019-20: winner **Giannis Antetokounmpo**

| feature (z within season) | Actual winner: Giannis Antetokounmpo | Voter model #1: Giannis Antetokounmpo | 'Who deserves it' #1: James Harden |
|---|---|---|---|
| Best Player score | +2.28 | +2.28 | +2.37 |
| Most Valuable score | +1.96 | +1.96 | +2.07 |
| Points per game | +2.91 | +2.91 | +3.71 |
| Team win % | +1.77 | +1.77 | +0.74 |
| Conference seed | +1.56 | +1.56 | +0.87 |
| BPM | +4.23 | +4.23 | +3.57 |
| VORP (full-season pace) | +4.32 | +4.32 | +4.94 |
| Best player on his team | +3.04 | +3.04 | +3.04 |

Why voters preferred Giannis Antetokounmpo over our 'deserves' pick James Harden: higher team win % (+1.8 vs +0.7 SD); higher conference seed (+1.6 vs +0.9 SD); higher bpm (+4.2 vs +3.6 SD).

### 2020-21: winner **Nikola Jokić**

| feature (z within season) | Actual winner: Nikola Jokić | Voter model #1: Nikola Jokić | 'Who deserves it' #1: Giannis Antetokounmpo |
|---|---|---|---|
| Best Player score | +2.07 | +2.07 | +2.31 |
| Most Valuable score | +2.08 | +2.08 | +1.82 |
| Points per game | +2.33 | +2.33 | +2.60 |
| Team win % | +1.11 | +1.11 | +1.01 |
| Conference seed | +1.08 | +1.08 | +1.08 |
| BPM | +4.31 | +4.31 | +3.24 |
| VORP (full-season pace) | +6.09 | +6.09 | +3.64 |
| Best player on his team | +3.16 | +3.16 | +3.16 |

Why voters preferred Nikola Jokić over our 'deserves' pick Giannis Antetokounmpo: higher vorp (full-season pace) (+6.1 vs +3.6 SD); higher bpm (+4.3 vs +3.2 SD); higher most valuable score (+2.1 vs +1.8 SD).

### 2021-22: winner **Nikola Jokić**

| feature (z within season) | Actual winner: Nikola Jokić | Voter model #1: Nikola Jokić | 'Who deserves it' #1: Giannis Antetokounmpo |
|---|---|---|---|
| Best Player score | +2.25 | +2.25 | +2.38 |
| Most Valuable score | +2.01 | +2.01 | +1.88 |
| Points per game | +2.60 | +2.60 | +3.09 |
| Team win % | +0.63 | +0.63 | +0.89 |
| Conference seed | +0.43 | +0.43 | +1.34 |
| BPM | +5.11 | +5.11 | +4.17 |
| VORP (full-season pace) | +6.24 | +6.24 | +4.52 |
| Best player on his team | +3.03 | +3.03 | +3.03 |

Why voters preferred Nikola Jokić over our 'deserves' pick Giannis Antetokounmpo: higher vorp (full-season pace) (+6.2 vs +4.5 SD); higher bpm (+5.1 vs +4.2 SD); higher most valuable score (+2.0 vs +1.9 SD).

### 2022-23: winner **Joel Embiid**

| feature (z within season) | Actual winner: Joel Embiid | Voter model #1: Nikola Jokić | 'Who deserves it' #1: Shai Gilgeous-Alexander |
|---|---|---|---|
| Best Player score | +2.16 | +2.04 | +2.29 |
| Most Valuable score | +1.84 | +2.03 | +1.70 |
| Points per game | +3.07 | +1.77 | +2.81 |
| Team win % | +1.31 | +1.21 | -0.11 |
| Conference seed | +1.12 | +1.59 | -0.53 |
| BPM | +3.34 | +4.73 | +2.64 |
| VORP (full-season pace) | +3.70 | +5.29 | +3.15 |
| Best player on his team | +3.22 | +3.22 | +3.22 |

Why voters preferred Joel Embiid over our 'deserves' pick Shai Gilgeous-Alexander: higher conference seed (+1.1 vs -0.5 SD); higher team win % (+1.3 vs -0.1 SD); higher bpm (+3.3 vs +2.6 SD).

### 2023-24: winner **Nikola Jokić**

| feature (z within season) | Actual winner: Nikola Jokić | Voter model #1: Nikola Jokić | 'Who deserves it' #1: Shai Gilgeous-Alexander |
|---|---|---|---|
| Best Player score | +1.97 | +1.97 | +2.33 |
| Most Valuable score | +1.98 | +1.98 | +1.81 |
| Points per game | +2.01 | +2.01 | +2.59 |
| Team win % | +1.11 | +1.11 | +1.11 |
| Conference seed | +1.41 | +1.41 | +1.41 |
| BPM | +4.52 | +4.52 | +3.04 |
| VORP (full-season pace) | +5.17 | +5.17 | +3.20 |
| Best player on his team | +2.73 | +2.73 | +2.73 |

Why voters preferred Nikola Jokić over our 'deserves' pick Shai Gilgeous-Alexander: higher vorp (full-season pace) (+5.2 vs +3.2 SD); higher bpm (+4.5 vs +3.0 SD); higher most valuable score (+2.0 vs +1.8 SD).

### 2024-25: winner **Shai Gilgeous-Alexander**

| feature (z within season) | Actual winner: Shai Gilgeous-Alexander | Voter model #1: Shai Gilgeous-Alexander | 'Who deserves it' #1: Shai Gilgeous-Alexander |
|---|---|---|---|
| Best Player score | +2.37 | +2.37 | +2.37 |
| Most Valuable score | +1.89 | +1.89 | +1.89 |
| Points per game | +3.21 | +3.21 | +3.21 |
| Team win % | +2.04 | +2.04 | +2.04 |
| Conference seed | +1.50 | +1.50 | +1.50 |
| BPM | +3.90 | +3.90 | +3.90 |
| VORP (full-season pace) | +4.47 | +4.47 | +4.47 |
| Best player on his team | +2.87 | +2.87 | +2.87 |

Our 'deserves' ranking agreed with the voters.

### 2025-26: winner **Shai Gilgeous-Alexander**

| feature (z within season) | Actual winner: Shai Gilgeous-Alexander | Voter model #1: Shai Gilgeous-Alexander | 'Who deserves it' #1: Shai Gilgeous-Alexander |
|---|---|---|---|
| Best Player score | +2.26 | +2.26 | +2.26 |
| Most Valuable score | +1.75 | +1.75 | +1.75 |
| Points per game | +3.17 | +3.17 | +3.17 |
| Team win % | +1.66 | +1.66 | +1.66 |
| Conference seed | +1.49 | +1.49 | +1.49 |
| BPM | +4.08 | +4.08 | +4.08 |
| VORP (full-season pace) | +4.28 | +4.28 | +4.28 |
| Best player on his team | +3.02 | +3.02 | +3.02 |

Our 'deserves' ranking agreed with the voters.
