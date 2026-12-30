# NBA Season Analyzer v2

## Purpose
Rank NBA players and teams for the current season with transparent, configurable composite scores (0–100), award races, role-player archetypes, head-to-head profiles, and season projections. Output is a static site (built last, Phase 8).

Roadmap: `NBA_Model_Roadmap.md` (kept outside the repo). Work proceeds one phase (or plan row) per session.

## Rules
- All weights and thresholds live in config/weights.yaml and config/season.yaml. Never hardcode a weight in src/.
- Every metric has a direction (+1 higher is better, -1 lower is better). Each block's |weights| sum to 1.0 (enforced in src/nba/config.py).
- Scores are percentiles (0–100) vs **qualified** players unless the config says otherwise. Defense is percentiled within position group (G/F/C).
- Percent stats are stored as fractions (0.276), never 27.6.
- **Player ID = NBA PERSON_ID** (`player_id`, Int64). Sources without NBA IDs (BBRef, DARKO, LEBRON) map via name crosswalk (`clean/ids.py`) + `config/id_overrides.csv`; BBRef mappings persist in `data/ref/crosswalk_bbref.parquet`. Unmappable players get `player_key = h_<sha1>` (normalized name + birth year). Deviation from roadmap: name-hash is fallback only.
- All network calls go through `ingest/http.py::Fetcher.cached` (token bucket, retries, disk cache in data/raw/<source>/<date>/). Basketball-Reference: max 20 req/min (we use 17) and 24 h cache.
- stats.nba.com blocks cloud IPs: never call it from GitHub Actions. Cloud jobs use `--cloud-safe-only` (BBRef + pbpstats + ESPN).
- Stints (RAPM, lineups) live in `data/stints/<game_date>.parquet` (committed; best source per game: stats.nba.com >
  ESPN play-by-play, unless the stats.nba.com version lacks 5 v 5 for > 10% of the game). Read them with
  `ingest/stints.py::load_stints`; cloud runs add ESPN stints for missing games (`ingest/espn_pbp.py`).
- cdn.nba.com 403s GitHub Actions runners (since 2026-12-11; sometimes works from Codespaces). `NbaLiveSource.fetch`
  falls back to ESPN team schedules mapped onto `data/ref/schedule_ids.parquet` (committed; rewritten by any
  successful CDN fetch). Unmapped games get `espn:<id>`. Verified 1230/1230 games identical to the CDN.
- Pipelines are pure functions: DataFrame in, DataFrame out. **polars** everywhere; numpy only inside scipy/sklearn/scoring math.
- Every new model function needs a pytest test with a hand-computed fixture (see tests/test_player.py).
- Charts: Plotly, dark theme, one shared theme module; all charts via site/charts/quadrant.py or the shared theme.
- Notebook exploration uses VS Code `# %%` cells in notebooks/.
- Windows dev box: run commands with `uv run`; uv lives in %USERPROFILE%\.local\bin.

## Data layout
- `data/raw/` – raw API cache (gitignored)
- `data/warehouse/<date>/{players,teams}_joined.parquet` – wide pre-model tables (gitignored); `nba build` rescoring reads these
- `data/snapshots/<date>/{players,teams}.parquet + meta.json` – slim scored snapshots (**committed**, ~90 KB/day). `meta.coverage` = full | partial | backfill
- `data/stints/<game_date>.parquet` – play-by-play stints for RAPM/lineups (committed, ~13 KB/day)
- `data/ref/rapm_prior.parquet` – last season's RAPM O/D (ESPN play-by-play; `nba rapm prior`), the mRAPM prior (committed)
- `data/ref/games_2025-26.parquet` – last season's team-game rows (ESPN summaries; `nba games pull-prev`), the game-rating prior (committed)
- `data/boxscores/{players,teams}/<game_date>.parquet` – ESPN box scores, every final game (committed); `ingest/boxscores.py::load_box`
- `data/shots/<game_date>.parquet` – ESPN shot-zone counts per player per game (committed); `ingest/shots_espn.py::load_shots`
- `data/shots_xy/<game_date>.parquet` – ESPN per-shot x/y, made, 2/3, period, clock (committed, shot charts); `load_shots_xy`
- `data/snapshots/<date>/contracts.parquet` – every contract season and option, one row per player and paying team (`dead` =
  waived, `two_teams`); `to_team.parquet` – the season simulated without each of the top 150 players (both committed; S28)
