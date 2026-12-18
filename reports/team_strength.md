# Player-based team strength (M2), 2026-27

Team strength from players: each player's impact (mRAPM, points per 100 on the floor: this season's ridge with last season's RAPM as the prior) times his projected minutes (mean of his last 10 available games; a coach's-decision DNP counts as 0), minutes scaled to 240. Blended with the game-results rating (reports/game_ratings.md). Every game is predicted from data before its day: mRAPM refit on earlier stints, minutes from earlier box scores, blend weights fitted on earlier days only (ridge toward 0.5 / 0.5 worth 100 games). Win probability = Φ(margin / 12), home edge 2, back-to-back 1.5 points, as configured.

**Verdict: the blend beats the live rating in both views (log loss and Brier), so it goes live** (owner rule 2026-12-17).

## Out of sample: 392 games, 2026-10-21 → 2026-12-16

| model | log loss | Brier | picks right | margin RMSE |
|---|---|---|---|---|
| game-results rating (live today) | 0.6375 | 0.2214 | 65.6% | 14.77 |
| game-results rating + Games page absence rule | 0.6317 | 0.2197 | 67.3% | 14.60 |
| roster strength, players who took the floor | 0.6194 | 0.2146 | 66.1% | 14.47 |
| roster strength, healthy roster | 0.6240 | 0.2170 | 64.8% | 14.49 |
| **blend: results + players who took the floor** | 0.6197 | 0.2153 | 65.1% | 14.44 |
| **blend: results + healthy roster** | 0.6227 | 0.2167 | 65.1% | 14.47 |
| blend (healthy roster) + Games page absence rule | 0.6298 | 0.2197 | 66.1% | 14.55 |

- **Games view** (what the Games page knows from the injury report): players who took the floor, against the current absence rule. Blend 0.6197 vs 0.6317.
- **Sim view** (no game-day news): the healthy roster (appeared within 21 days), against the live rating. Blend 0.6227 vs 0.6375.
- Blend weights fitted on every game (now live): results **0.358**, players **0.427** (healthy-roster fit: 0.367 / 0.409). They sum to less than 1: both ratings alone are too confident at this margin SD.

By month (log loss):

| month | games | results | results + absences | players (floor) | blend (floor) | blend (roster) | blend (roster) + absences |
|---|---|---|---|---|---|---|---|
| 2026-10 | 85 | 0.6241 | 0.6335 | 0.5975 | 0.5985 | 0.6011 | 0.6153 |
| 2026-11 | 215 | 0.6223 | 0.6271 | 0.6191 | 0.6138 | 0.6128 | 0.6323 |
| 2026-12 | 92 | 0.6854 | 0.6410 | 0.6401 | 0.6532 | 0.6661 | 0.6374 |

Against the DraftKings line stored before tip-off (53 games; too few to separate anything):

| | log loss | Brier |
|---|---|---|
| game-results rating (live today) | 0.6805 | 0.2416 |
| game-results rating + Games page absence rule | 0.6330 | 0.2202 |
| **blend: results + players who took the floor** | 0.6502 | 0.2291 |
| blend (healthy roster) + Games page absence rule | 0.6344 | 0.2212 |
| market | 0.6576 | 0.2330 |

Calibration (favourite's probability: predicted / won):

| bin | results | blend (floor) | blend (roster) |
|---|---|---|---|
| 50%–60% | 100: 54.7% / 56.0% | 123: 54.9% / 52.8% | 117: 54.7% / 52.1% |
| 60%–70% | 90: 64.9% / 58.9% | 94: 64.8% / 61.7% | 106: 65.1% / 62.3% |
| 70%–80% | 90: 75.7% / 66.7% | 104: 75.0% / 68.3% | 94: 75.1% / 68.1% |
| 80%–100% | 112: 87.6% / 78.6% | 71: 86.1% / 85.9% | 75: 86.1% / 85.3% |

## Sensitivity (diagnostic only: nothing here was used to choose the settings)

| setting | blend (floor) log loss | blend (roster) log loss | players (floor) |
|---|---|---|---|
| recent games 5 | 0.6185 | 0.6208 | 0.6165 |
| recent games 20 | 0.6204 | 0.6235 | 0.6210 |
| roster days 14 | 0.6197 | 0.6210 | 0.6194 |
| roster days 30 | 0.6197 | 0.6230 | 0.6194 |
| unknown impact −3 | 0.6194 | 0.6227 | 0.6190 |
| unknown impact 0 | 0.6203 | 0.6227 | 0.6203 |
| default minutes 4 | 0.6196 | 0.6227 | 0.6191 |
| default minutes 15 | 0.6199 | 0.6227 | 0.6198 |
| blend k 25 | 0.6197 | 0.6224 | 0.6194 |
| blend k 300 | 0.6204 | 0.6237 | 0.6194 |

## Which player impact? Games from 2026-12-10 (53 games; DARKO is stored only since then; diagnostic)

| impact | players (floor) log loss | Brier |
|---|---|---|
| mRAPM (live choice) | 0.6437 | 0.2238 |
| DARKO | 0.6552 | 0.2330 |
| impact ensemble | 0.6373 | 0.2243 |

## Caveats

- In the latest month (2026-12, 92 games) the current absence rule did better in the games view (log loss 0.6410 vs the blend's 0.6532; players alone 0.6401). The blend's gain comes from October and November. Putting the old absence rule on top of the healthy-roster blend does best that month (0.6374) but worse over the season (0.6298). Worth watching as the weights refit.
- One season, about 400 games: a log-loss gap of 0.01 is meaningful but not certain.
- The RAPM λ and the prior scale were chosen on this season's stints (`nba rapm fit --cv`, `nba rapm prior-test`), a small leak into the player side.
- "Players who took the floor" uses the box score. Live, the Games page uses ESPN's injury report, which misses late scratches, so the live games view will do a little worse than this table.
- Opening week has no minutes history (every player gets the default), so the first days lean on the prior weights. A preseason minutes projection is part of S22.
