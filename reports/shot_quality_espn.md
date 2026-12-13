# Shot quality from ESPN shot coordinates vs stats.nba.com

Games 2026-10-20 … 2026-12-12: ESPN zones from 362 games (data/shots/; a game that fails its box-score check is left out), stats.nba.com shot locations for every game of the same dates. Zone attempts: ESPN 63,476, stats.nba.com 63,624. Zones are classified from ESPN's x/y (feet, hoop at 25, 0) with the court geometry in config/season.yaml `shot_quality.espn`. One value was set on these games: ESPN spots are whole feet, so the rim radius is 4.2 ft (it keeps the spots 1 ft across and 4 ft out), which brings ESPN's season rim share in line with stats.nba.com's; at 4.0 ft the rim share was 0.267 vs 0.279, and selection r was already 0.996.

Verdict (shot selection r ≥ 0.9 needed): **faithful stand-in**: cloud runs compute shot quality from ESPN coordinates.

## League zones

| zone | share ESPN | share stats.nba.com | FG% ESPN | FG% stats.nba.com |
|---|---|---|---|---|
| Rim | 0.278 | 0.279 | 0.656 | 0.656 |
| Paint | 0.190 | 0.190 | 0.443 | 0.443 |
| Mid-range | 0.101 | 0.102 | 0.405 | 0.405 |
| Corner 3 | 0.115 | 0.117 | 0.367 | 0.366 |
| Above-break 3 | 0.315 | 0.312 | 0.348 | 0.349 |
| league xeFG | 0.536 | | 0.536 | |

## Players (n = 251, ≥ 100 zone FGA on stats.nba.com)

| measure | r | mean abs difference |
|---|---|---|
| zone_fga | 0.999 | 0.9 |
| xefg | 0.997 | 0.0016 |
| efg_zones | 0.999 | 0.0009 |
| shot_selection | 0.997 | 0.0016 |
| shot_making_raw | 0.999 | 0.0020 |
| ra_fga | 0.999 | 1.3 |
| paint_fga | 0.996 | 1.9 |
| mid_fga | 0.998 | 1.0 |
| c3_fga | 0.999 | 0.5 |
| atb3_fga | 0.999 | 0.8 |
| ra_freq | 0.998 | 0.0068 |
| paint_freq | 0.992 | 0.0083 |
| mid_freq | 0.996 | 0.0041 |
| c3_freq | 0.999 | 0.0027 |
| atb3_freq | 1.000 | 0.0031 |

## Teams (30)

| side | measure | r | mean abs difference |
|---|---|---|---|
| offense | xefg | 0.995 | 0.0008 |
| offense | shot_selection | 0.995 | 0.0007 |
| offense | shot_making_raw | 0.998 | 0.0008 |
| offense | zone_fga | 0.978 | 7.9 |
| defense (allowed) | xefg | 0.993 | 0.0007 |
| defense (allowed) | shot_selection | 0.993 | 0.0006 |
| defense (allowed) | shot_making_raw | 0.999 | 0.0006 |
| defense (allowed) | zone_fga | 0.983 | 7.9 |

## Out of sample: predicting second-half eFG% (stats.nba.com, games after 2026-11-15)

First half = games through the split date. ESPN predictors are built only from ESPN data (their own league zone rates); shot making is shrunk with the configured k. Players with ≥ 50 zone FGA in each half; FGA-weighted.

| first-half predictor | r | RMSE | players |
|---|---|---|---|
| stats.nba.com xeFG (selection only) | 0.276 | 0.0724 | 211 |
| stats.nba.com xeFG + shrunk making | 0.328 | 0.0709 | 211 |
| stats.nba.com eFG (zones) | 0.266 | 0.0851 | 211 |
| ESPN xeFG (selection only) | 0.277 | 0.0724 | 211 |
| ESPN xeFG + shrunk making | 0.329 | 0.0709 | 211 |
| ESPN eFG (zones) | 0.263 | 0.0852 | 211 |
| league average (no player info) | — | 0.0743 | 211 |