- `data/runs.parquet` – run history (committed); `data/warehouse.duckdb` – views over all snapshots
- Backfilled snapshots (opening night → 2026-12-07) come from date-filtered stats.nba.com only: no BBRef (BPM/VORP/WS/PER) and no pbpstats on/off, so `fallbacks:` in weights.yaml substitute stats.nba.com proxies (PIE, on-court ratings, STL/BLK per game) and composites re-weight over what is available.

## Commands
- uv run nba doctor             # source health check
- uv run nba update             # ingest + RAPM + models + awards + sim + snapshot (+ freshness check)
- uv run nba update --cloud-safe-only
- uv run nba backfill --start YYYY-MM-DD --end YYYY-MM-DD
- uv run nba build [--all] [--no-site]   # rescore snapshot(s) (awards, sim too), then build docs/
- uv run nba site [--partial]   # build docs/ only, then check it (site/validate.py; exit 4 if broken)
- uv run nba site-check ; uv run nba watchdog   # check a built docs/ ; stale-site alarm (read-only, exit 1 if stale)
- uv run nba check              # Model Check suite
- uv run nba top -n 20 ; uv run nba sim [backtest] ; uv run nba h2h "A" "B" ; uv run nba comps "A" ; uv run nba quadrant x y
- uv run nba wins pull|fit|value|skills|formula|surplus|pull-aging   # win drivers (four factors → net rating), player skill wins, salary prices
- uv run nba wins project|market   # projected wins 1-5 seasons out ; market price (each saved only if it beats its baseline out of sample)
- uv run nba games pull-prev|ratings|strength|card   # last season's results ; game ratings tune + test → reports/game_ratings.md ;
  player-based strength + blend weights → reports/team_strength.md ; stored picks + props graded → reports/report_card.md
- uv run nba box [--xy-backfill] # pull ESPN box scores + shot zones + per-shot x/y for finals missing from the stores
  (update does this too); --xy-backfill fills data/shots_xy from cached summaries and checks it against data/shots
- uv run nba shrink estimate|compare ; uv run nba rapm pull|fit [--cv]|history [--latest]|migrate [--rebuild]|espn-compare|prior|prior-test ; uv run nba backtest
- uv run nba schedule install   # Windows Task Scheduler, 7:00 AM ET, wake + run-if-missed
- uv run pytest ; uv run ruff check
- Claude: /update /h2h /quadrant /rebuild /check ; agents data-validator, model-reviewer

## Daily automation
scripts/daily_update.ps1 (Task Scheduler "nba-update", 07:00): pull (clean tree only) → update → check → commit snapshot →
(if remote) pull --rebase -X theirs, push → nba site → scripts/publish_pages.ps1 (docs/ → gh-pages, single force-pushed
commit; skipped if the site build fails). Building after the pull matters: without it the PC built from
yesterday's code and published it over the cloud site (Dec 17: old Moneyball page went live again).
GitHub: build.yml = lint+tests+check on snapshot push (Issue on failure); fallback.yml = "Daily cloud refresh",
the MAIN daily update since 2026-12-11 (owner: no PC needed). GitHub fired its 11:00/13:30 UTC crons 15-19 h late
(they landed the evening before and skipped), and even 96 slots a day give only 4-5 runs at random hours. Builds
happen only 5 AM-noon New York time (workflow env WINDOW_*) when today's snapshot is missing; since 2026-12-21 a run
that arrives up to 5.5 h before 5 AM (MAX_WAIT_MINUTES) sleeps in job `wait` until 5:01, then job `fallback`
checks out the newest main and builds, so one overnight arrival is enough. Other runs exit in seconds. The reliable trigger is a push to main that changes
.github/refresh-request (a daily outside trigger writes the time into it) or fallback.yml. It keeps gh-pages' preview/. The commit step fetches, keeps a snapshot that reached main
meanwhile (the local full run), else rebases (-X theirs) and pushes, 4 tries. A local run is optional and
upgrades the day to full.
Manual: `gh workflow run fallback.yml` ignores the window; `-f force=true` rebuilds today's PARTIAL snapshot (before tip-off;
verified end to end on GitHub 2026-12-11, run 48910613448). Guards (R1, 2026-12-17): a partial/backfill run never replaces a
full snapshot (`SnapshotDowngrade` before the warehouse is touched; fallback.yml keeps it even with force; only preview.yml
passes `--allow-downgrade`); the cloud job builds and checks the site BEFORE committing, so a broken build commits nothing and
the next slot retries; publish_pages.ps1 runs `nba site-check` before its force-push; daily_update.ps1 exits non-zero (Task
Scheduler retries the publish via logs/published-<date>). watchdog.yml (12:34 + 15:34 New York) opens one issue a day when a
game day has no snapshot or gh-pages is > 20 h old. Every workflow job has timeout-minutes. Bot pushes (GITHUB_TOKEN) do not trigger build.yml. docs/ is NOT tracked on main.

