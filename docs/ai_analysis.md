# Scheduled AI analysis session

Twice a week a Claude session studies the engine's settled forecasts and proposes how to
improve strategy, parameters, dashboard and engine. It **proposes**; it never applies a
change to the engine, its parameters or `main` on its own. The owner picks proposals; an
interactive session implements them.

## Inputs
- Public site data: `https://freddieita91.github.io/football-first/data.json` (rows with
  pick, probabilities, base rate, family, expected counts, actual counts, outcome, origin)
  and `live.json` (live scores, Bzzoiro budget use).
- Private state repo `FreddieITA91/football-first-state`: `checkpoint/shadow.sqlite3`
  (evidence and forecasts), `dashboard/ai-review.json` (the previous review),
  `checkpoint/autonomous-health.json`, `analysis/` (previous reports).
- This repo: engine code (`ff_daily_*.py`), frozen parameters (`ff_daily_selection.json`,
  `ff_daily_recalibration.json`), method notes (`docs/daily_shadow.md`).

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
