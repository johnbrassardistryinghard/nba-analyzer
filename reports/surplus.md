# Most underpaid players: two seasons, age-adjusted (2026-12-16)

Owner choices 2026-12-16: this season and last (a minute this season counts 2x, last season 1x), rookie-scale and minimum deals in their own list, age-adjusted. Ratings are the player formula's (net points per 100 possessions); model/surplus.py.

## Pull toward a typical player

Last season's rating, shrunk toward r0 with k minutes, predicting this season's (425 players, weights = this season's minutes): best **k = 1995 minutes**, **r0 = +0.07**, weighted MSE 2.737 (no shrinkage, k = 100: 3.625).

## Age curve

Source: NOT USED (no age adjustment yet): this season vs last only, mostly noise; run `nba wins pull-aging` on a PC or Codespace, then `nba wins surplus` (425 pairs). g(a) = -0.026 +0.0108 (a - 27) +0.00324 (a - 27)^2, flat outside 20-36.

| Age | Mean change | Curve |
|---:|---:|---:|
| 23 | +0.36 | -0.02 |
| 24 | -0.51 | -0.03 |
| 25 | +0.43 | -0.03 |
| 26 | +0.23 | -0.03 |
| 27 | -0.10 | -0.03 |
| 28 | +0.05 | -0.01 |

## Most underpaid, veteran contracts

| Player | Team | Age | Talent | Age adj | Wins pace | Worth | Salary | Surplus |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Derrick White | BOS | 32 | +3.25 | +0.00 | 5.8 | $63.8M | $30.3M | $33.5M |
| Landry Shamet | NYK | 29 | +1.57 | +0.00 | 3.2 | $35.4M | $5.4M | $30.0M |
| Dyson Daniels | ATL | 23 | +2.31 | +0.00 | 4.8 | $53.5M | $25.0M | $28.5M |
| Shai Gilgeous-Alexander | OKC | 28 | +3.05 | +0.00 | 6.2 | $68.4M | $40.8M | $27.6M |
| Davion Mitchell | MIA | 28 | +1.33 | +0.00 | 3.5 | $38.9M | $12.4M | $26.5M |
| Collin Gillespie | PHX | 27 | +1.74 | +0.00 | 3.1 | $34.6M | $10.7M | $23.9M |
| Daniss Jenkins | DET | 25 | +0.83 | +0.00 | 2.3 | $25.9M | $4.0M | $21.9M |
| Ayo Dosunmu | MIN | 26 | +1.55 | +0.00 | 3.6 | $40.4M | $19.3M | $21.1M |
| Ty Jerome | MEM | 29 | +1.81 | +0.00 | 2.5 | $28.7M | $9.2M | $19.5M |
| Jonathan Kuminga | MIN | 24 | +0.83 | +0.00 | 2.2 | $25.1M | $6.1M | $19.1M |
| Ryan Rollins | MIL | 24 | +0.98 | +0.00 | 1.9 | $21.7M | $4.0M | $17.7M |
| Paul Reed | DET | 27 | +1.24 | +0.00 | 2.0 | $22.8M | $5.6M | $17.2M |
| Nikola Jokić | DEN | 31 | +3.07 | +0.00 | 6.9 | $75.6M | $59.0M | $16.6M |
| Payton Pritchard | BOS | 28 | +0.97 | +0.00 | 2.1 | $23.7M | $7.8M | $16.0M |
| Tyrese Maxey | PHI | 26 | +2.29 | +0.00 | 5.0 | $55.7M | $40.8M | $14.9M |

## Rookie-scale and minimum deals

| Player | Team | Age | Talent | Age adj | Wins pace | Worth | Salary | Surplus |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | 22 | +5.28 | +0.00 | 8.9 | $98.0M | $16.9M | $81.1M |
| Brandin Podziemski | GSW | 23 | +1.66 | +0.00 | 3.5 | $39.3M | $5.7M | $33.6M |
| Neemias Queta | BOS | 27 | +2.17 | +0.00 | 3.1 | $34.9M | $2.7M | $32.3M |
| Cam Spencer | MEM | 26 | +1.79 | +0.00 | 3.1 | $34.5M | $2.4M | $32.1M |
| Stephon Castle | SAS | 22 | +1.77 | +0.00 | 3.7 | $41.1M | $10.0M | $31.1M |
| Ajay Mitchell | OKC | 24 | +1.50 | +0.00 | 2.9 | $33.0M | $2.9M | $30.2M |
| Cooper Flagg | DAL | 19 | +1.53 | +0.00 | 3.6 | $40.3M | $14.5M | $25.8M |
| Amen Thompson | HOU | 23 | +1.47 | +0.00 | 3.3 | $37.5M | $12.3M | $25.3M |
| Donovan Clingan | POR | 22 | +1.24 | +0.00 | 2.6 | $29.0M | $7.5M | $21.5M |
| Brandon Miller | CHA | 24 | +1.54 | +0.00 | 3.2 | $35.7M | $15.1M | $20.6M |
| Dylan Harper | SAS | 20 | +1.94 | +0.00 | 2.9 | $32.6M | $13.0M | $19.6M |
| Moussa Diabaté | CHA | 24 | +0.69 | +0.00 | 1.7 | $20.1M | $2.5M | $17.6M |
| LeBron James | PHI | 41 | +0.84 | +0.00 | 1.8 | $21.2M | $3.9M | $17.3M |
| Bones Hyland | MIN | 26 | +1.20 | +0.00 | 1.6 | $19.1M | $2.8M | $16.3M |
| Tristan da Silva | ORL | 25 | +0.61 | +0.00 | 1.7 | $19.3M | $4.0M | $15.3M |

## Robustness: change one choice at a time

| Version | Our #1's rank | Our #1's surplus | Our top 10 still in top 10 |
|---|---:|---:|---:|
| Our model | 1 | $33.5M | 10 |
| Both seasons count the same | 1 | $33.9M | 8 |
| This season only | 37 | $2.5M | 7 |
| Twice the pull toward typical | 2 | $20.7M | 9 |
| Half the pull toward typical | 1 | $43.6M | 9 |
| No age adjustment | 1 | $33.5M | 10 |
| A win costs 20% less | 2 | $21.0M | 9 |
| A win costs 20% more | 1 | $46.0M | 8 |
| Bench level 0.5 points higher | 1 | $25.3M | 9 |
| Bench level 0.5 points lower | 1 | $41.7M | 9 |
| Defense counts half | 11 | $12.7M | 7 |
