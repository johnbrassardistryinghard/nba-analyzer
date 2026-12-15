# Factor wins (2026-12-15)

Players rated by what they add to their team's four factors on offense (shooting efficiency, getting to the line, ball security, offensive rebounding), priced by config/win_drivers.yaml, plus RAPM D for defense. Ratings are net-rating points per 100 possessions on the floor.

- Replacement level: -0.72 (players outside each team's top 9 by minutes).
- Market price of a win on this scale: $8.2M (money above the minimum / factor wins above replacement).
- Team check: team sums of player offense ratings x on-court share vs the team's factor-predicted offense: r = 0.986, mean gap 0.40 points (30 teams).
- Factor WAR pace vs impact-ensemble WAR pace, qualified players: r = 0.54.

## Out of sample: first-half ratings, second-half minutes -> second-half margin

Ratings frozen at 2026-11-16 (box scores through that day; RAPM D and the impact ensemble from that day's snapshot). Team strength = sum of (rating - replacement) x second-half minutes share x 5. Correlation with second-half margin per game (30 teams):

- factor ratings (four-factor offense + RAPM D): r = 0.59
- impact ensemble (today's WAR basis): r = 0.62
- first-half margin per game (no players): r = 0.58

## Top 15 by factor WAR pace

| Player | Team | Shooting | FT | Ball sec. | Off. reb. | Defense | Rating | fWAR pace | Worth | Salary |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | +2.8 | +0.8 | +2.6 | +1.6 | +4.4 | +12.2 | 19.7 | $163.2M | $16.9M |
| Giannis Antetokounmpo | MIA | +3.8 | +1.0 | -0.1 | +2.6 | +0.9 | +8.1 | 13.7 | $113.8M | $58.5M |
| Walker Kessler | LAL | +2.7 | +0.2 | -0.2 | +3.8 | +1.2 | +7.7 | 13.4 | $111.4M | $30.2M |
| Moussa Diabaté | CHA | +1.8 | +0.5 | -1.3 | +6.7 | +0.6 | +8.4 | 12.7 | $105.5M | $2.5M |
| Donovan Clingan | POR | +1.8 | -0.4 | +0.0 | +4.9 | +1.5 | +7.9 | 12.4 | $102.8M | $7.5M |
| Dyson Daniels | ATL | -0.6 | -0.4 | -0.4 | +2.7 | +4.0 | +5.2 | 10.0 | $83.6M | $25.0M |
| Alperen Sengun | HOU | +2.1 | +0.5 | -0.5 | +2.2 | +0.9 | +5.3 | 9.2 | $77.1M | $35.6M |
| Stephen Curry | GSW | +6.6 | +2.0 | +2.0 | -1.9 | +1.9 | +10.6 | 9.2 | $76.4M | $62.6M |
| Karl-Anthony Towns | NYK | +2.6 | +0.5 | -0.7 | +2.4 | +0.2 | +5.1 | 9.1 | $75.7M | $57.1M |
| Day'Ron Sharpe | BKN | +0.8 | +0.2 | -1.4 | +5.0 | +1.5 | +6.1 | 9.0 | $75.2M | $10.0M |
| Zion Williamson | NOP | +2.8 | +1.2 | +0.6 | +0.8 | -0.7 | +4.7 | 8.5 | $70.9M | $42.2M |
| Bam Adebayo | MIA | +0.8 | +1.2 | +1.3 | +1.2 | -0.5 | +4.1 | 8.4 | $70.0M | $49.8M |
| Rudy Gobert | MIN | -0.4 | +0.5 | +0.2 | +3.0 | +1.5 | +4.9 | 8.2 | $68.5M | $36.5M |
| Wendell Carter Jr. | ORL | +1.5 | +0.4 | -0.2 | +1.5 | +0.9 | +4.1 | 8.1 | $67.7M | $18.1M |
| Anthony Davis | WAS | +0.2 | +0.7 | +1.8 | +2.0 | -0.3 | +4.3 | 8.0 | $66.9M | $58.5M |

## Top 15 bargains (factor worth - salary)

| Player | Team | Shooting | FT | Ball sec. | Off. reb. | Defense | Rating | fWAR pace | Worth | Salary |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Victor Wembanyama | SAS | +2.8 | +0.8 | +2.6 | +1.6 | +4.4 | +12.2 | 19.7 | $163.2M | $16.9M |
| Moussa Diabaté | CHA | +1.8 | +0.5 | -1.3 | +6.7 | +0.6 | +8.4 | 12.7 | $105.5M | $2.5M |
| Donovan Clingan | POR | +1.8 | -0.4 | +0.0 | +4.9 | +1.5 | +7.9 | 12.4 | $102.8M | $7.5M |
| Walker Kessler | LAL | +2.7 | +0.2 | -0.2 | +3.8 | +1.2 | +7.7 | 13.4 | $111.4M | $30.2M |
| Day'Ron Sharpe | BKN | +0.8 | +0.2 | -1.4 | +5.0 | +1.5 | +6.1 | 9.0 | $75.2M | $10.0M |
| Neemias Queta | BOS | +2.6 | +0.3 | -1.6 | +3.2 | +1.6 | +6.1 | 7.8 | $65.2M | $2.7M |
| Dyson Daniels | ATL | -0.6 | -0.4 | -0.4 | +2.7 | +4.0 | +5.2 | 10.0 | $83.6M | $25.0M |
| Paul Reed | DET | +1.3 | -0.1 | -0.3 | +3.1 | +2.1 | +6.1 | 7.6 | $63.6M | $5.6M |
| Zach Edey | MEM | +1.5 | +0.6 | -0.5 | +3.8 | +2.9 | +8.4 | 7.5 | $63.1M | $6.3M |
| Giannis Antetokounmpo | MIA | +3.8 | +1.0 | -0.1 | +2.6 | +0.9 | +8.1 | 13.7 | $113.8M | $58.5M |
| Aday Mara | OKC | +2.2 | -0.0 | -0.8 | +5.1 | +0.3 | +6.8 | 7.3 | $61.1M | $5.8M |
| Amen Thompson | HOU | +2.0 | +0.4 | +0.6 | +1.7 | -0.7 | +4.0 | 7.9 | $66.2M | $12.3M |
| Wendell Carter Jr. | ORL | +1.5 | +0.4 | -0.2 | +1.5 | +0.9 | +4.1 | 8.1 | $67.7M | $18.1M |
| Joan Beringer | MIN | +1.3 | +0.7 | -0.3 | +4.9 | +0.0 | +6.7 | 6.3 | $53.3M | $4.4M |
| Ryan Kalkbrenner | CHA | +1.5 | +0.4 | -1.5 | +5.5 | -0.1 | +5.8 | 5.6 | $47.7M | $2.4M |

**Honest limits.** Shot volume at league efficiency earns nothing here: the factors price efficiency, ball security and extra possessions, so high-usage creators are rated on what their shots return, not on the shots they create for others (assists are not in the four factors). Defense is RAPM D, which is shrunk toward zero; the offense side is not.
