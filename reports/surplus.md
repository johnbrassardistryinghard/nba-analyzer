# Most underpaid players: two seasons, age-adjusted (2026-12-29)

Owner choices 2026-12-16: this season and last (a minute this season counts 2x, last season 1x), rookie-scale and minimum deals in their own list, age-adjusted. Since 2026-12-30 the rating is the site's impact rating; the blend has no history, so last season's is rebuilt from its BPM and RAPM (-0.06 +0.43 BPM +0.36 RAPM, the weights that best rebuild this season's blend). Dollars use the site's price of a win ($6.0M); model/surplus.py.

## Pull toward a typical player

Last season's rating, shrunk toward r0 with k minutes, predicting this season's (428 players, weights = this season's minutes): best **k = 891 minutes**, **r0 = -0.47**, weighted MSE 2.117 (no shrinkage, k = 100: 2.423).

## Age curve

Source: BBRef BPM, back-to-back seasons 2005-2026 (6837 pairs). g(a) = -0.111 -0.1263 (a - 27) +0.00923 (a - 27)^2, flat outside 20-36.
 The story uses 0.74 of it: the impact rating is less spread out than BPM.
| Age | Mean change | Curve |
|---:|---:|---:|
| 20 | +1.17 | +1.23 |
| 21 | +1.11 | +0.98 |
| 22 | +0.85 | +0.75 |
| 23 | +0.53 | +0.54 |
| 24 | +0.17 | +0.35 |
| 25 | +0.24 | +0.18 |
| 26 | -0.08 | +0.02 |
| 27 | -0.11 | -0.11 |
| 28 | -0.14 | -0.23 |
| 29 | -0.37 | -0.33 |
| 30 | -0.28 | -0.41 |
| 31 | -0.51 | -0.47 |
| 32 | -0.40 | -0.51 |
| 33 | -0.54 | -0.54 |
| 34 | -0.60 | -0.54 |
| 35 | -0.46 | -0.53 |
| 36 | -0.36 | -0.50 |
| 37 | -0.87 | -0.50 |
| 38 | -0.92 | -0.50 |

## Most underpaid, veteran contracts

| Player | Team | Age | Talent | Age adj | Wins pace | Worth | Salary | Surplus |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Shai Gilgeous-Alexander | OKC | 28 | +5.25 | -0.24 | 12.8 | $78.0M | $40.8M | $37.2M |
| Nikola Jokić | DEN | 31 | +6.13 | -0.38 | 15.6 | $94.9M | $59.0M | $35.9M |
| Deni Avdija | POR | 25 | +1.98 | +0.02 | 7.1 | $44.0M | $13.1M | $30.9M |
| Dyson Daniels | ATL | 23 | +2.01 | +0.26 | 7.8 | $47.9M | $25.0M | $22.9M |
| Day'Ron Sharpe | BKN | 25 | +1.31 | +0.02 | 4.7 | $29.6M | $10.0M | $19.6M |
| Julian Champagnie | SAS | 25 | +1.13 | +0.02 | 5.1 | $31.8M | $13.9M | $17.9M |
| Paul Reed | DET | 27 | +1.47 | -0.17 | 3.7 | $23.4M | $5.6M | $17.8M |
| Ryan Rollins | MIL | 24 | +0.24 | +0.13 | 3.3 | $21.1M | $4.0M | $17.1M |
| Payton Pritchard | BOS | 28 | +0.77 | -0.24 | 3.7 | $23.5M | $7.8M | $15.8M |
| Daniss Jenkins | DET | 25 | -0.29 | +0.02 | 3.1 | $19.7M | $4.0M | $15.7M |
| Collin Gillespie | PHX | 27 | +1.54 | -0.17 | 4.1 | $25.7M | $10.7M | $15.0M |
| Landry Shamet | NYK | 29 | +0.52 | -0.30 | 3.1 | $19.8M | $5.4M | $14.5M |
| Derrick White | BOS | 32 | +2.90 | -0.40 | 7.2 | $44.8M | $30.3M | $14.5M |
| Davion Mitchell | MIA | 28 | +0.48 | -0.24 | 4.2 | $26.7M | $12.4M | $14.3M |
| Nickeil Alexander-Walker | ATL | 28 | +0.71 | -0.24 | 4.4 | $27.8M | $14.4M | $13.4M |

## Rookie-scale and minimum deals

| Player | Team | Age | Talent | Age adj | Wins pace | Worth | Salary | Surplus |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | 22 | +6.49 | +0.40 | 14.1 | $85.8M | $16.9M | $69.0M |
| Cooper Flagg | DAL | 20 | +1.90 | +0.72 | 8.9 | $54.6M | $14.5M | $40.1M |
| Amen Thompson | HOU | 23 | +1.74 | +0.26 | 7.0 | $43.6M | $12.3M | $31.4M |
| Cedric Coward | MEM | 23 | +1.36 | +0.26 | 5.8 | $36.3M | $6.0M | $30.3M |
| Stephon Castle | SAS | 22 | +1.36 | +0.40 | 6.5 | $40.2M | $10.0M | $30.2M |
| Ausar Thompson | DET | 23 | +1.74 | +0.26 | 6.5 | $40.3M | $11.1M | $29.2M |
| Cam Spencer | MEM | 26 | +1.37 | -0.08 | 4.9 | $30.9M | $2.4M | $28.5M |
| Neemias Queta | BOS | 27 | +2.20 | -0.17 | 4.9 | $30.6M | $2.7M | $27.9M |
| Donovan Clingan | POR | 22 | +1.31 | +0.40 | 5.7 | $35.3M | $7.5M | $27.8M |
| Moussa Diabaté | CHA | 24 | +1.19 | +0.13 | 4.5 | $28.1M | $2.5M | $25.6M |
| Brandin Podziemski | GSW | 23 | +0.45 | +0.26 | 4.8 | $30.0M | $5.7M | $24.3M |
| Ajay Mitchell | OKC | 24 | +1.21 | +0.13 | 4.2 | $26.8M | $2.9M | $24.0M |
| VJ Edgecombe | PHI | 21 | +0.29 | +0.55 | 5.3 | $33.2M | $11.7M | $21.5M |
| Dylan Harper | SAS | 20 | +1.29 | +0.72 | 5.5 | $34.4M | $13.0M | $21.4M |
| LeBron James | PHI | 41 | +0.91 | -0.37 | 3.5 | $22.5M | $3.9M | $18.6M |

## Robustness: change one choice at a time

| Version | Our #1's rank | Our #1's surplus | Our top 10 still in top 10 |
|---|---:|---:|---:|
| Our model | 1 | $37.2M | 10 |
| Both seasons count the same | 1 | $37.3M | 9 |
| This season only | 4 | $18.3M | 7 |
| Twice the pull toward typical | 1 | $28.1M | 10 |
| Half the pull toward typical | 2 | $43.0M | 9 |
| No age adjustment | 2 | $39.9M | 8 |
| A win costs 20% less | 2 | $21.9M | 10 |
| A win costs 20% more | 2 | $52.6M | 8 |
| Bench level 0.5 points higher | 1 | $31.7M | 9 |
| Bench level 0.5 points lower | 1 | $42.7M | 10 |
| Box-score formula instead of the impact rating | 4 | $25.8M | 6 |
