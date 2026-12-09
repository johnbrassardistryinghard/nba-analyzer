# NBA Season Analyzer v2

A Python rebuild of the "2026-27 NBA Season Analyzer" Excel workbook. Every player and team score is a 0–100 composite with transparent, configurable weights (`config/weights.yaml`). Data is pulled daily and kept as a history of snapshots.

## Quick start (Windows)

```powershell
uv sync
uv run nba doctor        # are all sources reachable?
uv run nba update        # pull, model, snapshot -> data/snapshots/<today>/
uv run nba check         # Model Check suite
uv run nba top -n 20
uv run nba schedule install   # daily 7:00 AM task
```

## Sources
| Source | Used for | Cloud-safe |
|---|---|---|
| stats.nba.com (`nba_api`) | per-game, advanced, hustle, defense dashboard, team ratings and Four Factors, game logs, positions | no |
| cdn.nba.com | full schedule and final scores (W-L, MOV, SRS/SOS, last-10, freshness) | yes |
| Basketball-Reference | BPM/OBPM/DBPM, VORP, WS, PER, GS, STL%/BLK% | yes |
| pbpstats | on/off net rating, team possessions | yes |
| DARKO / LEBRON / EPM CSVs | impact ensemble (Phase 3); drop files in `data/raw/<metric>/` | n/a |

## Tuning weights
Edit `config/weights.yaml`, then run `uv run nba build --all` to rescore every snapshot.
