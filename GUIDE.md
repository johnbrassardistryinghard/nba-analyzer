# NBA Season Analyzer: a guide for users and stakeholders

**Site:** https://johnbrassardistryinghard.github.io/nba-analyzer/
**Covers:** the 2026-27 season site as of December 10, 2026.
**Read this if** you need to explain what the site shows, how each number is calculated, how much to trust it, and how it is checked.

The short version: every day the site pulls public NBA data and turns it into 0–100 scores for players and teams. It runs 10,000 simulations of the rest of the season, and prices every game on tonight's schedule. Every model on it is tested against games it did not see. The results of those tests, including the weak ones, are published in `reports/` and summarized in [section 8](#8-quality-assurance).

---

## Contents

1. [The one idea behind every score](#1-the-one-idea-behind-every-score)
2. [Glossary: what each stat means](#2-glossary-what-each-stat-means)
3. [The scores and how they are built](#3-the-scores-and-how-they-are-built)
4. [Page by page](#4-page-by-page)
5. [The models in more depth](#5-the-models-in-more-depth)
6. [Awards](#6-awards)
7. [Data sources and the daily update](#7-data-sources-and-the-daily-update)
8. [Quality assurance](#8-quality-assurance)
9. [Known limits](#9-known-limits)
10. [Questions people ask](#10-questions-people-ask)
11. [Where things live (for maintainers)](#11-where-things-live-for-maintainers)

---

## 1. The one idea behind every score

**A score of 0–100 is a percentile.** A player with an Offense score of 80 rates better on offense than 80% of the comparison group. Three rules apply to nearly every score on the site.

- **Compared against qualified players.**
  - A player qualifies with at least 12 games and 15 minutes per game.
  - Early in the season the games bar is lowered to half of the most games any team has played, so October rankings still mean something.
  - Players who don't qualify still get scores, measured against the same qualified group.
- **Defense is compared within position.** Guards are ranked against guards, forwards against forwards, centers against centers. Without this, every center would out-block every guard and the defense score would just measure height.
- **Small samples are pulled toward average.** This is called *shrinkage*: a player with 80 minutes of 70% shooting has not proven he is a 70% shooter.
  - shrunk value = w × observed + (1 − w) × position average
  - w = minutes ÷ (minutes + k)
  - Each stat gets its own k, measured from how stable that stat is from one half of a player's games to the other. Usage rate is stable within a few games (k = 25 minutes). True shooting % needs far longer (k ≈ 590 minutes).

**A composite score** (Offense, Defense, and so on) is built in three steps:
1. Convert each ingredient stat to a percentile. When lower is better, as with turnovers, the stat is flipped first.
2. Multiply each percentile by its weight.
3. Average the results.

If some ingredients are missing for a player, the weights of the ones that exist are re-scaled. A composite needs at least 40% of its weight present (50% for Best Player), otherwise it is left blank.

All weights live in one file, `config/weights.yaml`. They were approved by the owner and are never changed without approval. The Methodology page on the site is generated from that file, so it always shows the weights actually in use.

---

## 2. Glossary: what each stat means

Percentages are stored as fractions (0.576) and shown as percents (57.6%). "Per 100" means per 100 possessions, which removes the effect of a team playing fast or slow.

### Box-score and efficiency stats

| Stat | Plain meaning | How it is calculated |
|---|---|---|
| **PTS / REB / AST / STL / BLK per game** | Counting stats per game | Totals ÷ games played |
| **MPG** | Minutes per game | Minutes ÷ games |
| **TS%** (true shooting) | Scoring efficiency, counting 3s and free throws properly | PTS ÷ (2 × (FGA + 0.44 × FTA)) |
| **eFG%** (effective FG%) | Shooting % where a made 3 counts 1.5× | (FGM + 0.5 × 3PM) ÷ FGA |
| **USG%** (usage) | Share of team plays a player finishes while on the floor | Shots, free-throw trips and turnovers he uses ÷ team's, while he plays |
| **TOV%** | Turnovers per play used (lower is better) | TOV ÷ (FGA + 0.44 × FTA + TOV) |
| **STL% / BLK% / DRB%** | Share of opponent possessions ending in his steal / of opponent 2-point shots he blocks / of available defensive rebounds he grabs | Basketball-Reference definitions |
| **Hustle per 36** | Deflections + contested shots per 36 minutes | stats.nba.com hustle tracking |
| **Opponent FG% vs expected** | How much worse opponents shoot when he is the closest defender (lower is better) | stats.nba.com defensive tracking |
| **Availability** | Share of his team's games he has played | Games played ÷ team games |
| **Team load** | How much of the team runs through him | Average of his share of team minutes, points and assists |

### Impact metrics ("how much does he help his team win?")

| Stat | Plain meaning | Source / method |
|---|---|---|
| **BPM / OBPM / DBPM** (Box Plus/Minus) | Points per 100 he adds over an average player, estimated from the box score; split into offense and defense | Basketball-Reference |
| **VORP** | BPM turned into a volume number: impact over a replacement-level player, times how much he plays | Basketball-Reference |
| **WS, WS/48** (Win Shares) | Team wins credited to the player; per 48 minutes is the rate version | Basketball-Reference |
| **PER** | One-number box-score efficiency rating (league average = 15) | Basketball-Reference |
| **PIE** | stats.nba.com's share-of-game-events rating | stats.nba.com; used only as a stand-in when BPM/PER are unavailable |
| **On/off** | Team net rating with him on the floor minus with him off | pbpstats |
| **RAPM** | Our own plus-minus: how the score changes when he is on the court, adjusted for every teammate and opponent | Ridge regression on play-by-play "stints" ([5.2](#52-rapm-our-own-plus-minus)) |
| **xRAPM** | RAPM that starts from a box-score guess (half of BPM) instead of zero | Same regression, labelled separately |
| **DARKO DPM** | A respected public projection of player impact | darko.app by Kostya Medvedovsky, pulled daily |
| **Impact ensemble** | Our blend of the impact models above, in points per 100 | [5.3](#53-impact-ensemble) |
| **Model disagreement** | How much the impact models disagree about a player | Spread of the members' scores |
| **WAR** | Wins above replacement, used on the Money page | Ensemble VORP × 2.7 |

### Team stats

| Stat | Plain meaning |
|---|---|
| **ORtg / DRtg** | Points scored / allowed per 100 possessions |
| **Net rating** | ORtg − DRtg: how many points per 100 a team beats opponents by |
| **Pace** | Possessions per 48 minutes |
| **MOV** | Average margin of victory |
| **SRS** | Margin adjusted for opponent strength: each team's rating is solved so that home rating − away rating best fits every game's margin |
| **SOS** | Strength of schedule = SRS − MOV |
| **Last-10 margin** | Average margin over the last 10 games (recent form) |

### Shot quality

| Stat | Plain meaning |
|---|---|
| **Expected eFG (xeFG)** | The eFG% a league-average shooter would post on the same shots, from where they were taken (rim, paint, mid-range, corner 3, above-the-break 3) |
| **Shot selection** | xeFG minus the league's: are his looks good ones? |
| **Shot making** | Actual eFG minus xeFG on those shots: does he beat the expectation? Shrunk toward 0 for small samples |
| **Shot chart (player page)** | Every located shot this season (ESPN coordinates) grouped into 1.5 ft hexagons. Bigger hex = more attempts there; blue = he shoots better than the league from that spot, red = worse. The difference is pulled toward the league's for spots with few shots (8 shots of league average are added), so one lucky make does not turn a hex blue. Players with fewer than 25 located attempts get no chart |
| **Shot chart (box score)** | Both teams' shots from that game: filled dot = made, x = missed. Pick a player in the menu to highlight his shots |

### Words used about model accuracy

| Term | Meaning |
|---|---|
| **Out of sample / walk-forward** | The model is tested on games it did not see. Walk-forward means each prediction only uses data from before that day. |
| **r (correlation)** | 1 = perfect straight-line agreement, 0 = no relationship |
| **RMSE / MAE** | Average size of a miss (RMSE weights big misses more) |
| **Brier score** | Accuracy of probabilities: the average of (forecast − outcome)², where the outcome is 1 or 0. Lower is better. Always saying 50% scores 0.25. |
| **Log loss** | Another probability score that punishes confident misses hard; lower is better |
| **Calibration** | Whether "60%" really happens about 60% of the time |

---

## 3. The scores and how they are built

### Player scores

**Offense.**

| Ingredient | Weight |
|---|---:|
| Points per game | 20% |
| Offensive BPM | 20% |
| True shooting % | 15% |
| Assists per game | 15% |
| Offensive Win Shares | 10% |
| Usage | 10% |
| Turnover % (lower is better) | 10% |

**Defense** (percentiles within position group; players under 100 minutes get no defense score).

| Ingredient | Weight |
|---|---:|
| Defensive BPM | 30% |
| Defensive Win Shares per 48 | 15% |
| Steal % | 12.5% |
| Block % | 12.5% |
| Defensive rebound % | 10% |
| Hustle per 36 | 10% |
| Opponent FG% vs expected (lower is better) | 10% |

**Impact.**

| Ingredient | Weight |
|---|---:|
| Impact ensemble | 75% |
| Ensemble VORP (volume) | 15% |
| Win Shares per 48 | 10% |

**Workload.**

| Ingredient | Weight |
|---|---:|
| Minutes per game | 40% |
| Availability | 25% |
| Usage | 20% |
| Total minutes | 15% |

**Two-Way** rewards players who are good at both ends. It is 75% the weaker of Offense and Defense plus 25% the stronger, so an elite scorer who can't defend doesn't top this list.

**Best Player** (the headline ranking: "how good is he?").

| Ingredient | Weight |
|---|---:|
| Offense | 35% |
| Impact | 35% |
| Defense | 20% |
| Workload | 10% |

Best Player measures talent, not availability. Missed games are penalized in Most Valuable and the awards instead, by the owner's decision.

**Tiers**, by Best Player rank among qualified players:

| Tier | Rank |
|---|---|
| MVP Tier | 1–5 |
| All-NBA | 6–15 |
| All-Star | 16–30 |
| Starter | 31–75 |
| Quality Starter | 76–120 |
| Rotation | 121–200 |
| Bench/Developing | 201+ |

A non-qualified player gets the tier whose cutoff score he clears.

**Flags.**
- *Limited sample:* not qualified, or under 400 total minutes.
- *Injury flag:* has played under 60% of his team's games.

**Most Valuable** ("how much does his team depend on him?").

| Ingredient | Weight |
|---|---:|
| VORP | 25% |
| Team load | 25% |
| Win Shares | 20% |
| On/off | 15% |
| Availability | 10% |
| Team win % | 5% |

### Team scores

These are percentiles among the 30 teams.

| Score | Ingredients |
|---|---|
| **Offense** | ORtg 40%, eFG% 20%, turnover % 15% (lower is better), offensive rebound % 15%, free-throw rate 5%, points per game 5% |
| **Defense** | DRtg 40% (lower is better), opponent eFG% 20% (lower is better), opponent turnovers forced 15%, defensive rebound % 10%, steals 7.5%, blocks 7.5% |
| **Power** | Win % 30%, net rating 35%, SRS 35% |

---

## 4. Page by page

The header has six items: Home, Games, Players (Rankings, Award Races, Role Players, Compare), Teams (My Team,
Standings, Team Ratings, Season Outlook), Money (Moneyball, Trade Machine) and Tools (Charts, Weights Studio,
Methodology). This Week is linked from the dashboard and the footer, and the search box finds every page. A long
footnote shows one sentence; "How this works" opens the rest.

| Page | What it shows | How it is made |
|---|---|---|
| **Dashboard** | Top players and teams, this week's biggest risers, headline numbers | Today's scores and simulation |
| **This Week** | Risers and fallers in Best Player score, team movers, changes in playoff/title odds, award-race moves, headlines; an archive of Monday posts | Today's snapshot vs the latest one at least 7 days older. Only players ranked in the top 150 count (deep-bench swings are noise). Each Monday's post is frozen as published. |
| **Games** | Tonight's games: win %, spread, total, projected score, the sportsbook line, who's out; player props; a matchup tool; past results with box scores; a report card grading every stored pick and prop | [5.5](#55-game-odds-games-page), [5.6](#56-player-props-games-page) and [5.12](#512-game-previews-and-the-report-card) |
| **Game previews** | One page per game (`games/<id>.html`, linked from slate and result cards and team game logs): the pick against the market, who's out and what it costs, form, season series, tale of the tape, props; once final, the result and each prop's actual line | [5.12](#512-game-previews-and-the-report-card) |
| **My Team** | Pick a team (remembered in your browser) and open its page | Team pages are described below |
| **Team pages** | Record and projection, net rating, offense/defense ranks, playoff/title odds; best players; who carries the load; payroll and bargains; lineups (most-used units, best units on paper, closing lineups); shot profile; a link to the trade machine | Combines the player model, simulation, Moneyball, lineups and shot quality |
| **Player Rankings** (Players menu) | Every player, sortable and filterable, with a Best Player / Most Valuable switch | Player model and [Section 3](#3-the-scores-and-how-they-are-built). The old Value page redirects to the second view |
| **Player pages** | Skill profile (percentile bars), Best Player by day, shot profile, impact models side by side, the 5 most similar current players and 5 most similar past seasons (2017-18 to 2025-26) | Similarity = cosine similarity of the percentile profiles |
| **Weights** (Weights Studio) | Rebuild the whole ranking with your own weights; presets including "Front Office" | Recomputes Best Player in the browser from the same inputs; at default weights it reproduces the published scores (tested to within 0.05) |
| **Money** | Three tabs. Player values: paid, market price, worth and whole-contract value for every player. Tools: replace a star, value to his own team, team evaluation, cap sheets. The story: the most underpaid player, step by step | [5.9](#59-moneyball) |
| **Roles** | Role players grouped into archetypes (Rim-Protecting Big, Energy Big, 3&D Wing, Floor Spacer, Defensive Stopper, Connector, Slasher, Impact Glue Guy) with each player's 3 most distinctive traits | [5.10](#510-role-players) |
| **Awards** | MVP, DPOY, ROY, Sixth Man, Most Improved, Clutch races, plus an MVP "how voters will actually vote" model | [Section 6](#6-awards) |
| **Teams** | All 30 teams: Offense, Defense, Power scores, SRS, net rating, shot profile | Team model |
| **Standings** | Both conferences with games back, the play-in line, home / away / conference / division / last-10 records, streak, point differential, sim odds (top 6, play-in, playoffs, #1 seed), magic and elimination numbers, today's tiebreaks, remaining schedule strength. Every page also has a header search (players, teams, pages; press `/`) | model/standings.py |
| **Outlook** | Projected wins (with a 10th–90th percentile range), playoff %, top-6 %, play-in %, Finals %, title %, average seed, seed distribution | [5.4](#54-season-simulation-outlook) |
| **Trade** | Build a 2- or 3-team trade, check salaries, re-simulate the season before and after | [5.7](#57-trade-machine) |
| **Charts** (Tools menu) | Three views: team charts and player charts (two stats against each other, split into four stories, e.g. "efficient high-volume scorers"), and Build your own from any two stats. Replaces Quadrants and Explore; the old addresses redirect | Ready-made charts; Build your own runs in the browser |
| **Compare** | Head-to-head of any two players across categories, with a verdict | Category percentiles |
| **Methodology** | Every weight, shrinkage value and model setting in use | Generated from the config files each build |

---

## 5. The models in more depth

### 5.1 Shrinkage (small-sample protection)

Each rate stat is pulled toward its position group's average in proportion to how little a player has played (formula in [section 1](#1-the-one-idea-behind-every-score)). How strongly depends on the stat's own k, re-estimated from this season's data:

| Stat | k (minutes) |
|---|---:|
| Usage | 25 |
| Assists | 42 |
| Points | 57 |
| Blocks | 76 |
| Defensive BPM | 161 |
| BPM | 291 |
| Steals | 385 |
| True shooting | 590 |
| Opponent FG% vs expected | 1,450 |

On/off was found to carry no measurable stable signal this season, so it is shrunk almost entirely.

### 5.2 RAPM (our own plus-minus)

Play-by-play is cut into *stints*: stretches where the same ten players are on the floor. Stints come from stats.nba.com rotation data on local runs and from ESPN's game play-by-play on cloud runs; on the same 339 games the two give RAPM that agrees at r = 0.996 (reports/rapm_espn.md). Every game's stints are kept in the repository (`data/stints/`), so each day only adds the new games. For every stint, points per 100 possessions is modeled as the sum of the five offensive players' ratings minus the five defensive players' ratings, plus home court.

A ridge penalty pulls every player toward zero until the evidence says otherwise. Its strength (λ = 2,000 possessions) was chosen by cross-validation, grouped by game.

The output for each player:
- O-RAPM and D-RAPM, plus their sum (RAPM).
- A standard error.
- xRAPM, the same regression but starting from 0.5 × BPM instead of 0.
- mRAPM (multi-season), the same regression but starting from 0.5 × last season's RAPM (built from ESPN play-by-play of all 1,226 games of 2025-26). Fit as of Nov 1, Nov 15 and Dec 1 and scored on the following two weeks, it predicted better than pure RAPM at every cut, most clearly early in the season (reports/rapm_prior.md). Since 2026-12-17 it is the RAPM used in the rankings (the impact ensemble and DPOY), with pure RAPM standing in on any day without last season's prior.

### 5.3 Impact ensemble

Impact models disagree, and BPM, VORP and PER are largely the same information counted three times. The ensemble fixes this.

1. Each model is standardized against qualified players.
2. The models are blended. The planned members and weights:

| Member | Planned weight | Status |
|---|---:|---|
| DARKO | 25% | In use |
| EPM | 25% | Not supplied (subscription) |
| LEBRON | 20% | Not supplied (subscription) |
| Our RAPM | 15% | In use |
| BPM | 15% | In use |

3. Missing members' weight is spread over the rest, so today the blend is about 45% DARKO, 27% RAPM and 27% BPM.
4. The blend is converted back to BPM's scale, so it reads as points per 100.

*Ensemble VORP* = (ensemble + 2.0) × share of team minutes × team games ÷ 82. It is a volume version of the same number.

### 5.4 Season simulation (Outlook)

**Team rating** (points per 100 vs an average team; since 2026-12-17, season.yaml `game_ratings`):
- Every final game's margin per 100 possessions, adjusted for the opponent, home court (2.0) and back-to-backs (1.5),
  in one weighted ridge regression. A game 45 days old counts half.
- Each team starts from 75% of last season's final rating, worth 3 games of evidence, so the opening weeks lean on
  last season and the prior fades as games arrive.
- Tuned on all of 2025-26 and tested untouched on every 2026-27 game: log loss 0.643 vs 0.649 for the old formula,
  Brier 0.224 vs 0.229, picks right 65.4% vs 60.2% (reports/game_ratings.md; worse than the old one in December so far).
- The old formula (85% × net rating × g/(g+20) + 15% × last-10 margin) is still used for snapshots without `game_rtg`.

**Roster rating and the blend** (since 2026-12-18, season.yaml `team_strength`; model/strength.py):
- Each player's impact (mRAPM, points per 100 on the floor) times his expected minutes (mean of his last 10
  available games; a coach's-decision DNP counts as 0), for players seen in the last 21 days, minutes scaled to 240.
- Team rating = 0.358 × the results rating above + 0.427 × the roster rating (centred on the league). The weights
  were fitted game by game on earlier games only. Outlook, the sim, the Games page, props and the trade machine all
  use the blend (`game_rtg`); snapshots also keep `results_rtg` and `roster_rtg`.
- Walk-forward over 392 games of 2026-27: log loss 0.623 vs 0.638 for the results rating alone, Brier 0.217 vs
  0.221 (reports/team_strength.md; `nba games strength` refits the weights).

**10,000 simulated seasons.**
- In each one, every team's "true" rating is drawn around its estimate. The spread narrows as games are played (SD = 12.5 ÷ √(g + 20)).
- Since 2026-12-27 (S22, season.yaml `sim`) the rating also wanders week by week (a random walk, 0.5 points per 100
  per √day), so a game in April is less certain than tomorrow's, and players ruled out on that morning's ESPN injury
  report stay off their team's roster rating until ESPN's expected return date (Outlook lists them under
  "Expected returns"; a date after the season means out for the season). Players missing for more than 21 days are
  not added back on their date: that lost in the backtest.
- Each remaining game is then played with P(home wins) = Φ((rating difference + 2.0 home-court points) ÷ 12), the Games page formula (before 2026-12-17: 0.5 + 0.033 × the same, capped at 2–98%).
- After the regular season: top 6 per conference qualify, 7–10 go to the play-in (7v8, 9v10, then the loser of 7v8 vs the winner of 9v10), and best-of-7 series follow with home court to the better record.
- It runs in about half a second.

### 5.5 Game odds (Games page)

**Pre-game snapshot.** Each game is priced from team data through the night before.

**Margin (home team).**
- margin = (home rating − away rating − cost of absences) × expected pace ÷ 100 + 2.0 home court − 1.5 for a team on the second night of a back-to-back.
- Ratings are the same ones the season simulation uses. Expected pace blends both teams' paces, pulled toward the league average.

**Win probability.** Φ(margin ÷ 12.5), the normal distribution with a 12.5-point game-to-game spread. The spread and total follow from the margin:
- **Spread** = −margin.
- **Total** = pace × (home offense vs away defense + away offense vs home defense) ÷ 100, with each rating pulled toward the league average early on.
- **Projected score** = (total ± margin) ÷ 2.

**Absences.**
- Players listed *Out* or *Doubtful* on ESPN's injury report are removed. *Questionable* and *Day-To-Day* players are shown but assumed to play.
- Since 2026-12-18: a missing player's minutes go to his teammates in proportion to theirs, and the team's roster
  rating changes by the difference (× 0.427, the roster rating's weight). Losing a player better than his teammates
  costs points; sitting one who is worse can even help. Walk-forward with the players who actually took the floor:
  log loss 0.620 vs 0.632 for the old rule over the season, but the old rule did better in December so far
  (reports/team_strength.md).
- Before: his trade-machine value ([5.7](#57-trade-machine)) times the share of games he has played.
- Players who haven't appeared in 21 days cost nothing, since the roster rating never included them.

**Market line.** The sportsbook line ESPN publishes (currently DraftKings) is shown for comparison only, with no links.

**Freezing.** Model and market numbers are saved each morning before tip-off and never rewritten. From the next morning, the Track record scores them against final results, including whether the model or the market was closer.

### 5.6 Player props (Games page)

**Expected minutes.** A recency-weighted average of recent games (half-life 5 games).

**Production per minute.** The season rate, with no recency weighting and no pull toward league average: both of those tested worse.

**Projection** = minutes × per-minute rate × (game pace ÷ team pace). PRA = points + rebounds + assists.

**Range and over/under chance.** These come from a negative binomial distribution, which fits counts like points better than a bell curve. Its spread is measured from this season's games:

| Stat | Variance ÷ mean |
|---|---:|
| PTS | 3.56 |
| REB | 1.53 |
| AST | 1.42 |
| 3PM | 1.36 |
| PRA | 3.58 |

- The range shown is the 10th–90th percentile.
- Type any line to get P(over) and P(under). On a whole-number line, the chance of landing exactly on it (a push) is shown too.

**Cloud days.** On days without a local run, the cloud update computes props from season averages (no 3-pointers) and marks them ≈.

### 5.7 Trade machine

A team's minutes-weighted sum of player impact tracks its net rating closely (r = 0.93 across the 30 teams).

**Player value.**
- value = 1.36 × (impact ensemble − replacement level) × minutes per game ÷ 48
- Replacement level is −0.98, the minutes-weighted impact of players outside each team's top 9.
- 1.36 is net rating per point of summed impact, from that fit.

**A trade** moves those values. The minutes a player brings or frees come from, or go to, replacement-level players. The season is then re-simulated in your browser 5,000 times, before and after, using the same random draws, so the difference comes from the trade and not luck. The browser simulation matches the published one within 0.16 wins.

**Salaries.** A simplified matching check: incoming ≤ 125% of outgoing + $250k. It is shown as a warning only. Aprons, cap space and exceptions are not modeled.

### 5.8 Lineups

From the same stints as RAPM:
- **Net rating per 100** for every 2-, 3- and 5-man unit.
- **Expected net** = the sum of the five players' RAPM. It predicts a unit's future better than its own short history.
  mRAPM (last season as prior) was tested in its place on 2026-12-18 and did no better (reports/lineups.md), so
  lineups keep pure RAPM.
- **Closing lineups** = the last 5 minutes of the 4th quarter and overtime, with the score within 5. Team pages show the closing five actually used vs the best five on paper.

### 5.9 Moneyball

The page has three tabs. **Player values** answers "what is he worth?" for any player. **Tools** replaces a star, shows who matters most to his own team, evaluates a team and shows cap sheets. **The story** walks through who is the most underpaid player.

**Worth: one number, the same on every page**

- **Wins (WAR)** = ensemble VORP × 2.7, Basketball-Reference's convention, at full-season pace.
- **Price of a win** = league pay above the minimum ÷ total WAR. It is about $6.0M per win this season.
- **Worth** = the minimum salary ($1.36M) + WAR × price. By construction, total worth equals total pay.
- **Why, stat by stat.** A box-score formula splits his wins into scoring, passing, turnovers and so on. It explains worth; it does not set it. The line "What the box score misses" is the rest of his impact rating, so the lines always add up.

**Contract value: the whole deal, not just this season**

- **Projection.** Wins for each season left, from up to three seasons of minutes and impact, and age. Players who leave the league count as zero, so injuries and decline are in the numbers.
- **Today's dollars.** Later salaries are divided by the salary cap's growth, so $50M in 2029-30 counts as less than $50M now.
- **Options.** In 4,000 simulated futures, a player leaves an option year that pays less than he is worth and a team drops one that pays more.
- **Likely range.** The middle 80% of those futures.
- **Who has none.** Players on pace for under 250 minutes this season.

**Market price: what teams would pay**

What a veteran with his box score and age is paid, held between the league minimum and his maximum. Worth above market price means the market undervalues what he does. It is an estimate: the typical miss is $6.5M.

**Value to his team**

The rest of the season is simulated with him and again with a bench player in his place, for the 150 players whose teams would miss them most. The same player moves a contender's title odds far more than a losing team's.

**Cap sheets**

Each team's committed salary by season against the cap, the luxury tax and both aprons. The 2026-27 lines are official and the 2027-28 cap and tax are the league's projections. Every other line is our estimate, grown with the cap. A player paid by two teams (waived by one, signed by another) counts on both teams' books at what each one pays.

**What it leaves out:** medicals, fit, character, draft picks and each team's actual tax bill. Salaries come from Basketball-Reference's contracts pages.

### 5.10 Role players

- **Who is included:** qualified players with usage ≤ 20%, outside the top 30 by Best Player.
- **Grouping:** players are clustered on shot diet, playmaking, rebounding, defense, hustle and size, using a Gaussian mixture. The number of groups is chosen by BIC, a standard fit-vs-complexity rule.
- **Naming:** each group is named after the archetype it most resembles.
- **Role score:**

| Ingredient | Weight |
|---|---:|
| Impact | 35% |
| Defense | 25% |
| True shooting vs league | 20% |
| Coach trust (minutes and starts) | 20% |

### 5.11 Shot quality

Shots are split into five zones. A player's expected eFG is what a league-average shooter would make from his zone mix.

Splitting the season in two shows the two halves of the stat behave very differently:
- **Selection** is very stable (half-to-half r = 0.85).
- **Making** barely carries over (r = 0.13), so making is shrunk heavily (k = 780 shot attempts).

Players need 100 zone attempts to be shown. Teams get the same numbers for their own shots and for the shots they allow.

The zones come from stats.nba.com shot locations on local runs. On cloud runs they come from the court position ESPN records for every shot, sorted into the same five zones (kept in `data/shots/`). Over the same 362 games the two agree closely: shot selection r = 0.997 for players and 0.99 for teams. Out of sample, the ESPN version predicts later shooting as well as the stats.nba.com one (reports/shot_quality_espn.md).

---

### 5.12 Game previews and the report card

**Previews.** Every game whose prediction was stored on its own morning gets a page, and so does today's slate. The
page is rebuilt from that morning's frozen files (`snapshots/<date>/games, injuries, props, teams`), so a past
game shows exactly what we said before tip-off. Form and season series come from the ESPN box store, counting only
games before this one; the game itself is added to the series once final.

**Model vs market.** When the sportsbook line is stored, the preview says how far apart the two are: "The model likes
BOS by 2.0 points more than the market". Within half a point they "agree".

**Report card (Games page).** Every stored pick and prop is graded against the box score.
- Picks: picks right, Brier, log loss, and margin and total error.
- Against the market: whose margin was closer, Brier on the moneyline, and "side vs the market line". That last one
  is whether our side covered the sportsbook spread, in games where the two lines differ by at least 0.5.
- Props: error against the stored season average, the share inside the 80% range, and Brier of P(over) at the
  page's default line, floor(season average) + 0.5.
- Players who did not take the floor are counted, not graded. Props are listed for everyone with enough games who
  is not ruled out, so many of them are deep bench players.
- `nba games card` writes the same numbers to `reports/report_card.md`.
- It is a live sample of a few weeks. The walk-forward backtests cover far more games, and settings are chosen on
  those, never on this card.

**RSS.** `feed.xml` lists the Monday posts and the last 3 days of previews and finals (season.yaml `feed`). Every
page links it in its footer.

## 6. Awards

| Award | Score | Eligibility |
|---|---|---|
| **MVP: "who deserves it"** | 70% Best Player + 30% Most Valuable | Played ≥ 75% of team games and on pace for ≥ 65 (the league's 65-game rule) |
| **MVP: voter model** | Predicts the real vote. Fit on real ballots since 2017-18. Voters reward scoring volume, team seed and record on top of impact. In season it uses the simulation's projected seed and record. | Same |
| **DPOY** | Position-adjusted defense 30%, raw DBPM 20%, Defensive Win Shares 17%, RAPM defense 15%, block % 9%, minutes 9%. Ranked league-wide, not by position, because voters favor rim-protecting bigs. | ≥ 400 minutes |
| **Rookie of the Year** | Production (PTS/REB/AST) 50%, Best Player 30%, Impact 10%, availability 10% | Rookies |
| **Sixth Man** | Best Player among bench players | Started fewer than half his games; played ≥ half of team games |
| **Most Improved** | Change vs last season: Best Player 60%, BPM 25%, minutes 15% | Qualified now; ≥ 50 games last season |
| **Clutch** | Clutch plus-minus per 36 40%, clutch points 30%, clutch TS% 30% (clutch = last 5 minutes, score within 5) | ≥ 40 clutch minutes |

**Why MVP odds can swing.** The voter model turns scores into win chances. Early in the season small score changes can move those chances a lot. Calibrating them better is on the backlog.

---

## 7. Data sources and the daily update

| Source | What we take | Notes |
|---|---|---|
| **stats.nba.com** | Box scores, advanced and tracking stats, hustle, clutch, shot locations, player game logs | Blocks cloud servers, so it is only called from the owner's PC |
| **cdn.nba.com** | Schedule and final scores; player headshots and team logos (linked, never stored) | Works from the cloud |
| **Basketball-Reference** | BPM, VORP, Win Shares, PER; contracts | Rate-limited to 17 requests/minute, cached 24 h |
| **pbpstats** | On/off ratings | |
| **DARKO** (darko.app) | Daily player impact projections | Credited on the site |
| **ESPN public API** | Injury statuses (status only, never the news text) and today's sportsbook line | Two requests a day |
| **LEBRON / EPM** | Optional subscription impact metrics | Never published; used inside the ensemble only if the owner supplies a file. Not currently supplied. |

**Daily cycle (runs on GitHub, no PC needed).**
1. Between 5 AM and noon New York time GitHub Actions runs "Daily cloud refresh" (an outside daily trigger, with 15-minute backup slots because GitHub's own schedule fires late): `nba update --cloud-safe-only` pulls Basketball-Reference, pbpstats, DARKO and ESPN, runs every model and the simulation, freezes today's game slate, and saves a *snapshot*.
2. The Model Check runs ([8](#8-quality-assurance)); a failure stops the run and opens a GitHub Issue.
3. The site is rebuilt and checked (every page present, 30 team pages, a page for each player). A broken build stops here: nothing is committed, and the next slot tries again.
4. The snapshot is committed to GitHub and the site is published to GitHub Pages.
5. At 12:34 and 3:34 PM New York time a separate "Stale-site alarm" checks that a game day got its snapshot and a fresh site, and opens an Issue if not.

**What the cloud run cannot do.** stats.nba.com blocks cloud servers, so a cloud day is labelled *partial*. RAPM and lineups *are* refitted every day from ESPN play-by-play, shot quality is recomputed from ESPN's shot locations, and This Week's game lines and the player props come from the stored box scores. Clutch and positions are not recomputed (they carry forward from the newest full snapshot). The banner at the top of the site names exactly what was carried.

**Optional local run.** The owner's PC can also run `nba update` (Task Scheduler, 7:00 AM, or at logon). It uses stats.nba.com too and upgrades the day to *full*. It is optional: the site updates every day without it.

**Manual run.** In GitHub, Actions → "Daily cloud refresh" → Run workflow. Tick *force* to rebuild today's cloud (partial) snapshot even if one exists (do it before tip-off, so tonight's frozen game predictions stay pre-game). A full snapshot from the PC is never replaced, even with *force*.

**Snapshots.** Every day's scored tables are kept (150–300 KB a day). That history powers This Week, the Best-Player-by-day charts and the track records.

**Coverage labels.**
- *full:* every source.
- *partial:* a source was unreachable.
- *backfill:* October to early December 2026, rebuilt from date-filtered stats.nba.com only. For these days stand-ins are used where data is missing, such as PIE for BPM, and composites re-weight over what exists.

---

## 8. Quality assurance

### Automated checks

- **104 automated tests** (`uv run pytest`).
  - Every model function has a test whose expected answer was worked out by hand.
  - The three in-browser calculators (Weights Studio, trade simulation, game odds and props) are tested against the Python versions: the browser must reproduce the published numbers.
- **Model Check** (`uv run nba check`, every morning, and again in the cloud on every snapshot).
  - **Must pass:** weights sum to 1; no qualified player is missing a score; every qualified player has a tier; all scores are within 0–100; league wins = league losses; no duplicate player IDs; one name per player ID.
  - **Warnings:** defense coverage; RAPM coverage; team RAPM agrees with net rating (r ≥ 0.7); DARKO present and fresh; at least 400 players; under 1% of Basketball-Reference names unmatched; full source coverage. It also lists the players the impact models disagree on most.
- **Lint** (`uv run ruff check`) on every change.
- **GitHub CI** runs lint, tests and the Model Check on every push. A failure automatically opens a GitHub Issue.
- **Repository security.**
  - The main branch can't be force-pushed or deleted.
  - Dependabot alerts and updates and CodeQL code scanning are on.
  - The GitHub Actions used are pinned to exact commits.

### Out-of-sample results

Every predictive model is tested on data it did not see. Full tables are in `reports/`.

| What | Test | Result | Reading |
|---|---|---|---|
| **Best Player** | Roster's minutes-weighted Best Player in season s vs team net rating in season s+1, 2017-18 to 2025-26 | r = **0.78** on average | Strong. An optimized blend gains nothing out of sample (0.782 vs 0.781), so the hand-set weights stay. |
| **Front Office preset** | Weights fit to winning, tested on unseen seasons | r 0.782 vs default 0.781 | A tie |
| **MVP voter model** | Leave-one-season-out on 9 seasons | **7/9 winners**, top-5 overlap 0.78 | "Who deserves it" picks 2/9 winners: voters weigh record and scoring, not just quality |
| **DPOY** | Same seasons vs actual voting | Top-5 overlap **0.60** (was 0.29 before the DPOY block) | Good at the shortlist, weak at the exact winner |
| **Game win probability** | 154 games (Nov 15 – Dec 8), each predicted from that morning's data | Brier **0.228** vs 0.233 ("better record wins") and 0.251 ("home team always") | Beats simple baselines. Calibration bins line up within noise. Margin error 12.7 points vs 13.4 for "pick'em". |
| **Game totals** | Same games | Average miss 15.2 vs 15.4 for the league-average total | Close to no skill: totals are hard |
| **Player props** | 2,495 player-games, walk-forward | PTS miss 4.50 vs 4.51 for the season average; similar for REB/AST/3PM/PRA | About level with the season average. The 80% ranges cover 81–93%. |
| **Live report card** | Stored picks and props, graded the morning after (from 2026-12-10) | 72 games: picks right 62.5%, Brier 0.234 vs the market's 0.239; 1,507 props: PTS miss 4.44 vs 4.47 for the season average, 83% inside the 80% range | Behaves like the backtests. Too few games to judge against the market. |
| **Season sim** | 2025-26 re-simulated from every 7th day vs the final standings; 2026-27 from every game day vs the games played since (reports/sim.md) | 2025-26 final wins CRPS **2.80** vs 2.86 without drift, 80% ranges cover 79.5% vs 70.9%; 2026-27 per-game log loss 0.6669 vs 0.6687; return dates (12 days) 0.6641 vs 0.6647 | The old sim was overconfident about final records. Drift fixes the ranges; the preseason roster prior helped October but lost after it, so it stays off. |
| **Trade value** | Impacts frozen at mid-season; did changes in who played predict changes in margin? | r = **0.49**; error 5.65 vs 6.20 for "no change" | Captures direction and rough size |
| **RAPM from ESPN (cloud)** | Same 339 games from both sources; fit on games before Nov 14, scored on the rest | RAPM r **0.996** with the stats.nba.com version; out-of-sample error 4955.8 (ESPN) vs 4956.4 (stats.nba.com) vs 4963.9 (league average) | ESPN stints are a faithful stand-in, so cloud days keep RAPM fresh |
| **Lineups** | First half → second half | 5-man: r 0.35 (RAPM-based) vs 0.29 (raw net) | That is why team pages rank units by expected net |
| **Shot quality** | First half → second half | First-half expected eFG predicts second-half eFG better than eFG itself (r 0.32 vs 0.20) | Selection is a skill; hot shooting mostly isn't |
| **This Week** | Does a big week predict the next? | r = **−0.17** (players), −0.07 (teams) | No: risers are news, not a forecast. The page says so. |
| **Projected wins (contract value)** | Every season from 2015 projected by a model that saw only earlier ones: 4,576 player seasons | Typical miss 2.08 wins one year out and 2.26 five years out, vs 2.40 and 3.34 for "he repeats this season"; the 80% range of a 3-season total held 81% | Clearly better than assuming a repeat. Tested on BPM, because the impact blend has no history. Superstars run about 1.2 wins high. |
| **Market price** | 279 veterans, each priced by a model that had not seen him | R² **0.70** vs 0.66 for points and age alone; typical miss $6.5M | An estimate, slightly better than going by points |
| **Worth this season** | None possible | It splits what teams really pay | Descriptive only |

### How a number gets onto the site

1. It comes from a configured source through one rate-limited, cached fetch layer.
2. Players are matched to NBA IDs, with a name crosswalk for sources that lack them.
3. The model computes it from the config weights.
4. The Model Check passes.
5. The snapshot is committed.
6. The site is built from the committed snapshot.

Nothing on the site is typed in by hand.

---

## 9. Known limits

- **Early season = small samples.** Shrinkage helps, but December scores move more than March scores.
- **Scores can move without a game.** Percentiles shift when other players play, and RAPM is refit daily.
- **Missing subscription metrics.** LEBRON and EPM are not in the impact ensemble unless the owner supplies them.
- **Injuries are only as good as the morning report.** Late scratches after 7 AM are not reflected, and Questionable players are assumed to play.
- **Props can't see minutes news.** A starter resting or a role change is invisible to box-score history. This is why the props only match a season average.
- **Totals carry little signal** beyond the league average.
- **Home court is set at 2.0 points.** Home teams have done about 1.2 points worse than that so far this season; it is left unchanged because half a season is noisy.
- **The trade machine ignores fit.** Two ball-dominant guards add up as if they fit together. Salaries use a simplified rule.
- **Moneyball is a valuation** resting on two conventions (WAR = VORP × 2.7; replacement level costs the minimum). Contract values are projections with wide ranges, and they know nothing about medicals, fit or new roles.
- **The site is analysis for fun, not betting advice.** It shows sportsbook lines only for comparison and never links to a sportsbook.

---

## 10. Questions people ask

**"Why did a player's score drop when he didn't play?"**
Scores are percentiles, so they move when other players' numbers change. RAPM is also refit every day as new games arrive.

**"Why is Player X ranked above Player Y when Y scores more?"**
Points are 20% of Offense, and Offense is 35% of Best Player. Efficiency, playmaking, defense and impact count too. Open both player pages or use Compare to see category by category.

**"Why doesn't Best Player punish injured stars?"**
It measures how good a player is. Missed games count in Most Valuable and in award eligibility instead (owner decision).

**"Can I change the weights?"**
Yes, for yourself: the Weights Studio rebuilds the rankings in your browser. The published weights change only with owner approval.

**"Is the Games page a betting tool?"**
No. It is a model with published accuracy, shown next to the market for comparison. Its props are about as accurate as a season average.

**"How do I know the numbers are right?"**
Every model has hand-checked tests. A daily Model Check blocks bad data. The browser calculators are tested against the Python model. Every predictive claim has an out-of-sample test in `reports/` ([section 8](#8-quality-assurance)).

**"Where do the pictures come from?"**
Headshots and logos load straight from cdn.nba.com, are credited in the footer, and are never stored. This is an unofficial fan project.

---

## 11. Where things live (for maintainers)

| Need | Where |
|---|---|
| Weights (owner-approved) | `config/weights.yaml` |
| Thresholds and model settings (shrinkage, RAPM, games, trade, money...) | `config/season.yaml`, `config/shrinkage.yaml`, `config/rapm.yaml` |
| Out-of-sample reports | `reports/*.md` |
| Daily snapshots | `data/snapshots/<date>/` |
| Work queue | `BACKLOG.md` (`/next` builds the top item) |
| Site code | `src/nba/site/build.py` (build), `components.py` (HTML helpers), `data.py`, `payloads.py` (JS data), `pages.py`, `static/site.js` (shared JS) + `static/page_*.js` |
| End-to-end test | `tests/test_e2e.py` (offline update + site build; fixture from `scripts/make_e2e_fixture.py`) |
| Run everything | `uv run nba update`, `uv run nba check`, `uv run nba site` |
| Re-test a model | `uv run nba backtest`, `nba games fit`, `nba games ratings`, `nba games strength`, `nba games card`, `nba trade fit`, `nba shots`, `nba lineups`, `nba weekly` |
