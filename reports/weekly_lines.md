# This Week lines: ESPN box scores vs the stats.nba.com game log

Every 7-day window ending on a Monday, 2026-10-20 … 2026-12-12 (7 weeks, 2,805 player-weeks). Week lines as shown on the site: games played and PTS / REB / AST per game rounded to 0.1. This is a data-agreement check (the same box scores from two providers), not a model, so there is no out-of-sample prediction to report.

| measure | identical | largest difference |
|---|---|---|
| games played | 99.96% | |
| PTS per game | 100.00% | 0.0 |
| REB per game | 99.96% | 0.3 |
| AST per game | 100.00% | 0.0 |

Differences (late stat corrections on one side):

| week from | player_id | stat | diff |
|---|---|---|---|
| 2026-11-23 | 1629651 | REB | 0.3 |

Verdict: the site takes week lines from the committed ESPN box store on every run (local and cloud), so cloud days show exact lines and no stats.nba.com call is needed.
