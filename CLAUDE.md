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
- stats.nba.com blocks cloud IPs: never call it from GitHub Actions. Cloud jobs use `--cloud-safe-only` (cdn.nba.com + BBRef + pbpstats).
- Pipelines are pure functions: DataFrame in, DataFrame out. **polars** everywhere; numpy only inside scipy/sklearn/scoring math.
- Every new model function needs a pytest test with a hand-computed fixture (see tests/test_player.py).
- Charts: Plotly, dark theme, one shared theme module; all charts via site/charts/quadrant.py or the shared theme.
- Notebook exploration uses VS Code `# %%` cells in notebooks/.
- Windows dev box: run commands with `uv run`; uv lives in %USERPROFILE%\.local\bin.

## Data layout
- `data/raw/` – raw API cache (gitignored)
- `data/warehouse/<date>/{players,teams}_joined.parquet` – wide pre-model tables (gitignored); `nba build` rescoring reads these
- `data/snapshots/<date>/{players,teams}.parquet + meta.json` – slim scored snapshots (**committed**, ~90 KB/day). `meta.coverage` = full | partial | backfill
- `data/runs.parquet` – run history (committed); `data/warehouse.duckdb` – views over all snapshots
- Backfilled snapshots (opening night → 2026-12-07) come from date-filtered stats.nba.com only: no BBRef (BPM/VORP/WS/PER) and no pbpstats on/off, so `fallbacks:` in weights.yaml substitute stats.nba.com proxies (PIE, on-court ratings, STL/BLK per game) and composites re-weight over what is available.

## Commands
- uv run nba doctor             # source health check
- uv run nba update             # ingest + model + snapshot (+ freshness check)
- uv run nba update --cloud-safe-only
- uv run nba backfill --start YYYY-MM-DD --end YYYY-MM-DD
- uv run nba build [--all]      # rescore snapshot(s) after a weight change (site later)
- uv run nba check              # Model Check suite
- uv run nba top -n 20
- uv run nba shrink estimate [--dry-run] ; uv run nba shrink compare [--date]
- uv run nba schedule install   # Windows Task Scheduler, 7:00 AM ET, wake + run-if-missed
- uv run pytest ; uv run ruff check

## Status (update at the end of every session)
- [x] Phase 0 scaffold, Phase 1 ingestion (nba_stats, nba_live, bbref, pbpstats, csv_metrics), backfill, Phase 2a Excel-style models, Model Check, local daily task
- [x] Phase 2b empirical-Bayes shrinkage — DEFAULT since 2026-12-08 (owner decision: Best Player = talent; missed games are penalized in awards/Most Valuable, not here). `config/shrinkage.yaml` holds k per metric (split-half from player game logs, else method of moments; on/off uses on×off effective exposure). Re-run `uv run nba shrink estimate` ~monthly (then `nba build --all`); `uv run nba shrink compare` contrasts excel_baseline / empirical_bayes / none. Known: on/off k is capped (no detectable signal at 24 games) until RAPM (Phase 3a). Better k from multi-season data comes with Phase 6.
- [ ] Phase 3a own RAPM; 3b impact ensemble (needs DARKO + LEBRON CSVs in data/raw/darko, data/raw/lebron)
- [ ] Phase 4 value/roles/awards (needs per-100, shooting zones, clutch endpoints)
- [ ] Phase 5 sim; Phase 6 backtest/optimize; Phase 7 comps/H2H; Phase 8 site; Phase 9 cloud workflows
- Weight blocks marked DRAFT in weights.yaml await owner review.
