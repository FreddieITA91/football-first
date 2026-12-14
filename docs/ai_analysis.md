# Scheduled AI analysis session

Once a week (Tuesday) a Claude session studies the engine's settled forecasts and proposes how to
improve strategy, parameters, dashboard and engine. It **proposes**; it never applies a
change to the engine, its parameters or `main` on its own. The owner picks proposals; an
interactive session implements them.

## Inputs
- Build the page data yourself (the public site is not reachable from the cloud sandbox):
  `cd football-first && python ff_dashboard.py ../football-first-state /tmp/site`, then read
  `/tmp/site/data.json`. Each row is one forecast: `pick` (the chosen selection), `pick_family`,
  `pick_p` (stated probability), `pick_base`, `strong`, `hit` (1/0, null = not settled yet),
  `origin` (`replay` = season reconstruction, `live` = issued before kickoff), expected
  `exp_*` and actual `corners/cards/shots/sot`, `odds` (price at issue, from 2026-12-13),
  `pick_return` (units won per pick at that price) and `play_return` (only "play" verdicts).
  The forecast body's own `pick` field is only the 1X2 lean, NOT the chosen selection: never
  score that.
- Private state repo `football-first-state`: `checkpoint/shadow.sqlite3` (evidence and forecasts),
  `dashboard/ai-review.json` (the previous review), `checkpoint/autonomous-health.json`,
  `checkpoint/bsd-state.json` (Bzzoiro budget), `analysis/` (previous reports).
- This repo: engine code (`ff_daily_*.py`), frozen parameters, method notes (`docs/daily_shadow.md`).
- League match stats come from the football-data.co.uk CSV, published with a 2-5 day delay;
  count picks of the last days may still be unsettled for that reason (not a loss).

## Checks (each with numbers; settled live rows first, season replay as context)
1. Hit rate vs stated probability: overall, by family, competition, probability band,
   edge over base, strong vs not; Brier vs base rates. Live and replay kept apart.
2. Errors of the period: misses grouped by cause (market error shared by bookmakers,
   model bias, rule effect, data gap), with the matches named.
3. Count models: expected vs actual corners, cards, shots, shots on target, by league
   (known: shots about 2 low this season).
4. Goals: predicted vs actual 0-1 / 2-4 / 5+ ranges and mean goals by expected-goals band.
5. Price: verdicts, CLV, ROI of priced picks; value of the pre-match revision (first vs
   final pick).
6. Data health: coverage, failed feeds, Bzzoiro budget use, cups vs leagues.
7. Dashboard and engine: anything wrong, unclear or missing on the page.
8. New ideas: markets, signals, rules or parameters worth testing, with the test to run.

Small samples (fewer than ~100 settled picks in a cell) are reported as such, never acted on.

## Outputs (state repo only)
- `analysis/YYYY-MM-DD.md`: the report in Italian, short. For each finding: **problema**,
  **dati**, **soluzioni proposte** (with expected effect and risk), **test di verifica**.
- `dashboard/ai-review.json`: same fields as now (`written_at`, `author`, `based_on`,
  `summary`, `findings`, `proposals`, `caveats`, `map`), rewritten from this report; the
  page shows it under "Ricalibrazione".
- Commit to the state repo's main as FreddieITA91 <36641810+FreddieITA91@users.noreply.github.com>.
  No commit to this repo.

## Token discipline
Read only what a check needs (SQL and short scripts, not whole files); one script per
check group; no re-reading; no polling; report short. Skip a check whose data did not
change since the last report and say so.

## Extra checks (from 2026-12-15, until the owner says otherwise)

Report these in the analysis, with numbers:

1. **League stats from Bzzoiro** (since 2026-12-13): rows in `evidence` with kind `tactical`,
   provider `bzzoiro-sports-data` and an `fd-` match id, per competition, how many carry `xg`;
   `checkpoint/bsd-state.json`: `league_stats` reads of the day, length of `stats_queue` by
   competition. Expected about 80 league reads a day, backlog cleared around 2026-12-28.
2. **No bet** (picks under 68%, since 2026-12-14): share of live picks marked `no_bet` (expected
   about 30%; above 40% for a week, propose 65%), hit of bet and no-bet picks separately.
3. **Serie B** (since 2026-12-14): SB fixtures, forecasts, results confirmed by both providers,
   football-data.co.uk odds matched to SB matches, hit of SB picks.
4. **xG phase 2**: once about 1,000 league matches have BSD xG, propose the xG team-strength test
   (walk-forward against the price on this season) to the owner; do not change the engine.
5. **Watch: shots-on-target picks when the home side won its last 3 league games** (owner
   2026-12-14). Ten seasons, picks at 68%+: hit 5.6 / 8.4 points under the shots-on-target average
   (2017-22 / 2022-27), only about 150 cases. Count the live cases and their hit against stated;
   with 30+ live cases still below by 5+ points, propose making them no bet. Also report the
   1X2 (+0.6 / +2.5 over stated) and team-goals (-1.5 / -0.8) gaps on live picks.
