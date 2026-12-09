---
description: Run today's update + Model Check and summarize what changed vs yesterday
---
1. Run `uv run nba update` then `uv run nba check`. If either fails, show the error and the last 30 log lines from logs/ and stop.
2. Load the two most recent snapshots (data/snapshots/<date>/players.parquet, awards.parquet, sim.parquet) with polars and report:
   - Risers / fallers: the 5 biggest Best Player increases and decreases among qualified players.
   - Award movement: changes in the MVP, DPOY and ROY top 5 (new entries, rank changes).
   - Team outlook: the biggest changes in title % and playoff %.
3. Keep it to one short table per item. Do not modify any config.
