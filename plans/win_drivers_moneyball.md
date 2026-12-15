# Plan: Win Drivers model + Moneyball v2

Status: **draft for owner review (2026-12-15)**. Nothing here is built yet. Nothing in this plan touches main or the
live site until the owner approves it.

## 1. How Moneyball actually worked (book and research, not the film)

- **The question was runs, then wins.** Paul DePodesta (the real person behind the film's "Peter Brand") worked
  backwards: about 95 wins gets you to the playoffs; about 95 wins needs a run differential of roughly +135; so the
  job is buying runs scored and runs prevented as cheaply as possible. Bill James's Pythagorean expectation is the
  bridge from run differential to wins.
- **Runs come from two skills.** Regressing team runs on team stats showed on-base percentage and slugging explain
  almost all of run scoring, and batting average adds little once you have them. Lewis reports DePodesta's estimate
  that a point of OBP was worth about three points of slugging; independent replications find closer to 1.5 to 2
  times. Either way OBP was worth more than its price.
- **The edge was price, not the regression.** The insight was not "OBP matters" (James had said so for 20 years). It
  was that the player market paid for batting average, power and looks, and barely paid for walks. Hakes and Sauer
  (Journal of Economic Perspectives, 2006) tested this with 1999-2004 salaries: in a salary regression, OBP earned
  almost no premium before 2004, even though in a wins regression it was worth about twice slugging. In 2004, right
  after the book came out, the OBP premium appeared and the edge closed.
- **What the film adds or simplifies.** The laptop scenes compress years of work; the "replace Giambi in the
  aggregate" idea is real (replace one star's on-base production with three cheap players); the film drops the
  pitching staff (Hudson, Mulder, Zito), which carried much of the 2002 team.
- **The basketball version** is Dean Oliver's *Basketball on Paper* (2004): points per possession come from four
  factors (shooting/eFG%, turnovers, offensive rebounding, free throws), each on offense and defense. Oliver's rough
  weights were 40 / 25 / 20 / 15. Daryl Morey's Rockets were the NBA's best-known Moneyball front office (Lewis's
  "The No-Stats All-Star", on Shane Battier, 2009). A caution from the NBA's own history: David Berri's Wins Produced
  regressed wins on box-score stats and ended up overrating rebounders, because a rebound's credit really belongs
  partly to the teammates and the defense that forced the miss.

**The plan copies the Moneyball structure exactly:** (1) which team skills win, in points of net rating per unit;
(2) which players supply those skills; (3) what the market pays for each skill; (4) where (2) is cheap relative to
(1), that is the bargain.

## 2. What the repo has today (checked 2026-12-15)

- `src/nba/model/money.py`: worth = minimum salary + WAR pace x market $/WAR, WAR = impact-ensemble VORP x 2.7.
  Σ worth = Σ salary by construction. Descriptive only (reports/moneyball.md says so). `money.html` shows market
  price of a win, bargains, overpays, payroll vs win% and team payroll efficiency.
- Team snapshot columns already include both ends' four factors for this season: `efg_pct, tov_pct, orb_pct, ftr,
  opp_efg_pct, opp_tov_pct, drb_pct` (no `opp_ftr` yet), plus `pace, ortg, drtg, net_rtg, mov, srs, w, l`, shot
  quality (`xefg, shot_selection, shot_making`, opponent too).
- `ingest/bbref.py::parse_team_page` already parses BBRef's league season page (`per_game-team`,
  `per_game-opponent`, `advanced-team`). The same page exists for every past season: **one cloud-safe request per
  season** gives every team's four factors on both ends, W/L, pace and 3PA rate.
- `history.py` scores past seasons only from stats.nba.com (blocked on GitHub, not committed). Not usable in the cloud.
- Player data: ESPN box store (`data/boxscores/`, every final game this season: FGM/FGA/3PM/FTA/OREB/DREB/TOV/STL/
  BLK/PF/+/-), stints (`data/stints/`: points and possessions only, no per-factor counts), RAPM O/D, shot zones,
  2026-27 salaries and contract years from BBRef.
- Dependencies already present: numpy, scipy, scikit-learn, polars. **No new dependency is needed.** OLS standard
  errors and VIF are a few lines of numpy; permutation importance and partial dependence are in scikit-learn, so
  SHAP is optional and left out.

## 3. The win-drivers model (team level)

**Target.** Net rating (points per 100 possessions, offense minus defense). It is less noisy than win% and is what
wins are made of. Wins come from a second, fitted step: `wins = 41 + b x net_rtg` per 82 games (b is about 2.7 in
modern NBA data; we fit it and also report a Pythagorean check). The page shows both "points" and "wins".
Win% as a direct target is fitted once as a robustness check.

**Features (league-relative).** Each team-season stat minus that season's league average, so 1998 and 2026 compare
fairly even though the three-point era moved every average.

| Group | Features | Role |
|---|---|---|
| Four factors, offense | eFG%, TOV%, ORB%, FT/FGA | main model |
| Four factors, defense | opp eFG%, opp TOV%, DRB%, opp FT/FGA | main model |
| Style / shot mix | 3PA rate, FTA rate, pace, opp 3PA rate | second model: "how teams get their eFG" |
| This season only | shot selection, shot making (xeFG split), rim / corner-3 share | in-season extension |

**Left out on purpose (tautologies):** points, opponent points, ORtg, DRtg, MOV, SRS, and anything computed from
them. They are the target restated. The four factors themselves explain almost all of net rating (R² will be about
0.9 or more), so the honest output is not the R² but **the price of each factor**: points of net rating per 1
standard deviation, and how much of the team-to-team spread in wins each factor explains.

**Models, simplest first.**
1. **Standardized OLS** on the 8 factors: the interpretable baseline. Report coefficients with 95% intervals, the
   points-per-SD "price", and a variance decomposition (dominance / Shapley R² share per factor).
2. **Ridge and lasso** (scikit-learn, alpha by cross-validation): checks that the ranking survives shrinkage and
   correlated features (e.g. eFG and opponent TOV are mildly correlated through pace and style).
3. **Gradient boosting** (`HistGradientBoostingRegressor`) with **permutation importance** and partial dependence:
   a check for non-linear effects (does elite offensive rebounding hurt transition defense?). Used to confirm or
   question the linear story, not as the headline.
4. **Era view:** the same OLS on rolling 5-season windows, to show whether the price of each factor has moved
   (the "has the three-point revolution changed what wins?" chart).

**Validation.**
- Leave-one-season-out cross-validation for every model; report RMSE in net-rating points and in wins, against two
  baselines: league average (zero) and Oliver's fixed 40/25/20/15 weights.
- Forward chaining: fit through season t, score season t+1 (no peeking at the future).
- Multicollinearity: correlation matrix and VIF table in the report; flag any VIF above 5.
- In-season check (this season, from the box store): do first-half factors predict second-half margin better than
  first-half record? This is the basketball version of "run differential beats record".
- Hand-computed pytest fixtures for the league-relative transform, standardized OLS, and the net-to-wins step
  (CLAUDE.md rule), plus a check that coefficients have the expected signs.

**Data size.** Seasons 1996-97 to 2025-26 = 30 seasons x 29-30 teams, about 880 team-seasons (plus this season as
a live, partial row that is never used for fitting). P1 also checks how far back BBRef's four factors go; earlier
seasons can be added if the era view wants them.

## 4. From team drivers to player value (the new Moneyball)

The team model prices each factor in points. The player step asks how much of each factor a player supplies.

**Step A: box-score factor contributions (offense and the box-visible parts of defense), from the ESPN box store.**
For each player, per 100 possessions and relative to league rates:
- shooting: points from shots made above what league-average eFG% on the same attempts would give (shot-quality
  split available: selection vs making);
- turnovers: possessions kept vs a league-average turnover rate at his usage;
- offensive rebounds: extra possessions vs the league rate for his minutes, with partial credit (Berri's mistake is
  avoided by crediting only the part of a rebound above what a replacement would collect, estimated from the data);
- free throws: points from FTA above league FT/FGA;
- defense in the box: DREB above expected, steals (forced turnovers), blocks.
Each contribution x its factor price = points per 100; x minutes = season points; x wins-per-point = **factor wins**.

**Step B (optional, later): factor RAPM for defense.** The box score sees little of defense. The proper fix is RAPM
per factor (on-court effect on opponent eFG, TOV, ORB, FT rate), which needs the stint builder to also count FGA,
FGM, 3PM, FTA, ORB chances and TOV for each side per stint. That is a change to `ingest/espn_pbp.py` and a stints
migration, so it is its own phase. Until then the defense side uses RAPM D as today.

**Step C: the market price of each skill (the Hakes-Sauer test).** Regress 2026-27 salary (log, with age and
rookie-scale / max-contract flags) on each player's 2025-26 factor contributions (BBRef per-game + advanced for
2025-26: two cloud-safe requests, cached forever). Contracts are signed on past production, so last season is the
right input. Dividing each skill's salary coefficient by its win value gives **dollars paid per win of that skill**.
A skill the market pays less than average for is underpriced, the NBA's version of OBP. Honest limits: one
salary year, contracts signed in different summers, max and rookie deals are capped by rules not by the market.

**Step D: worth and surplus.** Factor worth = minimum salary + factor wins (pace) x market $ per win, normalized so
Σ worth = Σ salary as today. Surplus = worth - salary. The current WAR-based worth stays as a second column until a
backtest shows which predicts better.

**Validation for the player side.** (1) Team sums of player factor contributions should reproduce team factors
(r reported). (2) Like `reports/trade.md`: first-half player factor wins, weighted by second-half minutes, predict
second-half team margin; compare against the current WAR worth on the same test.

## 5. The rebuilt Moneyball page (money.html)

1. **What wins games:** bar chart of each factor's price (net-rating points per SD, with intervals) and its share of
   win spread explained, offense and defense side by side; a line chart of prices by era.
2. **The market's blind spots:** for each skill, win value vs what the market pays; underpriced skills highlighted.
   A short "How Moneyball really worked" panel (section 1 above, in two paragraphs).
3. **Team profiles:** for each team, points gained or lost per factor vs league (a waterfall), predicted net rating
   from factors vs actual, and payroll vs factor wins. Team pages get the same waterfall.
4. **Players:** factor wins, factor worth, salary, surplus, with filters by skill ("cheap offensive rebounders",
   "best turnover avoiders under $10M"). Bargains and overpays as today, plus the WAR-based worth column.
5. **Method and limits:** what is fitted, what is validated, what is assumed.

All charts through the shared Plotly theme / `site/charts/quadrant.py` (CLAUDE.md rule).

## 6. Build phases (one per session, in BACKLOG style)

| Phase | Work | Output |
|---|---|---|
| W1 | Team-season history: extend `parse_team_page` (opp FT/FGA, 3PA rate, W/L, pace), `nba wins pull` for 1996-97..2025-26 via `Fetcher.cached` (BBRef 17 req/min, forever cache) | `data/ref/team_seasons.parquet` (committed, small), test fixture |
| W2 | `src/nba/model/win_drivers.py`: league-relative features, OLS + ridge/lasso + boosting, LOSO and forward CV, VIF, era windows, net-to-wins fit; `nba wins fit` | `reports/win_drivers.md`, `config/win_drivers.yaml` (frozen prices, like mvp_model.yaml), tests |
| W3 | Player factor contributions from the box store; factor wins; team-sum and half-season checks | snapshot columns, `reports/factor_wins.md`, tests |
| W4 | Market pricing: BBRef 2025-26 player stats + salary regression | `reports/skill_prices.md` |
| W5 | money.html rebuild + team-page waterfall; keep WAR worth column | site, node/pytest checks |
| W6 (optional) | Factor RAPM from stints with factor counts | defense side of factor wins |

The history pull runs where Basketball-Reference is reachable (GitHub Actions or the PC), not from this Claude
session. Config for all new thresholds goes in `config/season.yaml` under a new `win_drivers:` key; no weight is
hardcoded in src/.

## 7. Owner decisions before building

1. Target: net rating with a fitted net-to-wins step (recommended), or win% directly.
2. History window: 1996-97 onward (recommended), or as far back as BBRef's four factors go.
3. Factor worth beside WAR worth until the backtest decides (recommended), or replace it right away.
4. Defense: box score + RAPM D now, factor RAPM later (recommended), or do factor RAPM first.

## Sources

- Michael Lewis, *Moneyball* (2003); Paul DePodesta's 95-win / +135 run targets as taught in MIT 15.071 The
  Analytics Edge, Unit 2: https://www.ocw.mit.edu/courses/15-071-the-analytics-edge-spring-2017/9573ac589ee65559695bb7ef1962866b_MIT15_071S17_Unit2_Moneyball.pdf
- Hakes and Sauer, "An Economic Evaluation of the Moneyball Hypothesis", Journal of Economic Perspectives 20(3),
  2006: https://econpapers.repec.org/RePEc:aea:jecper:v:20:y:2006:i:3:p:173-186
- Dean Oliver, *Basketball on Paper* (2004); Kubatko, Oliver, Pelton and Rosenbaum, "A Starting Point for Analyzing
  Basketball Statistics", JQAS (2007).
