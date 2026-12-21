# Most underpaid players: two seasons, age-adjusted (2026-12-21)

Owner choices 2026-12-16: this season and last (a minute this season counts 2x, last season 1x), rookie-scale and minimum deals in their own list, age-adjusted. Ratings are the player formula's (net points per 100 possessions); model/surplus.py.

## Pull toward a typical player

Last season's rating, shrunk toward r0 with k minutes, predicting this season's (426 players, weights = this season's minutes): best **k = 1995 minutes**, **r0 = +0.08**, weighted MSE 2.724 (no shrinkage, k = 100: 3.600).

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
| Dyson Daniels | ATL | 23 | +2.48 | +0.35 | 5.7 | $63.1M | $25.0M | $38.1M |
| Landry Shamet | NYK | 29 | +1.72 | -0.41 | 2.7 | $30.2M | $5.4M | $24.9M |
| Derrick White | BOS | 32 | +3.25 | -0.54 | 4.8 | $53.4M | $30.3M | $23.1M |
| Shai Gilgeous-Alexander | OKC | 28 | +3.10 | -0.33 | 5.8 | $63.4M | $40.8M | $22.6M |
| Daniss Jenkins | DET | 25 | +0.74 | +0.02 | 2.2 | $24.7M | $4.0M | $20.7M |
| Jonathan Kuminga | MIN | 24 | +0.69 | +0.18 | 2.3 | $26.1M | $6.1M | $20.0M |
| Ryan Rollins | MIL | 24 | +0.93 | +0.18 | 2.1 | $23.7M | $4.0M | $19.7M |
| Day'Ron Sharpe | BKN | 25 | +1.17 | +0.02 | 2.4 | $26.8M | $10.0M | $16.8M |
| Collin Gillespie | PHX | 27 | +1.68 | -0.23 | 2.4 | $27.3M | $10.7M | $16.5M |
| Davion Mitchell | MIA | 28 | +1.19 | -0.33 | 2.5 | $28.5M | $12.4M | $16.1M |
| Ayo Dosunmu | MIN | 27 | +1.46 | -0.23 | 3.1 | $35.0M | $19.3M | $15.7M |
| Tyrese Maxey | PHI | 26 | +2.39 | -0.11 | 5.0 | $55.3M | $40.8M | $14.5M |
| Jabari Smith Jr. | HOU | 23 | +1.10 | +0.35 | 3.3 | $37.1M | $23.6M | $13.4M |
| Paul Reed | DET | 27 | +1.26 | -0.23 | 1.6 | $18.8M | $5.6M | $13.2M |
| Ty Jerome | MEM | 29 | +1.82 | -0.41 | 1.9 | $21.9M | $9.2M | $12.6M |

## Rookie-scale and minimum deals

| Player | Team | Age | Talent | Age adj | Wins pace | Worth | Salary | Surplus |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | 23 | +5.39 | +0.35 | 9.7 | $106.4M | $16.9M | $89.5M |
| Cooper Flagg | DAL | 20 | +1.69 | +0.98 | 5.7 | $62.5M | $14.5M | $48.0M |
| Stephon Castle | SAS | 22 | +1.93 | +0.54 | 4.8 | $53.3M | $10.0M | $43.3M |
| Brandin Podziemski | GSW | 23 | +1.65 | +0.35 | 4.1 | $45.7M | $5.7M | $40.1M |
| Dylan Harper | SAS | 20 | +1.95 | +0.98 | 4.2 | $47.0M | $13.0M | $34.0M |
| Cam Spencer | MEM | 26 | +1.87 | -0.11 | 3.1 | $34.9M | $2.4M | $32.5M |
| Ajay Mitchell | OKC | 24 | +1.41 | +0.18 | 2.9 | $32.5M | $2.9M | $29.7M |
| Neemias Queta | BOS | 27 | +2.28 | -0.23 | 2.9 | $32.2M | $2.7M | $29.5M |
| Donovan Clingan | POR | 22 | +1.19 | +0.54 | 3.3 | $36.9M | $7.5M | $29.4M |
| VJ Edgecombe | PHI | 21 | +0.78 | +0.75 | 3.6 | $40.3M | $11.7M | $28.6M |
| Amen Thompson | HOU | 24 | +1.49 | +0.18 | 3.6 | $40.6M | $12.3M | $28.3M |
| Darius Acuff Jr. | SAC | 20 | -0.05 | +0.98 | 2.8 | $32.1M | $8.0M | $24.0M |
| Brandon Miller | CHA | 24 | +1.56 | +0.18 | 3.5 | $39.0M | $15.1M | $23.9M |
| Bennett Stirtz | OKC | 23 | +1.28 | +0.35 | 2.3 | $26.4M | $4.7M | $21.7M |
| Mikel Brown Jr. | BKN | 20 | +0.73 | +0.98 | 2.7 | $30.2M | $8.8M | $21.4M |

## Robustness: change one choice at a time

| Version | Our #1's rank | Our #1's surplus | Our top 10 still in top 10 |
|---|---:|---:|---:|
| Our model | 1 | $38.1M | 10 |
| Both seasons count the same | 1 | $31.5M | 9 |
| This season only | 1 | $34.1M | 6 |
| Twice the pull toward typical | 1 | $27.7M | 9 |
| Half the pull toward typical | 1 | $46.3M | 9 |
| No age adjustment | 1 | $31.7M | 8 |
| A win costs 20% less | 1 | $25.8M | 10 |
| A win costs 20% more | 1 | $50.5M | 8 |
| Bench level 0.5 points higher | 1 | $29.0M | 9 |
| Bench level 0.5 points lower | 1 | $47.3M | 9 |
| Defense counts half | 2 | $17.7M | 9 |
