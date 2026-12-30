# Backlog

The working list for continuous improvement. One item per ~1 hr session, top to bottom.
Run **`/next`** in Claude Code to plan and build the top open item. Add ideas under **Inbox** at any time.

Status: `[ ]` open · `[~]` in progress · `[x]` done (date)

## Now (program v4: models, features, reliability; owner 2026-12-17)

From a three-part review (models, features, code & reliability). Owner choices: interleave the tracks, reliability
first; a rebuilt model goes live when it beats the current one out of sample (log loss / Brier on held-out games,
numbers in reports/), but a fitted value replacing a weights.yaml setting is still proposed to the owner first.

- [x] **S16 · R1 Run guards and alarms** (2026-12-17)
  Result: a partial or backfill run can no longer replace a full snapshot (`SnapshotDowngrade`, checked before the
  warehouse is touched; fallback.yml keeps a full snapshot even with force=true; `--allow-downgrade` for throwaway
  preview builds only). `nba site` checks docs/ (site/validate.py, season.yaml `site_check`) and exits 4 if broken;
  the cloud refresh builds and checks the site BEFORE committing, publish_pages.ps1 runs `nba site-check` before its
  force-push, and daily_update.ps1 exits non-zero (and retries the publish) when the build or publish fails.
  403/404 are no longer retried (408/429/5xx still are). Stale-site alarm: `nba watchdog` + watchdog.yml (12:34 and
  15:34 New York) opens one issue a day when a game day has no snapshot or gh-pages is older than 20 h.
  Timeouts on every workflow job. Also this session: rankings switched to mRAPM (see S14).