## Status (update at the end of every session)
The active work queue is **BACKLOG.md**; run `/next` to plan and build the top item.
- [x] Phases 0, 1, 2a (2026-12-08): scaffold, ingestion, backfill from opening night, Excel-style models, checks, daily task
- [x] 2b empirical-Bayes shrinkage — DEFAULT (owner decision: Best Player = talent; missed games penalized in awards/MV)
- [x] 3a own RAPM (stints from GameRotation+PBP, λ=2000 by CV, calibrated SEs; xRAPM = BPM prior, scale 0.5)
- [x] 3b impact ensemble — ON since 2026-12-09 (`impact_block: player_impact_ensemble`); DARKO/LEBRON/EPM CSVs not yet supplied
- [x] 4 Most Valuable, role clustering (GMM/BIC), awards (MVP/DPOY/ROY/6MOY/MIP/Clutch); history.py scores 2017-18..2025-26
- [x] 5 season sim (10k, play-in + bracket, 0.5 s) for every snapshot
- [x] 6 backtest: team-level r ≈ 0.78; optimized blend gains nothing out-of-sample → hand-set weights kept (reports/)
- [x] 7 comps + head-to-head ; [x] 8 static site (docs/) ; [x] 9 automation (workflows verified on GitHub 2026-12-09)
- [x] DPOY uses its own `dpoy` block (defense_score + raw DBPM + RAPM D + DWS + BLK% + minutes, league-wide
      percentiles); backtest top-5 overlap 0.29 -> 0.60. Player rankings keep position-adjusted defense_score.
- [x] DRAFT weights approved by owner 2026-12-09 (weights.yaml blocks, xRAPM prior 0.5, sim regress_games 20)
- [x] GitHub: public repo johnbrassardistryinghard/nba-analyzer (2026-12-09); Pages from gh-pages at
      https://johnbrassardistryinghard.github.io/nba-analyzer/ ; CI, Check snapshot and fallback verified green.
      Commits use the GitHub noreply email (repo-local git config). gh is the git credential helper.
