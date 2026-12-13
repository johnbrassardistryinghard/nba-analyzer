# Props from ESPN box scores vs the stats.nba.com game log

Walk-forward backtest (each player-game predicted from earlier games + that day's team snapshot): 6,103 player-games from the box store, 6,101 from stats.nba.com. Both are scored on the player-games they share from 2026-11-20 on; dispersion is fitted on each source's games before that date. The season average to date is the baseline a sportsbook line would sit on.

| stat | source | MAE model | MAE season avg | 80% interval coverage | Brier (over/under avg) |
|---|---|---|---|---|---|
| PTS | ESPN box store | 4.507 | 4.512 | 0.829 | 0.2470 |
| PTS | stats.nba.com | 4.507 | 4.512 | 0.829 | 0.2469 |
| REB | ESPN box store | 1.847 | 1.853 | 0.874 | 0.2463 |
| REB | stats.nba.com | 1.847 | 1.853 | 0.874 | 0.2464 |
| AST | ESPN box store | 1.340 | 1.339 | 0.906 | 0.2420 |
| AST | stats.nba.com | 1.340 | 1.339 | 0.906 | 0.2420 |
| 3PM | ESPN box store | 0.901 | 0.900 | 0.935 | 0.2089 |
| 3PM | stats.nba.com | 0.901 | 0.900 | 0.935 | 0.2089 |
| PRA | ESPN box store | 5.802 | 5.820 | 0.815 | 0.2472 |
| PRA | stats.nba.com | 5.803 | 5.822 | 0.815 | 0.2473 |

Projections on the same test player-games, mean |box − stats.nba.com|: PTS 0.001, REB 0.001, AST 0.000, 3PM 0.000, PRA 0.002.

Test player-games: 2,864.
