# Market price (2026-12-29)

What teams pay a veteran with these numbers at this age: 2026-27 salaries of 279 players not on rookie-scale deals, from their last season's box score (contracts are signed on past production). model/market.py.

## On players left out of the fit

20 rounds of 10-fold cross-validation:

| Model | Pay explained (R2) | Typical miss |
|---|---:|---:|
| Box score and age | **0.70** | $6.5M |
| Points and age only | 0.66 | $6.9M |

The full model had the smaller error in 20 of 20 rounds.

## What moves pay

One standard deviation more of each stat, others held equal:

| Stat | Salary |
|---|---:|
| Points | +$10.8M |
| Blocks | +$1.9M |
| Rebounds | +$1.7M |
| Assists | +$1.4M |
| Steals | +$0.7M |
| Minutes a game | -$0.1M |
| Games played | -$2.3M |

## Honest limits

- It learns from deals already signed, some of them years ago under a lower cap, so it runs behind today's open market.
- One salary year; no signing dates, so a new deal and an old one count the same.
- Capped at the player's maximum (25, 30 or 35% of the cap by years in the league). Award-based exceptions are not modelled.