- [x] DARKO pulled automatically each day from darko.app (src/nba/ingest/darko.py; manual CSV < 2 days old wins).
- [x] Site overhaul (2026-12-09): "broadcast" theme — Oswald/Inter, navy + red accent, headshots/logos hot-linked
      from cdn.nba.com (src/nba/site/brand.py; never stored), leaderboards, hero cards, logo markers on team
      quadrants via HTML overlay in site.js (cdn.nba.com has no CORS, so Plotly layout images can't load them).
- [x] S3 My Team (2026-12-09): src/nba/site/team_pages.py builds teams/<ABBR>.html + team.html picker.
- [x] S4 Weights Studio (2026-12-09): docs/weights.html, src/nba/model/studio.py, config/presets.yaml (site-only;
      never changes weights.yaml), `nba studio fit` (Front Office, reports/front_office.md). JS core
      src/nba/site/static/studio_core.js must mirror scale.composite (tests/test_studio.py runs it in node).
- [x] S5 Moneyball (2026-12-09): BBRef /contracts/players.html (cloud-safe, 1 req/day; failure is non-fatal)
      → salary via bbref_id; team payroll = full contracts list. WAR = ensemble VORP × 2.7 (owner choice);
      config season.yaml `moneyball`. Σ worth = Σ salary by construction. docs/money.html (nav "Money").
- [x] S6 Lineups (2026-12-09): stints + CDN schedule → 2/3/5-man units per team; lineups.parquet per snapshot
      (cloud runs too since S11: stints are committed). exp_net = Σ RAPM of the five on
      court; closing = last 5 min of Q4/OT within 5. Config season.yaml `lineups`. Team pages rank by exp_net.
- [x] Repo security (2026-12-09): rulesets block force-push/deletion of main (gh-pages: deletion only, it is
      force-pushed by design); Dependabot alerts + updates, CodeQL default setup, private vuln reporting,
      SHA-pinned actions, Actions allow-list. Never add "require PR" / required status checks: the daily job
      and fallback.yml push straight to main.
- [x] S7 Shot quality (2026-12-09): stats.nba.com shot locations (5 zones; not cloud-safe, columns absent on
      fallback snapshots) → src/nba/model/shots.py: xefg, shot_selection, shot_making (shrunk × FGA/(FGA+k)),
      zone freqs; teams also opp_. Config season.yaml `shot_quality` (k = 780 from `nba shots` split-half,
      reports/shot_quality.md). Site sends selection/making to JS in eFG points, blank under min_fga.
- [x] S8 This Week (2026-12-09): src/nba/model/weekly.py (movers from committed snapshots) + site/thisweek.py;
      Monday snapshots write posts/<date>.md once (kept as published; `nba post [--all] [--force]`), daily job and
      fallback.yml `git add posts`. Exact week lines come from the ESPN box store (`boxscores.player_logs`, every run;
      stats.nba.com game log only if the store is empty, never on GitHub). `nba weekly [--compare-logs]` → reports/.
- [x] S9 Trade machine (2026-12-09): src/nba/model/trade.py (Δ rating = net_per_impact × Σ(impact − repl)·mpg/48
      in − out; salary rule) + docs/trade.html, data/trade.js (remaining schedule from cdn.nba.com at build time).
      src/nba/site/static/sim_core.js must mirror model/sim.py::simulate (tests/test_trade.py: node parity test).
      Config season.yaml `trade` (repl −0.98, slope 1.36 from `nba trade fit` → reports/trade.md; OOS r 0.49).
- [x] S10 Games (2026-12-10): ingest/espn.py (cloud-safe: injury statuses only, never news text; today's line),
      model/games.py (game line, absences = trade value × gp share, b2b, backtest, track record), model/props.py
      (recency minutes × per-minute rates, negative binomial; form from the ESPN box store `boxscores.gamelog` on every
      run since S13), site/games_page.py + games.html. The daily update
      freezes snapshots/<date>/{games,injuries,props}.parquet before tip-off (never rewritten by `nba build`).
      static/games_core.js must mirror games.py/props.py (tests/test_games.py node parity). Config season.yaml
      `games` (`nba games fit` → reports/games.md + games.json; margin SD kept at 12.5, not fitted: too noisy).
- [x] Fallback fix (2026-12-11): first real cloud fallback run failed (CDN 403 → no schedule → freshness).
      ESPN schedule fallback + id map; fallback.yml is now the main daily job (11:00 + 13:30 UTC); the optional
      local task also runs at logon
      (daily_update.ps1 exits early if today's full snapshot is committed and pushed). Re-run
      `nba schedule install` on the PC; enable wake timers and sleep (not shut down) overnight.
- [x] Cloud snapshots complete (2026-12-11): a cloud run had shipped with no PPG/RPG/position/RAPM. Now BBRef
      per-game + league page fill box/team stats (only what stats.nba.com did not); slow columns (position, draft,
      RAPM, clutch, shot quality, team ORB/DRB%) carry forward from the newest FULL snapshot (clean/carry.py,
      season.yaml `cloud_carry_forward`, meta.carried_forward); MIP prior from `history.score_season_cloud`.
      Model Check "site stat columns present" fails a snapshot missing PPG/RPG/APG/STL/BLK/position/net_rtg.
- [x] S11 piece 1 (2026-12-11): cloud RAPM + lineups from ESPN play-by-play stints (committed data/stints/);
      `nba rapm migrate [--rebuild]`, `nba rapm espn-compare` → reports/rapm_espn.md (r 0.996 vs stats.nba.com).
      meta.carried_forward now lists only columns with no fresh value; the site banner names just those.
- [x] S12 Past games (2026-12-12): ESPN box scores (summary payload shared with the ESPN stints, cache key
      summary_v2) → data/boxscores/; model/gamelog.py (team game log, per-game team stats, player averages);
      site/boxscore_pages.py: Games "Results" (+ data/box/<date>.js on demand, `games.html#g=<id>`), team pages
      "Team stats" + "Game log", player pages "Game log". Config season.yaml `boxscores`.
- [x] S11 piece 3 (2026-12-13): cloud shot quality from ESPN shot coordinates (ingest/shots_espn.py → data/shots/;
      zone geometry season.yaml `shot_quality.espn`; ESPN summary cache key summary_v3). Joined only when stats.nba.com
      zones are absent; `nba shots --espn` → reports/shot_quality_espn.md (selection r 0.997). Left on cloud days:
      position, clutch, team ORB/DRB%.
- [x] S11 piece 4 (2026-12-13): This Week lines from the ESPN box store on every run (cloud days exact, no ≈);
      `nba weekly --compare-logs` → reports/weekly_lines.md (99.96–100% of player-weeks identical). S11 done.
- [x] S13 (2026-12-13): props form from the box store on every run (cloud props exact, with 3PM; identical to the
      stats.nba.com game log: `nba games fit --compare-box` → reports/props_box.md). Model Check "box score for every
      final game" (fails past season.yaml `boxscores.check_grace_days`, warns on newer gaps).
- [x] S14 (2026-12-13): mRAPM = RAPM with last season's RAPM as prior (scale 0.5, rapm.yaml `prev_season_scale`;
      2025-26 from 1,226 ESPN games). Owner 2026-12-17: rankings now use mRAPM. Out of sample it
      beats pure RAPM at all 3 cuts, pooled MSE 5085.3 vs 5092.6 (intercept 5103.6): reports/rapm_prior.md.
- [x] Daily refresh fix (2026-12-14): GitHub ran the twice-daily crons 15-19 h late, so they skipped; fallback.yml now
      hourly with a 5 AM-noon ET build window, rebase-before-push, and a run on any push that changes it.
- [x] Refresh fix 2 (2026-12-16): the hourly cron fired twice in 48 h; slots every 15 min + push trigger on
      .github/refresh-request for an outside daily trigger; the refresh keeps gh-pages preview/ (branch previews).
- [x] S15 Win drivers (2026-12-15): `nba wins pull` (BBRef league pages 1996-97+, cached forever →
      data/ref/team_seasons.parquet + players_prev_season.parquet; run on a PC/Codespace, BBRef blocks some proxies),
      `nba wins fit` → config/win_drivers.yaml (frozen prices, era, CV) + reports/win_drivers.md (model/win_drivers.py),
      `nba wins value` → reports/factor_wins.md (model/factor_value.py: player four-factor ratings + RAPM D),
      `nba wins skills` → reports/skill_prices.md + skill_prices in win_drivers.yaml (Hakes-Sauer salary test).
      money.html sections from site/money_wins.py (box store + frozen yaml at build time; failure drops sections).
      Worth/surplus stay impact-based (half-season test r 0.62 vs factor 0.59). Config season.yaml `win_drivers`.
- [x] S15b (2026-12-16, merged to main on owner yes 2026-12-16): player formula
      (`nba wins formula`, model/player_formula.py, win_drivers.yaml `player_formula`; box-score offense fitted to
      RAPM O + RAPM D) and Moneyball page v3 (site/money_page.py + static/moneyball.js; falls back to the S15 page if
      the formula is missing). Team evaluation (`money.html#t=<ABBR>`: who adds and costs wins, best/worst stat) and
      replace-a-star (`#s=<id>`, season.yaml `formula_replace_stars`) sit under the board. site.css and moneyball.js
      load with ?v=<hash> (Pages caches 10 min). The branch also carries the preview workflow (preview.yml, site/preview.py).
      Story (owner video plan): `nba wins surplus` (model/surplus.py, win_drivers.yaml `surplus`, reports/surplus.md):
      two seasons (a minute now counts 2x last season's), pulled toward a typical player by k minutes (fitted 1995),
      deal type (rookie scale / minimum = own list), robustness grid; site/money_story.py scenes top money.html.
      Age curve ON (2026-12-16): BBRef BPM back-to-back seasons 2005-2026 (6,837 pairs) → data/ref/player_seasons.parquet,
      pulled by ref-data.yml (non-main branches only; push a change to .github/ref-request; it commits the parquet,
      win_drivers.yaml and reports/surplus.md back to the branch, then push anything to rebuild the preview).
      Locally: `nba wins pull-aging` then `nba wins surplus` (BBRef blocks some proxies).
- [x] Program v4 (2026-12-17, owner): models / features / reliability, interleaved, reliability first (BACKLOG S16-S26).
      A rebuilt model goes live when it beats the current one out of sample; fitted values replacing weights.yaml settings
      are still proposed first. mRAPM now feeds rankings (ensemble `fallback: rapm` on days without it; DPOY mrapm_d).
- [x] S16 R1 run guards and alarms (2026-12-17): snapshot downgrade guard, site check before publish, no 4xx retries,
      `nba watchdog` + watchdog.yml, job timeouts.
- [x] S17 M1 game ratings (2026-12-17, live): model/ratings.py ridge on box-store margins (opponent + recency adjusted,
      last season's rating as fading prior; season.yaml `game_ratings`) → teams `game_rtg`, used by sim, Games, props,
      trade. Sim win prob = Φ(margin/12) (sim_core.js mirrors). OOS 2026-27 log loss 0.643 vs 0.649 (reports/game_ratings.md).
- [x] S18 F1 (2026-12-17): standings.html (model/standings.py: box-store records, basic NBA tiebreakers, GB, magic and
      elimination numbers, remaining SOS; site/standings_page.py), team-page "Rest of the schedule", header search on
      every page (payloads.search_js → data/search.js; static/search_core.js ranks, node-tested; site.js UI).
- [x] S19 M2 (2026-12-18, live): model/strength.py roster rating (mRAPM × projected minutes from the box store,
      healthy roster = seen in 21 days) blended with M1: game_rtg = 0.358 results_rtg + 0.427 roster_rtg (season.yaml
      `team_strength`, weights fitted walk-forward). OOS 392 games: sim view log loss 0.6227 vs 0.6375; Games view
      (who played) 0.6197 vs 0.6317 for the old absence rule (December: old rule better). Games page absences = roster
      change (strength_absences; games_core.js strengthAdj mirrors, node-tested). Lineups keep pure RAPM (mRAPM no better).
- [x] S20 F2 (2026-12-20): game previews docs/games/<id>.html for every own-day stored prediction + today's slate
      (site/preview_pages.py; rebuilt from that morning's frozen games/injuries/props/teams + box store form/series),
      Games page "Report card" (model/report_card.py: picks and props graded against the box store; replaces the CDN
      track record), `nba games card`, docs/feed.xml RSS (season.yaml `feed`; site check parses it).
- [x] Refresh fix 3 (2026-12-21): 96 slots/day still gave 4-5 runs at random hours, often outside 5 AM-noon (Dec 19
      landed 9:49, Dec 21 none). Overnight arrivals now sleep until 5:01 AM and build (job `wait`, fallback.yml).
- [x] S21 R2 code split (2026-12-22): win-driver loading in model/wins_data.py (cli_wins = commands only); site/
      build.py = build() only, helpers in site/components.py, loading in site/data.py, JS payloads in site/payloads.py,
      pages in site/pages.py + player_pages.py; static/site.js = shared core (NBA.u), page code in static/page_*.js
      (scripts load with ?v=js_ver); one copy of usd/signed (nba/fmt.py) and wcorr/bench_level (model/stats.py).
      tests/test_e2e.py: offline run_update + site.build from tests/fixtures/e2e (refresh with scripts/make_e2e_fixture.py;
      DARKO/CSV metrics never go in it). daily_update.ps1 pull --rebase now uses --autostash (Dec 21: a dirty tree blocked the push).
- [x] S22 M3 sim v2 (2026-12-27, live): season.yaml `sim`: weekly rating drift 0.5 per √day (fitted on 2025-26, wins
      on 2026-27) + ESPN return dates (ingest/espn.py keeps details.returnDate, never text; strength.return_schedule:
      players ruled out stay off the roster rating until then; long-absent rejoin lost, off) → snapshots/<date>/
      sim_adj.parquet + returns.parquet (Outlook "Expected returns"). sim_core.js mirrors (sched [h,a,week,adjH,adjA]).
      `nba sim backtest` → reports/sim.md (model/sim_eval.py). Preseason roster prior (ratings.preseason_ratings,
      game_ratings.preseason_weight) built but OFF: it lost after Oct. Return-date backtest needs the local ESPN cache.
- [x] BBRef empty-page guard (2026-12-27): BBRef served its advanced + per-game pages without the table and the run
      logged ok with every BPM/VORP/WS/PER/salary null. Fetcher.cached(valid=) retries and never caches a page that
      fails its check (refetches a bad cached copy); BBRef pages must parse to ≥ 1 row, else the source fails (partial).
      Model Check "BBRef advanced + contracts present" warns on any non-backfill snapshot without BPM or salary.
      Same day the cloud refresh failed twice (issues #7, #8): BBRef is its player base, so 0 players and a site-build
      crash. run_update now stops right after the join when no source gave players (PipelineError, nothing written).
- [x] S23 F3 shot charts (2026-12-29): per-shot store data/shots_xy/ (same ESPN summary fetch as the zones; backfill
      481/481 games, zone counts identical in 480/480). model/shot_chart.py: pointy-top hexes (season.yaml `shot_chart`),
      FG% vs league per hex shrunk by shrink_fga. static/shotchart.js draws player hexes (player pages, ≥ min_fga) and
      box-score dots (data/box/<date>.js `s`, player menu); node-tested. daily_update.ps1 + fallback.yml git add it.
- [x] S27 design pass (2026-12-29): components.py NAV_GROUPS (six header items; the flat NAV, search and the site check
      derive from it), REDIRECTS (value/quadrants/explore.html), charts.html (three views), Best Player / Most Valuable
      switch on players.html (page_players.js VIEWS). Panels: section(..., how="") = one plain sentence + "How this
      works" toggle; fill_rows() picks thirds/halves so rows have no gap. Tables: text columns carry class `l` on BOTH
      th and td, everything else is right-aligned (e2e test checks every server-built table). Red (--accent) = current
      page only; --good/--bad = theme.GOOD/BAD.
- [x] S28 Moneyball, the front-office version (2026-12-30): one worth everywhere = `value_usd` (model/money.py; the
      player formula only explains it, `pf_rest` = what the box score misses). model/front_office.py::load_day → D["money"]
      feeds money.html, player contract bands and team cap sheets: projection.py (WAR 1-5 seasons out, fitted on BPM,
      `predict_impact` puts it back on the impact scale), contract_value.py (options, cap growth, 80% range), market.py,
      team_value.py (run in the pipeline, ~45 s; `anchor` puts it on the Outlook's odds). Config season.yaml
      `contract_value` (cap lines: add each season's official ones), fits in win_drivers.yaml `projection`, `market_price`.
      money.html = templates/money.html, three tabs (site/money_page.py, money_story.py, capsheet.py) + data/money.js read
      by static/moneyball.js (#p= player, #s= replace, #t= team, #c= cap sheet). No contract value under a 250-minute pace.
      BBRef: a player waived by one team and signed by another is listed twice with the SUM; `split_two_teams` reads those
      teams' own pages (~10 more requests a day). tests/test_e2e.py checks one worth per player across the pages.
- [ ] Owner to-do: LEBRON CSV (no automatic source found; BBall Index access appears to be app/subscription)
- [x] Phase 10 backlog: lineups (S6), shot-quality xFG (S7), weekly post (S8), trade machine (S9) all shipped
