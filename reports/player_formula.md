# The Moneyball player formula (2026-12-16)

Each stat's weight comes from regressing last season's RAPM offense on last season's box score (386 players with 250+ minutes, ridge penalty 5.0). Weights are net points per 100 possessions per extra 1 of the stat per 36 minutes. Defense is RAPM D (on-court results; owner choice 2026-12-16).

- 10-fold cross-validated r with RAPM offense, last season: **0.61**.
- A player who is league average in every stat rates +0.37 on offense this season.
- Replacement level: -0.55. Price of a win on this scale: $10.8M.

| Stat (per 36 min) | Weight | ± 1 SE (bootstrap) | League average this season |
|---|---:|---:|---:|
| Points above league-average shooting | +0.469 | 0.051 | 0.00 |
| Shot attempts | +0.175 | 0.028 | 14.64 |
| Assists | +0.384 | 0.061 | 3.92 |
| Turnovers | -0.764 | 0.149 | 2.14 |
| Offensive rebounds | +0.269 | 0.086 | 1.77 |
| 3-point attempts | +0.131 | 0.039 | 5.61 |

## Out of sample: first-half ratings, second-half minutes -> second-half margin

Ratings frozen at 2026-11-16; correlation with second-half margin per game (30 teams):

- player formula (box-score offense + RAPM D): r = 0.63
- impact ensemble (today's WAR basis): r = 0.62
- four-factor ratings + RAPM D: r = 0.60
- first-half margin per game (no players): r = 0.59

## Top 15 by wins pace

| Player | Team | Offense | Defense | Rating | Wins pace | Worth | Salary |
|---|---|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | +4.6 | +4.2 | +8.8 | 14.3 | $155.9M | $16.9M |
| Luka Dončić | LAL | +3.8 | +1.4 | +5.2 | 9.1 | $100.1M | $49.8M |
| Cooper Flagg | DAL | +2.5 | +2.0 | +4.5 | 8.7 | $94.9M | $14.5M |
| Dyson Daniels | ATL | +0.3 | +4.0 | +4.3 | 8.2 | $89.7M | $25.0M |
| Stephen Curry | GSW | +7.2 | +1.9 | +9.1 | 7.8 | $85.4M | $62.6M |
| Ayo Dosunmu | MIN | +0.8 | +3.1 | +3.9 | 7.7 | $84.1M | $19.3M |
| Nikola Jokić | DEN | +2.6 | +0.8 | +3.3 | 7.4 | $81.0M | $59.0M |
| Giannis Antetokounmpo | MIA | +3.2 | +0.9 | +4.1 | 7.3 | $80.1M | $58.5M |
| Alperen Sengun | HOU | +3.0 | +0.9 | +3.9 | 6.9 | $75.8M | $35.6M |
| Jamal Murray | DEN | +2.9 | +0.3 | +3.2 | 6.8 | $74.6M | $50.1M |
| Jayson Tatum | BOS | +2.3 | +1.2 | +3.5 | 6.5 | $72.0M | $58.5M |
| Dylan Harper | SAS | +2.0 | +2.4 | +4.4 | 5.7 | $63.1M | $13.0M |
| Trae Young | WAS | +2.1 | +0.5 | +2.6 | 5.6 | $61.9M | $49.5M |
| Derrick White | BOS | +1.0 | +2.1 | +3.1 | 5.5 | $61.0M | $30.3M |
| Damian Lillard | POR | +2.2 | +2.3 | +4.5 | 5.4 | $60.1M | $35.9M |

## Top 10 bargains (worth - salary)

| Player | Team | Offense | Defense | Rating | Wins pace | Worth | Salary |
|---|---|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | +4.6 | +4.2 | +8.8 | 14.3 | $155.9M | $16.9M |
| Cooper Flagg | DAL | +2.5 | +2.0 | +4.5 | 8.7 | $94.9M | $14.5M |
| Ayo Dosunmu | MIN | +0.8 | +3.1 | +3.9 | 7.7 | $84.1M | $19.3M |
| Dyson Daniels | ATL | +0.3 | +4.0 | +4.3 | 8.2 | $89.7M | $25.0M |
| Cam Spencer | MEM | +3.0 | +0.2 | +3.1 | 4.8 | $53.5M | $2.4M |
| Ty Jerome | MEM | +2.0 | +2.5 | +4.5 | 5.4 | $59.9M | $9.2M |
| Brandin Podziemski | GSW | +1.3 | +1.4 | +2.6 | 5.1 | $56.3M | $5.7M |
| Luka Dončić | LAL | +3.8 | +1.4 | +5.2 | 9.1 | $100.1M | $49.8M |
| Dylan Harper | SAS | +2.0 | +2.4 | +4.4 | 5.7 | $63.1M | $13.0M |
| Landry Shamet | NYK | +0.7 | +2.1 | +2.8 | 5.0 | $55.0M | $5.4M |

## Top 10 overpays

| Player | Team | Offense | Defense | Rating | Wins pace | Worth | Salary |
|---|---|---:|---:|---:|---:|---:|---:|
| Devin Booker | PHX | +1.9 | -2.3 | -0.5 | 0.1 | $3.0M | $57.1M |
| Zach LaVine | SAC | +0.9 | -1.1 | -0.2 | 0.5 | $6.4M | $49.0M |
| Darius Garland | LAC | +0.9 | -2.5 | -1.5 | -1.7 | $1.4M | $42.2M |
| Domantas Sabonis | SAC | +0.6 | -0.8 | -0.3 | 0.5 | $6.3M | $45.5M |
| Joel Embiid | PHI | +0.1 | +0.8 | +1.0 | 1.9 | $21.6M | $58.1M |
| Jalen Green | NOP | -1.2 | -0.5 | -1.7 | -1.4 | $1.4M | $36.3M |
| Donovan Mitchell | CLE | +2.1 | -1.9 | +0.3 | 1.4 | $16.5M | $50.1M |
| Aaron Gordon | DEN | -0.3 | -0.2 | -0.6 | -0.0 | $1.4M | $33.7M |
| Julius Randle | BKN | +0.7 | -1.5 | -0.8 | -0.5 | $1.4M | $33.3M |
| Tyler Herro | MIL | +1.6 | -2.9 | -1.4 | -1.3 | $1.4M | $33.0M |

**Honest limits.** The box score cannot see screens, spacing or shots created without an assist, so the formula explains about a third of RAPM offense's spread; RAPM D is shrunk toward zero and noisy over a partial season. Wins are at full-season pace.