- [x] **S17 · M1 Game ratings v2** (2026-12-17). LIVE: ridge on margin per 100 (half-life 45 d, λ 3 games,
  75% of last season's rating as prior), tuned on 2025-26 (`nba games pull-prev`), tested on 379 games of 2026-27:
  log loss 0.6427 vs 0.6487, Brier 0.2236 vs 0.2287, picks right 65.4% vs 60.2% (better record 63.3%). Caveats:
  December so far is worse (0.685 vs 0.659), the 80%+ bin is overconfident (87.5% predicted, 78.2% won), and the market
  still beats both on 53 games. Sim now uses Φ(margin/12). Proposals (not applied): home edge +1.66 ± 0.40
  (weights.yaml 2.0), b2b +2.01 ± 0.80 (season.yaml 1.5). reports/game_ratings.md.
  Goal: one team rating for games.py and sim.py: ridge on box-store margins adjusted for opponents and recency
  (fitted half-life), fitted home edge and rest buckets; the sim switches to Φ(margin/SD) like the Games page.
  Why: ratings are raw net rating × g/(g+20) + 15% last-10; test half picks right 57.1% vs 61.0% for "better
  record" (Brier 0.228 vs 0.233); the 50–60% favourite bin won 44.8% vs 54.1% predicted.
  Done when: walk-forward over every final game reports Brier, log loss, picks right and calibration vs the current
  model, "better record" and the stored DraftKings lines (since 12-10); it goes live only if it wins.
- [x] **S18 · F1 Search + Playoff picture** (2026-12-17). standings.html (model/standings.py from the box store:
  records, NBA tiebreakers without the vs-playoff-teams steps, GB, play-in lines, conservative magic / elimination
  numbers, sim odds, today's ties, remaining SOS chart); team pages "Rest of the schedule" (standing, games left,
  opponent strength rank, next 5); header search on every page (data/search.js 54 KB on first use, search_core.js,
  accent-insensitive, `/` to focus). Remaining schedule fetched once per build. Cloud-safe.
  Goal: header search (players + teams); standings.html with conference tables, games back, play-in line, magic and
  elimination numbers, basic tiebreakers from the box store, clinch odds from the sim; remaining strength of
  schedule on team pages (`remaining_schedule()`). All cloud-safe.
- [x] **S19 · M2 Player-based team strength** (2026-12-18). LIVE: roster rating = mRAPM × projected minutes (last 10
  available box-score games, healthy roster seen in 21 days), blended with M1 by weights fitted walk-forward
  (0.358 results + 0.427 roster). 392 games of 2026-27, everything from before each game's day: sim view log loss
  0.6227 vs 0.6375, Brier 0.2167 vs 0.2214; Games view (who took the floor) 0.6197 vs 0.6317 for the old absence rule.
  Caveats: December alone favours the old absence rule (0.641 vs 0.653); market comparison only 53 games; RAPM λ and
  prior scale were chosen on this season. Games page absences now = roster change (JS mirrored). Lineups: mRAPM tested,
  no better than RAPM, kept. Trade / Moneyball already read the mRAPM-based ensemble. reports/team_strength.md.
  Goal: team rating = Σ(impact − replacement) × projected minutes from each date's snapshot (mRAPM / DARKO);
  absences from the box-score `dnp` in the backtest, ESPN injuries live; blended with M1 (weight fitted out of
  sample). Also revisit lineups / trade / Moneyball inputs that still read pure RAPM.
- [x] **S20 · F2 Game previews + report card** (2026-12-20). games/<id>.html for all 82 stored-prediction games
  plus today's slate (pick vs market in words, who's out and the cost, last-10 form, season series, tale of the tape,
  props; once final the result and every prop's actual line), linked from slate/result cards and team game logs.
  Games page report card from the box store (replaces the CDN track record), `nba games card` →
  reports/report_card.md, feed.xml (posts + last 3 days of previews). Live sample since 12-10: 72 games, picks right
  62.5%, Brier 0.234 (market 0.239), margin MAE 11.2 (market 11.4), side vs the market line 38-25-0 (noise at this
  size); props 1,507 graded, PTS MAE 4.44 vs 4.47 season average, 80% ranges cover 81–93%. 490 of 1,997 stored props
  were players who did not play (deep bench, projected 11.5 min): candidate for S24.
  Goal: games/<id>.html (pick vs market, who's out and what it costs, form, season series, props); props and
  picks graded against box scores (hit rate, MAE, calibration); RSS feed for posts and previews.
- [x] **S21 · R2 Code split** (2026-12-22)
  Result: model/wins_data.py (site no longer imports cli_wins); build.py 1,056 → 139 lines (components / data /
  payloads / pages / player_pages); site.js 806 → 198-line core + page_*.js loaded with ?v=<js hash>; nba/fmt.py
  (usd, signed) and model/stats.py (wcorr, bench_level) hold the single copies. tests/test_e2e.py runs `run_update`
  + `site.build` offline from tests/fixtures/e2e (631 KB, 2026-12-20; no DARKO/CSV metrics), network blocked, 53 s.
  Parity vs the pre-split build: identical apart from timestamps, script tags and 1e-16 float noise.
  Goal: win-driver logic out of cli_wins.py into model/ (the site imports it today); build.py into components /
  data / payloads / pages; site.js per page; dedupe helpers (usd, signed, _wcorr, replacement_level); an offline
  end-to-end fixture test of `run_update` + `site.build`.
- [x] **S22 · M3 Season sim v2** (2026-12-27). LIVE: weekly rating drift (0.5 per √day) + players ruled out
  stay out until ESPN's return date. First backtest (reports/sim.md): 2025-26 from 22 dates vs final standings,
  final-wins CRPS 2.796 vs 2.861, 80% ranges cover 79.5% vs 70.9% (top-10 log loss slightly worse 0.140 vs 0.136);
  2026-27 from 63 days, window CRPS 1.400 vs 1.412, per-game log loss 0.6669 vs 0.6687 (equal at 0–7 days, better further out);
  return dates on 12 cached days 0.6641 vs 0.6647, both halves (adding long-absent players back lost: off).
  Preseason roster + age-curve prior built, OFF: tuned on games before Nov 1 (0.618 vs 0.634) it lost after
  (0.648 vs 0.643). Starting-uncertainty grid: sd x2 without drift ties drift (CRPS 2.793 vs 2.796), no proposal.
  Goal: sim on the M2 ratings with injury return dates, rating drift and a preseason prior (roster + age curve);
  backtest from every daily snapshot (it has never been backtested).
- [x] **S23 · F3 Shot charts** (2026-12-29): data/shots_xy/ backfilled, 481/481 games, 84,482 shots (zone counts
  rebuilt from it match data/shots in 480/480 games); hex chart vs league on 410 player pages, both teams' shot
  charts with a player menu in every box score.
  Goal: committed per-shot store data/shots_xy/ (backfill from the local ESPN cache); half-court chart on player
  pages and in box scores.
- [x] **S27 · Site design pass** (2026-12-29, owner request, done ahead of S24; owner approved the preview): 18 tabs → 6 items with menus (one
  Menu button on phones), 18 pages → 16 (Charts = Quadrants + Explore; Value is a switch on Player Rankings; old
  addresses redirect), calmer look (no stripes, glows or slanted ticks; red only for the current page and bad
  numbers), headers over their columns everywhere, panels that fill their rows, long footnotes behind "How this
  works". No model, weight or data change.
- [~] **S28 · Moneyball, the front-office version** (built 2026-12-30, owner request, ahead of S24; branch
  `front-office`, waiting for the owner's yes on the preview). Three stages, all built:
  1. One worth number (the impact-based `value_usd`) on every page; the box-score formula only explains it, with a
     "what the box score misses" line so it adds up. Tabs: Player values, Tools, The story. Test: a player's worth is
     the same on the Moneyball page, his page and his team's page (tests/test_e2e.py).
  2. Contracts with every season and option saved daily; players paid by two teams are charged to each (POR payroll
     $178.7M → $193.6M). Whole-contract value with an 80% range, market price.
  3. Value to his team (season simulated without him, top 150), team cap sheets (Tools and team pages).
  Out of sample: projected wins miss by 2.08 (1 year) to 2.26 (5 years) vs 2.40 to 3.34 for "he repeats this
  season"; the 80% range of a 3-season sum held 81%. Market price R² 0.70 vs 0.66 for points only (279 veterans), typical
  miss $6.5M. Limits: tested on BPM (the impact blend has no history) and from full seasons; projections of 10+ wins
  ran 1.2 high. The story's answer changed: Shai Gilgeous-Alexander (first in 5 of 11 versions, top 5 in all), was
  Dyson Daniels (now 4th). reports/projection.md, reports/market_price.md, reports/surplus.md.
  Not included: luxury-tax bills per player, draft-pick values, medicals, fit, character.
- [ ] **S24 · M4 Totals and props minutes**
  Goal: totals from recency ratings with a bias intercept (now −2.4) and shot-selection eFG; props redistribute
  minutes and usage when teammates sit, recalibrated tails (low overs hit 40% vs 30% predicted).
- [ ] **S25 · F4 Player trends and career**
  Goal: multi-stat history from snapshots, splits (home/away, last N, clutch), games missed and record without the
  player, career pages from data/ref/player_seasons.
- [ ] **S26 · M5 DPOY voter model** (like MVP): winner hit rate is 0.11 today.
- [ ] **S27 · R3 Site builds from committed snapshots**
  Goal: `nba site` / `nba build` fall back to data/snapshots/<date> when data/warehouse/<date> (gitignored) is
  missing, so a cloud-built day can be rebuilt and published from the PC (and test_studio / test_trade stop skipping).
  Why: 2026-12-22 S21 could not republish tonight's cloud snapshot from the PC.

## Done (plan v3, 2026-12-09)

- [x] **S1 · Rankings show the sort stat** (2026-12-09)
  Sorting Player Rankings by any stat adds that stat as a highlighted column; `#` follows the current sort;
  `players.html?sort=ts_pct&team=BOS` links work.
- [x] **S1 · Improvement loop** (2026-12-09). This file plus `/next`.
- [x] **S1b · DARKO + LEBRON intake** (2026-12-09): save a LEBRON export to Downloads (auto-imported) or `nba import lebron <csv>`; >14-day warning; raw LEBRON/EPM never committed or published.
  Goal: DARKO stays automatic; LEBRON is dropped into Downloads and auto-imported; `nba import`; freshness warning;
  LEBRON raw values never published (subscription data).
  Done when: `nba import lebron <csv>` reports the match rate, the daily job imports from Downloads, and Model Check
  warns if it is more than 14 days old.
- [x] **S2 · MVP voter model + "why we missed" report** (2026-12-09): out of sample 7/9 winners (was 2/9), top-5 overlap 0.78 (was 0.67). `nba mvp fit` → config/mvp_model.yaml + reports/mvp_diagnostics.md; Awards MVP has "Likely winner" (odds) and "Who deserves it" tabs.
  Goal: predict the actual vote (team record, seed, scoring, games, impact) next to our "who deserves it" ranking.
  Done when: leave-one-season-out winner hits and top-5 overlap are reported; the Awards page has both tabs;
  `reports/mvp_diagnostics.md` explains each past miss.
- [x] **S3 · Team tab ("My Team")** (2026-12-09): `teams/<ABBR>.html` x30 (src/nba/site/team_pages.py) + `team.html` picker; choice kept in localStorage and the nav link follows it; team cells link everywhere.
  Goal: pick a team and get hero, identity bars, roster leaderboards, team-highlighted quadrants, trends and
  odds, with the choice remembered.
  Done when: 30 team pages plus a picker; the nav "My Team" link remembers the choice.
- [x] **S4 · Weights Studio** (2026-12-09): `weights.html` re-ranks in the browser (studio_core.js); presets in
  config/presets.yaml; share links `#p=<preset>` / `#w=...`; node parity test ≤ 0.05 (tests/test_studio.py);
  `nba studio fit` → Front Office preset + reports/front_office.md (out of sample r 0.782 vs 0.781: a tie, default kept).
  Goal: presets (Default, Front Office fit to winning, Analytics, Box Score) plus live sliders that re-rank
  players; shareable link.
  Done when: JS re-ranking matches Python within 0.05 at default weights (node test); the Front Office fit has
  an out-of-sample report.
- [x] **S5 · Moneyball (this season)** (2026-12-09): `money.html` + player contract band + team Payroll panel;
  BBRef contracts (src/nba/model/money.py, `nba money` → reports/moneyball.md). $6.2M per WAR after 23 games;
  salary vs WAR r 0.57; descriptive only (no salary history, so no out-of-sample test).
  Goal: value in dollars (WAR × market $/WAR) vs 2026-27 salary (BBRef contracts); bargains, overpays and team
  payroll efficiency.
  Done when: the money page, a player contract card and a team payroll panel are live.
- [x] **S6 · Lineups + best closing lineup** (2026-12-09): team pages show closing five used + best five on
  paper, most-used units, best pairs/trios (src/nba/model/lineups.py → snapshots/<date>/lineups.parquet).
  Out of sample (`nba lineups` → reports/lineups.md): RAPM-expected beats raw net, r 0.35 vs 0.29 (5-man), 0.36 vs 0.24 (pairs).
  Goal: 2-, 3- and 5-man net ratings from stints; closing lineups (last 5 minutes, within 5 points); shown on
  team pages.
- [x] **S7 · Shot quality (xFG)** (Phase 10) — 2026-12-09
  Goal: separate shot selection from shot making, using zone frequency × league zone FG%.
  Result: player band + zone diet, team identity rows (offense and allowed), 3 Quadrants charts, Players/Explore
  sorting. Split-half r: selection 0.85, making 0.13 (→ k = 780 FGA), eFG 0.21; first-half xeFG predicts
  second-half eFG better than eFG itself (r 0.32 vs 0.20; + shrunk making 0.35). reports/shot_quality.md.
- [x] **S8 · Weekly risers and fallers** (Phase 10) — 2026-12-09
  Goal: a daily "This Week" page plus a Monday post archive in `posts/`.
  Result: thisweek.html (risers/fallers in the top 150, team movers + odds, award races, headlines), Dashboard
  teaser, posts/<Monday>.md written by the Monday update (6 seeded, Nov 2 → Dec 7) and rendered as posts/*.html.
  Week lines exact from the player game log. reports/weekly.md: a week's change predicts the next slightly in
  reverse (players r −0.17, teams −0.07), so the page calls it news, not a forecast.
- [x] **S9 · Trade machine** (Phase 10) — 2026-12-09
  Goal: swap players and re-run an in-browser simulation to see the change in wins and playoff and title odds.
  Result: trade.html (2–3 teams, salary check with a soft warning, before/after W / playoff / title, share link,
  link from team pages); sim_core.js ports sim.py (JS vs Python: proj W within 0.16, 5,000 sims ≈ 0.1–0.4 s).
  Calibration (`nba trade fit`): net ≈ 1.36 × Σ(impact − repl)·min share, r 0.93, repl −0.98. Out of sample
  (impacts frozen at midpoint, second-half minutes shift → margin change): r 0.49, RMSE 5.65 vs 6.20 for no change.
- [x] **S10 · Game-by-game simulator + odds/props** (owner idea 2026-12-09) — 2026-12-10
  Goal: per-game win probability, spread and total from team ratings (+ injuries/rest, home court); player stat
  lines (points/rebounds/assists distributions) for props; compare to closing lines if a free source exists; track
  calibration (Brier/log loss) against results. Model numbers only: no sportsbook links or bet placement.
  Result: games.html (nav "Games"): slate cards (win %, spread, total, projected score, DraftKings line via ESPN,
  who's out with each player's cost), PTS/REB/AST/3PM/PRA props with a line checker, matchup tool, live track
  record. Frozen daily in snapshots/<date>/{games,injuries,props}.parquet. Out of sample (reports/games.md, 154
  games): Brier 0.228 vs 0.233 "better record" vs 0.251 "home team"; margin RMSE 12.7 vs 13.4; totals barely beat
  the league average (15.2 vs 15.4). Props ≈ season average (MAE ratio 0.999): minutes and news are the edge.

- [x] **S11 · Cloud-only full coverage** (owner 2026-12-11: refresh daily without the PC) — 2026-12-13
  - [x] RAPM + lineups (2026-12-11): pbpstats has no opponent pairing, so stints come from ESPN game play-by-play
    (src/nba/ingest/espn_pbp.py), kept in a committed store data/stints/<date>.parquet (stats.nba.com > ESPN per
    game). Same 339 games: RAPM r 0.996, minutes 96% identical, possessions within 0.15; out of sample ESPN-trained
    RAPM scores later stats.nba.com stints as well as the stats.nba.com fit (reports/rapm_espn.md). Lineups use the
    same stints. Fixed on the way: stats.nba.com stints missed team turnovers; 3 broken stats.nba.com games now
    use ESPN; DARKO error pages were cached for the day.
  - [x] Shot quality (2026-12-13): from ESPN play-by-play shot coordinates, not BBRef (BBRef's distance bands don't
    match our five zones and can't be split by date). src/nba/ingest/shots_espn.py classifies every shot into the
    stats.nba.com zones (geometry in season.yaml `shot_quality.espn`) into a committed store data/shots/; cloud runs
    join those counts, local runs keep stats.nba.com. Same 362 games: league zone shares and FG% within 0.003,
    player shot selection r 0.997, teams 0.995 / 0.993; out of sample ESPN first-half xeFG predicts second-half
    stats.nba.com eFG as well as stats.nba.com's own (r 0.329 vs 0.328; reports/shot_quality_espn.md).
  - [x] Exact This Week lines (2026-12-13): from the committed ESPN box store (S12), not BBRef, on every run.
    2,805 player-weeks: games played and REB 99.96% identical, PTS and AST 100% (reports/weekly_lines.md). Cloud
    This Week showed 19 approximate (≈) lines before, none now. Left on cloud days: position, clutch, team ORB/DRB%.
  Goal: rebuild the stats.nba.com-only parts from sources GitHub Actions can reach, so cloud snapshots get close
  to full coverage: RAPM stints/possessions and lineups from pbpstats (possession and lineup data); shot quality
  from Basketball-Reference shooting by distance; exact This Week lines from BBRef game logs.
  One session per piece (RAPM → lineups → shot quality → weekly lines). Never proxy or route around blocks.
  Done when: a `--cloud-safe-only` run reports fresh RAPM, lineups and shot quality, and each piece has an
  out-of-sample comparison with the stats.nba.com version in reports/.

- [x] **S12 · Past games and box scores** (owner request, 2026-12-12)
  Result: ESPN box scores (cloud-safe, same summary call as the ESPN stints) in a committed store
  data/boxscores/{players,teams}/<game_date>.parquet (src/nba/ingest/boxscores.py; `nba box`; the daily update adds
  new finals). Games page "Results": any past day or one team's season, line score, our stored pre-game pick, full
  box score on demand (docs/data/box/<date>.js). Team pages: "Team stats" (per game, both ends, league ranks;
  home/away/last-10/streak) and "Game log". Player pages: season + last 5/10 averages and every game's box line.
  Follow-ups: moved to S13.

- [x] **S13 · S12 follow-ups** (owner 2026-12-13) — 2026-12-13
  Result: props form comes from the ESPN box store on every run, so cloud props are exact and include 3PM. A
  walk-forward backtest on 2,864 test player-games gives the same props from both sources (projections within 0.002;
  MAE, coverage and Brier equal; reports/props_box.md). New Model Check "box score for every final game" (363/363
  today; fails past `boxscores.check_grace_days` = 2, warns on newer gaps).

- [x] **S14 · Multi-season RAPM prior** (owner 2026-12-13) — 2026-12-13
  Result: mRAPM = this season's ridge with prior 0.5 × last season's RAPM (2025-26 from 1,226 ESPN games,
  data/ref/rapm_prior.parquet). Out of sample (fit through Nov 1 / Nov 15 / Dec 1, score the next 14 days): beats
  pure RAPM at every cut, pooled MSE 5085.3 vs 5092.6 (intercept 5103.6), clearest early in the season
  (reports/rapm_prior.md). Shown on player pages and in Explore; rankings unchanged.
  **Owner decision 2026-12-17: yes.** mRAPM replaced pure RAPM in the impact ensemble (15%) and DPOY. Today's
  rescore: Best Player top 12 unchanged in order, mean move 0.85, max 6.0 (low-minute bench players); DPOY #2
  Ausar Thompson (was #5). Past snapshots keep their published scores.

- [x] **S15 · Win drivers + Moneyball rebuild** (owner 2026-12-15) — 2026-12-15
  Result: net rating regressed on the eight league-relative four factors over 892 team-seasons (1996-97 to
  2025-26, BBRef league pages, data/ref/team_seasons.parquet): R² 0.986, season-left-out RMSE 0.59 (Oliver's fixed
  weights 0.81, gradient boosting 1.08), 2.51 wins per point. Shooting explains 36% of the spread, opponent shooting
  32%. Players rated by the same prices (offense from the box store, defense = RAPM D); in a half-season test the
  impact ensemble predicts slightly better (r 0.62 vs 0.59), so worth stays impact-based and factor ratings are the
  skill profile. Hakes-Sauer test (263 veterans): the market pays for minutes and free throws and well under 20% of a
  win's price for efficiency, ball security, offensive rebounds and defense (reports/skill_prices.md).
  money.html adds: How Moneyball really worked, What wins, price by era, team factor split, market prices,
  Moneyball shortlist (position-relative), top players' skill profiles. `nba wins pull|fit|value|skills`.
  Follow-ups: refresh `nba wins pull` + `fit` each summer (not in the daily job); `wins skills` after salaries update.

- [x] **S15b · Moneyball page v3: the player formula** (owner 2026-12-16, on branch claude/project-thread-5egzu3,
  preview only until the owner says yes to main) — 2026-12-16
  Owner: the page should explain players like the movie's formula. `nba wins formula` fits last season's RAPM
  offense on per-36 box stats (weighted ridge λ 5, min 250, n 386, 10-fold CV r 0.61; every weight > 2 bootstrap SE)
  → config/win_drivers.yaml `player_formula`, reports/player_formula.md (model/player_formula.py). Rating = formula
  offense + RAPM D; wins = 2.51 × (rating − replacement) × minutes share; worth at $ per win. Half-season test r 0.63
  (impact 0.62). money.html (site/money_page.py + static/moneyball.js): overview cards, the formula table, player
  whiteboard (`money.html#p=<id>`), sortable board, stat leaders in wins, team wins built from players, formula vs
  actual team wins, replace a star cheaply; older win-driver sections kept as background. Owner follow-up: team
  evaluation (`#t=<ABBR>`; green/red wins bars, best and worst stat per player, faded under
  `formula_small_minutes`) and replace-a-star moved under the board with links both ways (60 stars, `#s=<id>`).
  Owner follow-up (video, choices: two seasons, rookie/minimum deals in their own list, age-adjusted): the story at
  the top of money.html (site/money_story.py; bench zero, two seasons, pull toward typical, age, price of a win,
  worth = minimum + wins × price, own list, reveal, per-season check, robustness grid, top 10). `nba wins surplus`
  (model/surplus.py, tests/test_surplus.py). Age curve on since 2026-12-16 (ref-data.yml pulled 2005-2026); #1 is now Dyson Daniels, #1 in 9 of 11 versions.

## Later

- [ ] Calibrate in-season MVP odds (the temperature flattening is a heuristic) once several seasons of daily snapshots exist
- [ ] Extend MVP training back to 2010-11 (more ballots) if `history.pull_season` handles pre-tracking seasons

- [ ] Moneyball v2: value over the full contract (future years, aging curve)
- [ ] Preseason prior that fades with games played (S22: the opening-roster prior helps October games, log loss
  0.618 vs 0.634, but a fixed weight hurts after; `ratings.preseason_ratings` is ready). Matters most next season.
- [ ] BBRef advanced outage, keep salaries: contracts join on bbref_id, which comes from the advanced table; on a day it
  is missing (2026-12-27) join contracts through the persisted data/ref/crosswalk_bbref.parquet instead.

## Inbox (owner ideas: add freely, Claude triages into Now/Later)

-

## Dropped

- Fold into the Celtics offseason pipeline. The repo stays fully standalone (decision 2026-12-08).
