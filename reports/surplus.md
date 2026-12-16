# Most underpaid players: two seasons, age-adjusted (2026-12-16)

Owner choices 2026-12-16: this season and last (a minute this season counts 2x, last season 1x), rookie-scale and minimum deals in their own list, age-adjusted. Ratings are the player formula's (net points per 100 possessions); model/surplus.py.

## Pull toward a typical player

Last season's rating, shrunk toward r0 with k minutes, predicting this season's (425 players, weights = this season's minutes): best **k = 1995 minutes**, **r0 = +0.07**, weighted MSE 2.737 (no shrinkage, k = 100: 3.625).

## Age curve

Source: BBRef BPM, back-to-back seasons 2005-2026 (6837 pairs). g(a) = -0.111 -0.1263 (a - 27) +0.00923 (a - 27)^2, flat outside 20-36.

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
| Dyson Daniels | ATL | 23 | +2.31 | +0.35 | 5.4 | $59.9M | $25.0M | $34.9M |
| Derrick White | BOS | 32 | +3.25 | -0.54 | 5.0 | $55.0M | $30.3M | $24.7M |
| Landry Shamet | NYK | 29 | +1.57 | -0.41 | 2.5 | $28.9M | $5.4M | $23.5M |
| Daniss Jenkins | DET | 25 | +0.83 | +0.02 | 2.3 | $26.4M | $4.0M | $22.4M |
| Jonathan Kuminga | MIN | 24 | +0.83 | +0.18 | 2.5 | $28.2M | $6.1M | $22.2M |
| Shai Gilgeous-Alexander | OKC | 28 | +3.05 | -0.33 | 5.6 | $62.3M | $40.8M | $21.5M |
| Collin Gillespie | PHX | 27 | +1.74 | -0.23 | 2.8 | $31.3M | $10.7M | $20.6M |
| Ryan Rollins | MIL | 24 | +0.98 | +0.18 | 2.1 | $24.0M | $4.0M | $20.0M |
| Davion Mitchell | MIA | 28 | +1.33 | -0.33 | 2.9 | $32.4M | $12.4M | $20.0M |
| Ayo Dosunmu | MIN | 26 | +1.55 | -0.11 | 3.4 | $38.4M | $19.3M | $19.0M |
| Day'Ron Sharpe | BKN | 25 | +1.08 | +0.02 | 2.2 | $25.1M | $10.0M | $15.1M |
| Ty Jerome | MEM | 29 | +1.81 | -0.41 | 2.1 | $24.0M | $9.2M | $14.8M |
| Paul Reed | DET | 27 | +1.24 | -0.23 | 1.7 | $20.1M | $5.6M | $14.5M |
| Jabari Smith Jr. | HOU | 23 | +1.07 | +0.35 | 3.4 | $37.8M | $23.6M | $14.2M |
| Tyrese Maxey | PHI | 26 | +2.29 | -0.11 | 4.8 | $53.6M | $40.8M | $12.8M |

## Rookie-scale and minimum deals

| Player | Team | Age | Talent | Age adj | Wins pace | Worth | Salary | Surplus |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | 22 | +5.28 | +0.54 | 9.8 | $106.9M | $16.9M | $90.1M |
| Cooper Flagg | DAL | 19 | +1.53 | +1.23 | 5.7 | $63.2M | $14.5M | $48.7M |
| Stephon Castle | SAS | 22 | +1.77 | +0.54 | 4.5 | $50.3M | $10.0M | $40.3M |
| Brandin Podziemski | GSW | 23 | +1.66 | +0.35 | 4.1 | $45.3M | $5.7M | $39.6M |
| Ajay Mitchell | OKC | 24 | +1.50 | +0.18 | 3.2 | $35.8M | $2.9M | $32.9M |
| Dylan Harper | SAS | 20 | +1.94 | +0.98 | 4.0 | $44.9M | $13.0M | $31.9M |
| Amen Thompson | HOU | 23 | +1.47 | +0.35 | 3.9 | $43.8M | $12.3M | $31.6M |
| Cam Spencer | MEM | 26 | +1.79 | -0.11 | 2.9 | $33.0M | $2.4M | $30.6M |
| Donovan Clingan | POR | 22 | +1.24 | +0.54 | 3.3 | $37.4M | $7.5M | $29.9M |
| Neemias Queta | BOS | 27 | +2.17 | -0.23 | 2.8 | $32.1M | $2.7M | $29.4M |
| VJ Edgecombe | PHI | 21 | +0.79 | +0.75 | 3.6 | $40.2M | $11.7M | $28.6M |
| Darius Acuff Jr. | SAC | 20 | +0.03 | +0.98 | 3.0 | $33.8M | $8.0M | $25.8M |
| Brandon Miller | CHA | 24 | +1.54 | +0.18 | 3.5 | $38.6M | $15.1M | $23.5M |
| Moussa Diabaté | CHA | 24 | +0.69 | +0.18 | 2.0 | $22.8M | $2.5M | $20.3M |
| Ausar Thompson | DET | 23 | +0.92 | +0.35 | 2.7 | $31.0M | $11.1M | $19.9M |

## Robustness: change one choice at a time

| Version | Our #1's rank | Our #1's surplus | Our top 10 still in top 10 |
|---|---:|---:|---:|
| Our model | 1 | $34.9M | 10 |
| Both seasons count the same | 1 | $29.4M | 9 |
| This season only | 1 | $28.5M | 6 |
| Twice the pull toward typical | 1 | $24.8M | 9 |
| Half the pull toward typical | 1 | $42.8M | 9 |
| No age adjustment | 3 | $28.5M | 9 |
| A win costs 20% less | 1 | $23.2M | 9 |
| A win costs 20% more | 1 | $46.6M | 10 |
| Bench level 0.5 points higher | 1 | $25.8M | 10 |
| Bench level 0.5 points lower | 1 | $44.0M | 10 |
| Defense counts half | 3 | $15.7M | 9 |
