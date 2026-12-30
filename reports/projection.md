# Projected wins for the seasons ahead (2026-12-30)

Fitted on 11,059 player seasons (2005 to 2026, BBRef BPM and minutes; model/projection.py). WAR = 2.7 x VORP, the site's own scale. Players who left the league count as 0 wins, so injuries and decline are in the numbers.

## Out of sample

Walk-forward: every origin season from 2015 is projected by a model that saw only earlier results. The pull toward average (k = 250 minutes, r0 = -4) was chosen on seasons before 2015. 'Repeat' = he does the same as this season.

| Years ahead | Players | Typical miss (RMSE, wins) | Repeat | r | Repeat r | 80% range held |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 4,576 | **2.08** | 2.40 | 0.82 | 0.78 | 87% |
| 2 | 4,135 | **2.23** | 2.68 | 0.78 | 0.72 | 88% |
| 3 | 3,711 | **2.30** | 2.98 | 0.74 | 0.65 | 88% |
| 4 | 3,295 | **2.26** | 3.14 | 0.72 | 0.61 | 89% |
| 5 | 2,862 | **2.26** | 3.34 | 0.70 | 0.56 | 90% |

The best 10% of players each season (the ones on big contracts):

| Years ahead | Really added | Projected | Repeat | 80% range held |
|---:|---:|---:|---:|---:|
| 1 | 8.7 | **9.0** | 10.6 | 82% |
| 2 | 8.1 | **8.3** | 10.7 | 79% |
| 3 | 7.2 | **7.3** | 10.6 | 75% |
| 4 | 6.5 | **6.4** | 10.7 | 82% |
| 5 | 5.7 | **5.4** | 10.8 | 79% |

Ranges: the 80% range held 77% of the time for players projected at 3 or more wins, and 81% for the sum of the next 3 seasons (80% for the top 10%). For fringe players it holds more often, because a season can't be worth less than nothing.

## Honest limits

- Tested on BPM. The site's impact blend (mRAPM, DARKO, BPM) has no history, so for today's players the blend is put on the BPM scale first; that step cannot be tested yet.
- Tested from full seasons. During a season the starting point is noisier than here.
- Superstars run high: projections of 10 or more wins came in 1.2 wins lower (413 projections, 40 players). Stars play fewer minutes than they used to.
- Regulars who missed most of a season (under 900 minutes after 1,800 or more, 109 cases): projected 1.1 wins for the next season, really added 1.3. Slightly low for them; a separate term for missed time hardly changed the typical miss, so it was left out.
- Age, minutes and past results only: no injury news, role changes or new teams.
