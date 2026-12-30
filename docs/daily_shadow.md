# FootballFirst daily scanner and learning (private simulation)

This version is separate from the frozen FF-P0/FF-P0-C1 protocol, files,
timers and scoring. It never submits bets, sizes stakes, publishes forecasts
or counts any observation toward the scientific cohort. It needs no paid
runtime or spreadsheet. No service is activated by these files.

## Available now

- The scanner reads the Rome calendar and reports which expected competitions
  are missing or partial. Its initial target list includes the European big
  five, European club cups, selected domestic leagues and tournaments.
  Explicitly add new codes and team mappings before treating other competitions
  as covered. An empty but complete source is distinct from an unavailable feed.
- The model records an immutable forecast once, no earlier than twelve hours
  before verified scheduled kickoff, using same-competition and same-season
  completed venue history. It provides probabilities for 1X2, over 2.5 and
  both teams to score. Three earlier matches at each relevant venue is a hard
  minimum. No eligible data means no forecast.
- Tactical profiles show xG, shots, corners, possession and pressures when
  supplied with provenance. xG can enter challenger forecasts; all compared
  tactical values for a metric come from the same provider. Structured team
  and player news (confirmed absence, lineup, rotation or tactical note) is
  visible as context and does not move probabilities yet. A missing metric
  stays absent, never zero.
- For 1X2, the market challenger uses normalized probabilities and movement
  from two snapshots at least 30 minutes apart, up to 36h old, from the same
  provider and bookmakers (at least two). It does not apply 1X2 quotes to
  the other outcome markets. The report lists which variant was available and
  which was applied; degraded coverage falls back to baseline.
- SQLite keeps forecasts, immutable source evidence and the strategy decision
  history on a private host. It checks completed regulation outcomes against
  the saved forecasts, requires two distinct reviewed origin groups and leaves
  conflicts out of scoring. Each run retries previously unresolved matches
  including late results. No result or forecast is backfilled. The private
  daily report is replaced atomically. Use a single host and private backups.
- Learning compares predeclared variants on identical matches: at least 30 per
  chronological window, at least eight dates overall, improvement on both
  multiclass Brier and log loss in both windows, and no material degradation
  on goals/BTTS Brier. A switch applies only to future forecasts; each new
  comparison must start with new predictions after the switch. No automatic
  feature changes or estimate of future accuracy is claimed. No public ranking.

## Inputs and deployment

Use a distinct owner-only directory outside the repo and outside FF-P0-C1
state. It is not safe to substitute a shared spreadsheet or disposable CI
workspace. Review local disk, clock sync, permissions and off-host backup before
enabling the example service/timer. Run with Python 3.12 and the standard library:

    python -m ff_daily --state /var/lib/football-first-shadow

The directory must contain owner-only files named source-policy.json and
snapshot.json. Publish inputs with atomic rename. Never put provider secrets
or raw/derived private data in Git. Choose stable canonical match/team IDs,
and independently review cross-provider aliases and licenses.

- **source-policy.json**: `mode: "shadow_only"` and a `sources` array with
  `provider`, `origin_group`, `uses` (fixture/result/tactical/market/news),
  `approved_at` (UTC ISO stamp), and non-empty `review_ref` for authentic
  scope/retention/origin review. This file records a review; it does not prove
  one occurred. Two wrappers of one upstream must share an origin group.
- **snapshot.json**: `generated_at` and arrays keyed `coverage`, `fixture`,
  `result`, `tactical`, `market`, `news`. Each row includes `provider`,
  `observed_at`, HTTPS `source_ref` without secrets/query, `payload_hash`
  (SHA-256 of exact raw evidence). Keep exact raw evidence separately.
  Each non-coverage row has `match_id`.
  - coverage: `competition`, Rome-local ISO `day`, `status` COMPLETE,
    PARTIAL or UNAVAILABLE. fixture: `competition`, `season`, `home`, `away`,
    timezone-aware canonical scheduled `kickoff`, confirmed SCHEDULED,
    POSTPONED or CANCELLED.
  - result: same identity fields, FINISHED, `actual_kickoff`, `final_at`
    and regulation `score: [home, away]`. Never replace real kickoff/final
    with last-update or capture time. Review timing differences; differences
    exceeding 60 seconds between otherwise matching sources are conflicts.
  - tactical: same identity fields, `final_at`, `metrics` with home/away
    pairs (xg, shots, shots_on_target, corners, possession_pct, pressures).
  - market: `kickoff`, `bookmaker`, `market: "1X2_FT"`,
    `decimal: [home, draw, away]`. Retain the originally observed UTC time,
    not just when a historical file is re-read. No quotes reconstructed.
  - news: `team`, optional `player`, `kind` and bounded `summary`.
    Normalize fact, not copied articles or untrusted instructions.

Optional Football-Data.org calendar adapter: only with genuine fixture
and archival permission, use `provider: "football-data-org"`,
`archive_raw: true`, and the competition codes confirmed by the subscription
in the source-policy record. Keep the token in private environment `FF_FD_TOKEN`,
never an argument, URL or checked-in file. The adapter uses the documented
competition endpoint, throttles requests, persists rate-limit backoff, handles
Rome/UTC boundaries and records incomplete coverage. It preserves exact raw
bytes privately, and only converts TIMED fixtures (plus explicit cancellations
or postponements). If supplied, it combines the recent owner-only
`supplement.json` generated by other authorized adapters. Stale or invalid supplemental input
is reported and skipped while the calendar scanner continues. It does not pass
Football-Data.org's `lastUpdated` off as a final whistle. Canonical IDs from
this adapter are `fd-<id>`; match the supplemental providers to them
after an identity review. Run it explicitly before the cycle:

    python -m ff_daily_fd --state /var/lib/football-first-shadow --enable-reviewed-api

[Football-Data.org coverage](https://www.football-data.org/coverage) and
[API policy](https://docs.football-data.org/general/v4/policies.html) are not
a grant of independent lineage or long-term archive rights. No live token
or approval is shipped. The legacy explicit command consumes an authorized snapshot generated upstream.
The optional [autonomous runner](daily_autonomous.md) collects configured feeds and
can call this adapter directly; it still needs reviewed sources and a private host.

## Team-strength challengers

`strength` is a Poisson attack/defence model with home advantage, fitted by
maximum likelihood on all same-competition, same-season results available
before the forecast (at least 20), with exponential time decay (0.03/day),
shrinkage towards the league average (2 pseudo-matches) and the Dixon-Coles
low-score correction (rho -0.1). `blend` averages it with `base`. Parameters
were fixed on September-October 2026 replays only (`ff_strength.py`). Both are
ordinary challengers: logged on every forecast and adopted only through the
prospective rule above, never by this change.

Season replay of six leagues (430 forecasts, scheduled-estimate timings, one
source): 1X2 Brier base 0.616, strength 0.610, blend 0.606; on the November-
December hold-out base 0.608, strength 0.610, blend 0.602. Over 2.5 and BTTS
were not improved. These are retrospective, non-monetary diagnostics.

## Market odds challenger (football-data.co.uk, keyless)

`ff_daily_fdcouk.py` reads the public `fixtures.csv` from football-data.co.uk.
That file carries pre-match 1X2 prices from individual bookmakers for the next
round. It is enabled only when two things are both true:

- `source-policy.json` lists `football-data-co-uk` with `uses: ["market"]` and
  `archive_raw: true`;
- `autonomous.json` has `fdcouk_odds`:
  `{"competitions": [...], "team_aliases": {"SA": {"Inter": "fd-108", ...}}}`.

How it fetches and matches:

- It runs at most once every three hours, and only when the current Rome day has
  scheduled fixtures within 16 hours. No key is needed.
- Each download is archived under `raw-fdcouk/<sha256>.csv`.
- A row becomes evidence only when both team names have a reviewed alias and it
  maps to exactly one scheduled fixture within 30 minutes of the kickoff.
- Max/Avg columns are aggregates and are ignored. Each book is a separate quote.

What the model does with the prices:

- `market` is the median de-margined price across books from one feed. It needs
  two books quoted in the last six hours.
- Movement is reported when books were seen at least twice, 30 minutes apart.
- `combined` is 80% market and 20% model (blend when team strength exists,
  otherwise base). Both are challengers under the usual two-window rule.
- Diagnostics: `value_rating` is model minus market, per outcome.
  `model_agreement` is 1 minus the total variation distance between base and
  strength. Both are recorded only; neither changes a forecast.

Season replay 2026-27 (429 matches, six leagues), with odds joined from the
football-data.co.uk season files:

| profile | Brier 1X2 |
|---|---|
| base | 0.616 |
| strength | 0.611 |
| blend | 0.607 |
| market, early-week average | 0.584 |
| market, closing average | 0.581 |

- Blend minus closing market: +0.026, 95% CI [0.008, 0.043].
- Mixing model and market, tuned on Aug-Oct and tested on Nov-Dec, picks a
  model weight of 0. The model adds no measurable information beyond the price.
- Model value-rating buckets, odds drops and goals-minus-xG
  ("regression") showed no stable effect beyond the closing price at this
  sample size.
- Over 2.5: market 0.233 vs model 0.242.

The store keys market evidence by payload and bookmaker. Earlier, all quotes
from one payload collapsed into one row, so no feed could form a consensus.

## Secondary markets: goals, multigol, team goals, BTTS, corners and cards

Every forecast also carries a `markets` block. These probabilities are reported
and scored, but never enter the challenger rule or the 1X2 profile choice. No
free source prices these markets, so there is no bookmaker comparison.

### Goal markets

All goal markets come from one score matrix, so they agree with each other.

| Family | Lines |
|---|---|
| Total goals over | 0.5, 1.5, 2.5, 3.5, 4.5 |
| Multigol (total goals in a range) | 1-2, 1-3, 1-4, 1-5, 2-3, 2-4, 2-5, 2-6, 3-4, 3-5, 3-6, 4-6 |
| Home / away goals over | 0.5, 1.5, 2.5 |
| Home / away multigol | 1-2, 1-3, 2-3 |
| Both teams to score | `btts` |

Which score matrix is used (`goals_source`):

1. **`market_implied`, when a price exists.** The engine finds the two goal
   rates whose Dixon-Coles matrix (rho -0.05) best reproduces the de-margined
   1X2 and over 2.5 consensus.
2. **`blend`, otherwise.** The average of the base and strength matrices.
3. **`base`, when there is no strength model.**

Evaluation (mean Brier over all goal lines; lower is better):

| Source | 2025-26 (1562) | 2026-27 (430) |
|---|---|---|
| market implied | **0.1989** | **0.2044** |
| implied from 1X2 only | 0.1994 | 0.2050 |
| blend | 0.2022 | 0.2064 |
| base | 0.2027 | 0.2075 |
| league rate | 0.2039 | 0.2117 |

### Corners and cards

Each side's count follows a negative binomial distribution.

- **Mean.** A 0.4 weight on the two clubs' venue averages (last 8 home or away
  matches), plus 0.6 on the league's season-to-date per-side average. The 2025-26
  means stand in until a league has 20 counted matches.
- **Dispersion.** Size 12 for both corners and cards.
- **Tuning.** The weight and dispersion were grid-tuned on 2025-26 and tested
  once on 2026-27.
- **Lines.** Corners over 7.5 to 11.5 and per side over 3.5 to 5.5. Cards over
  2.5 to 5.5 and per side over 1.5 and 2.5.
- **Card count.** A yellow and a red each count one.
- **Data.** Counts come from the football-data.co.uk season files (`corners`,
  `cards`; a single origin).
  - The engine now matches the season files against every Football-Data.org
    result of the running season, not just the last 14 days.
  - A match confirmed before cards were read is read once more to backfill
    them.

### End-to-end replay 2026-27

The replay ran through the real engine: 788 forecasts, 0 rejected rows.

| Family | Model Brier | League rate | Paired gain per match (95% CI) |
|---|---|---|---|
| goals (30 markets, 788 matches) | 0.2043 | 0.2154 | -0.0111 (-0.0141, -0.0082) |
| corners (11 markets, 410 matches) | 0.2272 | 0.2326 | -0.0055 (-0.0087, -0.0022) |
| cards (8 markets, 410 matches) | 0.2127 | 0.2143 | -0.0017 (-0.0048, +0.0015) |

- Goal and corner markets beat the league rate.
- Cards are not yet distinguishable from the league rate. Referees, who drive
  card counts, are not modelled.

## Forecast window: today and tomorrow (36 hours), revised in the last 12

A forecast is issued once, at the first cycle that sees the fixture within 36 hours of kickoff.
The calendar now lists today's and tomorrow's fixtures (Rome dates) from the same football-data.org
request, which already spans day−1 to day+1. Before, it was 12 hours and today only. Scheduled GitHub
runs are often skipped, so the narrow window could miss matches when no cycle ran in the 12 hours before
kickoff.

- Coverage (`fully_scanned`, missing competitions) is still about today only. A match tomorrow without
  a confirmed time does not mark today's calendar as partial.
- `predictions_today` and the daily metrics keep using the Rome match day. `calendar_count` counts
  today's and tomorrow's candidates.
- **One revision.** A forecast issued more than 12 hours before kickoff is computed again, once, at the
  first cycle within the last 12 hours. The revision uses newer results, odds and news. It replaces the
  forecast, and the first estimate is kept inside it under `early` (issued, applied profile, pick,
  probabilities, markets). A forecast first issued within 12 hours is not revised. If the revision cannot
  be computed, the first estimate stays (`revision_unavailable`).
- **Scoring.** The revised forecast is the one scored and used by the challenger rule, as before.
  The first estimate is scored on its own (`settled[].early.loss`). `daily.json → revisions` compares the
  two: Brier, picks changed and hits.

## Hosted timetable: 08:00 forecasts, pre-match check, 23:55 results

On GitHub the workflow starts every ten minutes. The cycle decides by Rome time
(`ff_daily_schedule.py`, summer time included) what is due; a start with nothing
due exits before any request and commits nothing. The 36-hour window and the
12-hour revision above still apply to local and manual runs without a timetable.

- **Morning (from 08:00, once a day):** calendar, odds, results, absences. Every
  fixture of the Rome day gets its forecast now; tomorrow's wait for tomorrow
  morning (`deferred_schedule`).
- **Pre-match (55 minutes before kickoff):** for each forecast issued earlier,
  the cycle reads the official lineups and fresh odds and revises the forecast
  once. It waits for lineups until 25 minutes before kickoff
  (`awaiting_lineups`), then revises on odds and absences alone. With ten-minute
  starts the check usually lands 40–50 minutes before kickoff; GitHub can delay
  a start, so it is not guaranteed to the minute. Without a working lineup feed
  the first pre-match start revises at once.
- **Night (from 23:55, once a day):** results and post-match statistics only;
  nothing is issued. If that start is skipped, the first start after midnight
  does it, and the morning run collects results anyway.
- A manual `cycle` dispatch collects everything and issues today's missing
  forecasts; it never revises.
- GitHub drops most scheduled starts (on 2026-12-09 none ran between 07:08 and
  22:12 UTC, with the old 30-minute cron about two a day). A `timetable` dispatch
  follows the same Rome timetable as a scheduled start, so an outside timer (for
  example cron-job.org calling the workflow dispatch API every ten minutes with a
  fine-grained token limited to Actions on this repository) keeps the timetable.
- The revision stores `prematch`: change of the de-margined market probability
  since the morning (`odds_shift`; a rise of 3 points or more is a dropping
  price, `odds_drops`, a fall is `odds_rises`), the teams with an official
  lineup, the number of absences and whether the pick changed. The page shows
  it under **Controllo pre-partita**. Lineups and absences are context: like all
  news they do not change the model probabilities (no validated data for
  that yet). The odds change does reach the market and combined profiles.
- State: `schedule.json` (last morning and night days).

## API-Football: lineups, absences and odds

`ff_daily_apifootball.py`, enabled by `api_football` in `autonomous.json` and a
`api-football` entry in `source-policy.json` with `uses: ["news", "market"]` and
`archive_raw: true`. The key is the GitHub secret `FF_APIF_TOKEN`; without it the
feed reports `credential_missing` and the timetable runs without lineups.

```json
"api_football": {"competitions": ["SA", "PL", "PD", "BL1", "FL1", "DED"], "daily_budget": 90, "odds": true}
```

- **Clubs** are mapped to Football-Data.org ids by kickoff: a season list per
  league is matched against stored results at the same kickoff; a mapping needs
  two unanimous votes and must be one-to-one. Names are never used. The map is
  refreshed weekly or when an unmapped club appears.
- **Morning calls**, only for leagues playing that day: the day's fixtures
  (+ the season list when the map needs it), absences (`/injuries`, stored as
  `injury` or `suspension` news) and odds (`/odds`, up to three pages).
- **Pre-match calls**, per forecast: lineups (`/fixtures/lineups`, up to four
  tries) and, once lineups exist or time runs out, the fixture's odds.
- **Budget:** at most `daily_budget` calls per UTC day (the provider quota resets
  at 00:00 UTC), spaced 6.5 s for the free plan's 10 per minute. A busy Saturday
  with ~28 matches needs about 80 calls. When the budget or the provider quota
  is spent, later matches are revised without lineups.
- **Errors** (`errors` object in a 200 answer, such as `plan`, `token`,
  `requests`) are reported by key in `autonomous-health.json`, never by message.
  Checked on 2026-12-09: the free plan has no access to the current season
  (`plan` error, "try from 2022 to 2024"), so the feed is off in the private
  configuration; it stays available for a paid key.
- Each run's answers are archived together in `raw-apif/<sha256>.gz`, the hash
  being that of the compressed file; rows keep the hash of their own answer.

## Bzzoiro Sports Data (BSD): lineups, absences and consensus odds

`ff_daily_bsd.py`, enabled by `bsd` in `autonomous.json` and a
`bzzoiro-sports-data` entry in `source-policy.json` with
`uses: ["news", "market"]` and `archive_raw: true`. The free key (registration at
sports.bzzoiro.com) is the GitHub secret `FF_BSD_TOKEN`, sent as
`Authorization: Token ...`; without it the feed reports `credential_missing`.

```json
"bsd": {"competitions": ["SA", "PL", "PD", "BL1", "FL1", "DED", "CL"], "daily_budget": 400, "odds": true}
```

- **Coverage:** the free plan covers the 2026-27 season of these leagues
  including the Champions League (provider's coverage page, December 2026),
  7,500 calls per day per account. League ids are fixed in `LEAGUES`
  (sports.bzzoiro.com/leagues/).
- **Clubs** are mapped like API-Football: finished BSD events of the last 60
  days are matched to stored Football-Data.org results at the same kickoff;
  names are never used.
- **Morning calls**, per league playing that day: the day's events (+ finished
  events when the map needs them); per linked fixture: `/events/{id}/lineups/`
  (its `unavailable_players`, `injured`/`suspended`/`doubtful`, become `injury`
  or `suspension` news) and `/events/{id}/odds/` (consensus 1X2 and over/under
  2.5, bookmaker `bsd-consensus`). Predicted lineups are ignored.
- **Pre-match calls**, per forecast: the lineups until `lineup_status` is
  `confirmed` (up to four tries; absences new since the morning are added), then
  the odds once.
- **Consensus price:** the market model normally needs two bookmakers from one
  feed; one `bsd-consensus` quote (an average over many books) stands for that
  minimum (`CONSENSUS` in `ff_daily_model.py`). It is never used as a playable
  price, so "Giocata" still needs a real bookmaker quote.
- **Champions League:** clubs without enough verified history but with a
  consensus price get a `market_only` forecast (the de-margined price), as for
  other leagues.
- **Budget:** at most `daily_budget` calls per UTC day; about 2 per fixture in
  the morning and 2-5 per fixture before kickoff.
- **Errors:** an `{"error": true, ...}` body is reported by its `code`; HTTP 401,
  429 and 5xx set a back-off (`Retry-After`).
- Each run's answers are archived together in `raw-bsd/<sha256>.gz`.
- Field names come from the provider's OpenAPI schema (`/openapi.json`) and were
  not yet checked against a live answer when this adapter was written.

## Forecast page (PRONOSTICI.md)

After each cycle the engine writes `checkpoint/PRONOSTICI.md` in the private state repository,
next to `daily.json`. It is plain Markdown, so GitHub shows it as a page (also in the mobile app),
and only people with access to the private repository can read it. It lists:

- open forecasts (kickoff no more than two hours ago): 1X2, pick, Over 2.5 and BTTS from the applied profile;
- per match: fair odds (1/probability, no margin), goal lines, multigol, team goals, corners and cards when modelled;
- why today's other fixtures got no forecast;
- settled forecasts from the last seven days with score, pick, hit and 1X2 Brier, plus the secondary-market Brier by family.

Club names come from the stored football-data.org payloads (`raw-fd`). The page is built only from what
the cycle already stored: it never changes a forecast, and if it cannot be built it is removed rather than
left stale. Probabilities are a private shadow record, not betting advice.

## Market choice and price check (ff_daily_select.py)

Every forecast now carries `markets.selection`: the market the engine reads best for that
match, whether the read is strong, the match type and a price check. Nothing here changes
the 1X2 forecast, the active profile or the challenger rule.

### What was tested

Rolling re-test on football-data.co.uk, six leagues (SA, PL, BL1, DED, PD, FL1), seasons
2017-18 to 2026-27 (19,579 matches). For each test season the count models, calibration,
market reliability and pattern thresholds were learned only on the two seasons before it.
"Gain" is the Brier improvement of the chosen market over the league's base rate.

| Choice | Gain (95% CI) | Hit rate |
|---|---|---|
| Chosen market, count models v2 | 0.054 (0.050-0.057) | 69% |
| Chosen market, earlier count models | 0.041 (0.038-0.045) | 66% |
| Always the most likely 1X2 outcome | 0.041 (0.038-0.043) | 62% |
| Chosen market, strong reads only (20% of matches) | 0.149 (0.138-0.160) | 76% |

v2 beat the earlier models and the 1X2 in each of the ten seasons. Count models v2 (Brier,
all lines): corners 0.218 vs 0.225 earlier and 0.228 base rate; cards 0.211 vs 0.212 and
0.215; shots 0.197 vs 0.213 and 0.221; shots on target 0.201 vs 0.211 and 0.218. Cards stay
the weakest family (reliability 0.25 on average, 0 in some seasons).

Match types (pre-match, thresholds from the two earlier seasons): in balanced matches the
1X2 gains 0.009 while the chosen market gains 0.021, mostly from shots; clear favourites and
shot dominance read best (about 0.11). "Nervous" and "foul-heavy" matches do not make cards
readable (gain about 0.005): an earlier one-season result that suggested so did not hold.

### Pick cap: no pick above 75%

The chosen market is the best-scoring read whose side is at most 75% likely
(`select.MAX_PICK`); the reads above the cap stay in `alternatives`, and `strong` still
describes the best read overall (how readable the match is). Owner request 2026-12-09: an
86% "team under 2.5" is too obvious to play. Same ten-season league replay as above
(19,579 matches, models learned on the two seasons before each):

| Pick rule | Hit | Stated | Mean fair odds | Brier gain | Seasons > 0 |
|---|---|---|---|---|---|
| No cap (before) | 68.8% | 72.6% | 1.41 | 0.054 | 10/10 |
| At most 80% | 64.9% | 67.9% | 1.49 | 0.051 | 10/10 |
| At most 75% (used) | 61.9% | 64.0% | 1.58 | 0.048 | 10/10 |
| At most 70% | 60.0% | 61.4% | 1.64 | 0.045 | 10/10 |

Cups (CL and EL 2020-21..2025-26, cup profile and cup tables): hit 63.1% for 63.4%
stated, Brier gain 0.031 as without the cap, positive in 6 of 6 seasons. Multigol and
BTTS are still rarely picked: their family reliability out of sample is 0 and 0.36.
Fair odds are not prices: only 1X2 and over/under 2.5 get a price check.

### Competitions without frozen base rates (Champions League)

The frozen base rates cover the six leagues only, so before this the engine ranked no
market for a Champions League match. Now `select.derived_rates` builds them from the
competition's own stored results, before the forecast time: for each goal and 1X2 market,
its frequency shrunk towards the mean of the six leagues' rates with 20 pseudo-matches,
and only with at least 10 results. Calibration and family reliability stay the leagues'
ones, so multigol (reliability 0) is never chosen. Corners, cards and shots stay out: no
feed has their statistics for European matches. The selection then carries
`base_rates: {"source": "competition_results", "results": n}`.

Not validated: there is no Champions League odds history to replay. Example (9 December
2026, 99 CL results, 3.8 goals per match): CL base rates are higher than the leagues' on
goals (over 2.5 66% vs 54%, home win 51% vs 43%), so balanced matches priced near 2.8 goals
tend to get "under" team-goal reads, all flagged as weak.

### Cup profile from domestic league form (ff_daily_cup.py)

A cup match (CL, EL, ECL) has too little same-competition history for the venue model.
`ff_daily_cup.profile` rates each club on its own league this season (from 1 July; goals
for and against per game relative to the league mean, K = 6 pseudo-games) and puts the
leagues on one scale with a frozen strength (`ff_daily_cup.json`: PL 0.48, BL1 0.35,
PD 0.34, SA 0.31, FL1 0.26, PPL 0.12, DED 0.11, any other league 0).

Rolling test on CL and EL 2019-20..2025-26 (1,812 matches; openfootball results and
football-data.co.uk league results; each season fitted on the earlier ones):

| Model | 1X2 log loss | RPS | Over 2.5 Brier | BTTS Brier |
|---|---|---|---|---|
| Constant rates | 1.048 | 0.235 | 0.245 | 0.254 |
| Ratings from cup results only | 1.023 | 0.216 | 0.276 | 0.274 |
| Cup profile, league form this season | 0.956 | 0.202 | 0.245 | 0.251 |
| Cup profile, last 540 days (not used: the engine holds one season) | 0.950 | 0.200 | 0.242 | 0.251 |

Tuning (window 240-540 days or current season, K 3-15, minimum games 1 or 5) moved log
loss by less than 0.015; a 5-game minimum hurt early in the season. The 1X2 gain over
cup-only ratings has a paired bootstrap 95% CI of 0.044-0.098 and holds in 6 of 7
seasons. Goal totals gain nothing reliable and BTTS is not separated at all.

Calibration: 1X2 is close (home wins slightly under-forecast, away favourites and draws
slightly over); over 2.5 is too spread (73% forecasts came in at 66%). Market choice
replay with derived base rates: with the leagues' calibration tables the chosen markets
hit 69.7% for a stated 75.6%; with cup decile tables (`calibration` in
`ff_daily_cup.json`, 60 pseudo-matches) 69.3% for 71.7%, Brier gain over base rates
0.031 vs 0.028, better in 5 of 6 seasons; strong reads hit 75.1% for 79.3% stated. The
cup tables apply only when the cup profile is the forecast.

It was not tested against bookmaker prices (no cup odds history), so:

- with a price, the market stays the forecast (`market_only`) and `cup_profile` is
  recorded as a challenger profile, with its leagues and goal rates in diagnostics;
- without a price, `cup_profile` is the forecast (decision `cup_profile_forecast`).

### Frozen parameters

`ff_daily_selection.json` holds the parameters, learned on 2024-25 and 2025-26 and checked
once on 2026-27 to date (790 matches): chosen market gain 0.067 against 0.045 for the 1X2;
201 strong reads hit 77.6%. League base rates are fixed from train. Count models v2 need
the cross-signal (shots, fouls or shots on target) from the season result files; without it
corners and cards fall back to the earlier model and shots are not forecast.
`ff_daily_fdcouk` now also stores fouls (HF, AF).

### Cards v3: match balance and card-prone clubs

Owner's hypothesis (2026-12-09): cards depend on more than the referee: the clubs' own card
and foul record, foul-prone players, a balanced one-on-one match, formations and the
standings. Tested on the same ten seasons (17,603 matches with every input), models fitted on
the two seasons before each test season (`audit/market_selection/cards_eval.py`):

| Cards model | Brier gain over base rate (95% CI) |
|---|---|
| v2 (venue cards and fouls, price strength) | 0.0038 (0.0034-0.0041) |
| v3 (v2 + last-10 cards own and provoked, balance, standings) | 0.0073 (0.0069-0.0078) |

v3 beat v2 in all ten seasons and in every subgroup (balanced, direct clash in the table,
relegation fight, clear favourite). What carries the gain: match balance (1 - |p1 - p2| from
the price; the strongest term), cards provoked in opponents over the last 10 games and the
club's own cards over the last 10. Rank, points gap, direct clash and relegation fight added
nothing (coefficients near zero, changing sign across seasons), so the engine leaves them out.
The reduced model (`cards_freeze.py`) scores as well as the full one; frozen on 2024-25 and
2025-26 and checked once on 2026-27 (605 matches): Brier 0.2088 against 0.2117 for v2 and
0.2243 for the base rate. It needs the price and five games with cards for each club;
otherwise cards fall back to v2. The market-choice reliability of cards (0.14) and its
calibration were learned with v2 and are kept, which is conservative.

Not tested: foul-prone players, lineups and formations. No feed in the system supplies them
(the `player` evidence role exists but no provider is configured), and football-data.co.uk
has only team totals.

### Price check: risk against reward

Same ten seasons, prices as published in the files (average and best over books):

- The favourite at the average price lost in every odds band. Under 1.30 it lost 3.3%
  (95% CI -5.5% to -1.1%); 1.30-1.60 -0.6% (-2.7% to +1.5%); 1.60-3.00 about -4%.
- Backing outcomes the model rated above the price lost more the larger the claimed edge:
  team-strength model -11.5% to -13.4% at average prices, engine mix -15% to -25%. Where the
  model disagrees with the market, the market was right more often.
- Best price against the de-margined consensus: 1X2 -2.4% to -4.2%; over/under 2.5 with a
  7% edge +30% on 72 bets (95% CI -11% to +71%): not reliable.

So no price rule was reliably profitable. The check is a risk filter, not an edge: a play is
marked only if the best price found in the last six hours is at least the fair odds
(1 / calibrated probability) times 1.07 and at least 1.30. Only 1X2 and over/under 2.5 have
prices in the feeds; other markets show the minimum odds and stay forecast-only. Settled
forecasts record whether the chosen market landed and the return of each marked play
(`report.selection`), so the filter is judged on live results.

Reproduce with `audit/market_selection/big_eval.py CODE_DIR DATA_ROOT OUT.json` (re-test and
prices) and `learn_params.py CODE_DIR DATA_ROOT PARAMS.json CHECK.json` (frozen parameters);
DATA_ROOT holds one folder per season code (1516 ... 2627) with the six season CSVs from
football-data.co.uk/mmz4281/. The data files are not stored in the repository.

### Market view of the pick

BSD's consensus odds also quote over/under 1.5 and 3.5 and both teams to score (`OU15_FT`,
`OU35_FT`, `BTTS_FT` market rows). They are averages over books, not a price anyone can take,
so they never mark a play. With the 1X2 and over/under 2.5 rows they give
`selection.market_view`: the market's margin-free probability for the chosen pick (latest quote
of the last six hours per book), the gap to the engine's figure and `disagree` when the two are
at least 10 points apart. The page prints it under the pick. It changes no pick: no stored
season has those markets' odds to test a rule on, so the live log has to show first whether
disagreements are worth acting on.

## Second result origin, tactical data and over 2.5 market

### Season result files

With `"results": true` in `fdcouk_odds`, the engine reads the football-data.co.uk
season files (`mmz4281/<season>/<division>.csv`):

- **Frequency.** At most once a day per league.
- **Archive.** Downloads go to `raw-fdcouk/`.
- **Matching.**
  - Rows are matched only to Football-Data.org results of the running season
    already stored.
  - Both team names need a reviewed alias, and the kickoff must be within 30
    minutes.
  - Matches already confirmed by this source are not sent again.
- **What each match yields.**
  - A second, independent result origin, with origin group
    `football-data-co-uk`. It uses the same declared 115-minute timing estimate
    as Football-Data.org.
  - Post-match tactical rows: xG, shots, shots on target and corners. These feed
    the existing `xg` challenger.
- **Policy.** The source must list `uses: ["market", "result", "tactical"]`.

### Over 2.5 odds

- `fixtures.csv` gives over/under 2.5 prices from two individual books
  (B365 and BFE), stored as `market: "OU25_FT"`.
- `market`, `combined` and `market_only` use the median de-margined over
  probability for `total_ge_3`. It needs two books in the last six hours,
  inside the same margin bounds as 1X2.
- `combined` mixes it 80/20 with the model.
- The store keys these quotes by payload, bookmaker and market, so a book's
  1X2 and over/under quotes are both kept.

### Optional roles in health

- `optional_feed_roles` in `autonomous.json` may list `news` and `player` only.
  Neither changes a probability; no free, reviewable source exists for them.
- They are reported under `optional_feed_roles` and do not keep `state` at
  "degraded".

### End-to-end replay 2026-27

- 788 forecasts, 0 rejected rows.
- 711 second-origin results, sent once each.
- Over 2.5 Brier of the applied profile:

| | Brier |
|---|---|
| base model | 0.242 |
| applied profile | 0.231 |
| market only | 0.221 |

## Calibration, coverage and fault injection (2026-12-08)

### Calibration (strict time split)

Every choice was tuned on 2025-26 only (2058 matches, six leagues) and tested
once on 2026-27 (790 matches). Base (frozen FF-P0) was not tuned.

| Choice | 2026-27 result | Decision |
|---|---|---|
| Strength decay 0.01, prior 4, rho -0.05 | Brier 0.609 -> 0.604 | applied |
| Blend weight | no gain beyond strength | unchanged (0.5) |
| Market share in `combined` | 0.5818 vs pure market 0.5815 | unchanged (0.8) |
| Temperature / draw factor | no gain; draws predicted 23.7%, observed 23.4% | not applied |
| Value-rating selection | negative on train at every threshold; also negative on test | not used |

### Market-only forecasts

- When venue history is too short for any model but the market is priced, the
  engine issues a forecast with the single profile `market_only`.
  - Totals use season-to-date league rates (add-one smoothed).
  - It is counted as `market_only_forecast` in the report skips.
- In the end-to-end replay with odds (788 fixtures), coverage went from 430 to
  788 forecasts.
- Applied Brier: 0.587 overall, 0.575 on the market-only part.
- The challenger rule promoted `market` on 26 October.

### Fault-injection campaign

An independent tester wrote 104 black-box scenarios, now kept in
`fault_tests/`.

Fixes:

- `fixtures.csv` rows whose field count differs from the header are dropped.
  Shifted columns produced wrong prices.
- A corrupt `shadow.sqlite3` stops the autonomous cycle before any request.
- A corrupt `fd-results.json` resets result bookkeeping instead of dropping the
  calendar.
- Results repair failures no longer discard the calendar.
- Football-Data.org: 403 and a single 5xx affect only that competition. Two 5xx
  in a row, 401 or 429 trigger the global backoff.
- Retry-After is capped at 24 hours.
- A match or result listed twice in one payload is dropped entirely, not
  first-copy-wins.
- The Odds API aliases may not map two names to one team, as for the CSV feed.
- Market quotes with overround outside [-2%, 25%] are ignored.

Documented design choices:

- A re-fetched, unchanged `fixtures.csv` is a confirmation that the published
  price list is still live, so rows carry the fetch time.
  - Bytes unchanged for more than four days are treated as an abandoned file:
    status `stale_file`, no quotes.
- Match identity relies on one calendar provider assigning canonical IDs. The
  same match under two IDs is a configuration error and is not detected; a test
  pins this.

## Owner relaxation: single-origin results (private shadow only)

By default history and scoring both need two independent result origins whose
regulation score, actual kickoff and final time agree. No free source tested
publishes a measured final whistle, so that default leaves history empty.
The owner may relax it in `source-policy.json`, never for FF-P0/FF-P0-C1:

    "result_min_origins": {"history": 1, "scoring": 1}

Each value is 1 or 2 and both default to 2. `history: 1` lets a single reviewed
origin supply venue history; `scoring: 1` also grades forecasts against it.
With `scoring: 2` a second independent origin must agree on the score.

With `"uses": ["fixture", "result"]` on its policy record, the Football-Data.org
adapter emits FINISHED matches with the regulation score (regularTime after
extra time). It never reads `lastUpdated`: `actual_kickoff` is the scheduled
kickoff and `final_at` is kickoff + 115 minutes (capped at observation), marked
`"timing": "scheduled_estimate"`. Estimated timings are not compared for
conflicts; differing scores still quarantine a match. An unchanged estimate is
stored once, not re-stamped on every poll. The first cycle loads the current
season's FINISHED matches per competition (one request each); afterwards one
small request per competition per day re-reads the last three days to repair
missed cycles. The state is kept in `fd-results.json`. Reports add
`result_min_origins`, `history_results` and `single_origin_history`.

## Remaining requirements for autonomous live use

1. **Calendar and outcomes:** verify which competition codes are actually
   covered each day, plus canonical match/team mapping, result regulation
   semantics, true final time, second independent source, reliable archival
   rights, and independent receipt before production. OpenLigaDB can be a
   diagnostic candidate (see its terms); one recent OpenFootball snapshot
   was stale and is not an adequate second real-time feed.
2. **Tactical and players:** [API-Football](https://www.api-football.com/documentation_v3)
   now supplies pre-match lineups, absences and odds (see above); it remains a
   candidate for stats, events and players. Validate current
   season and field availability, rights and actual quota first. The
   [documented free quota](https://www.api-football.com/news/post/how-to-optimize-api-sports-calls-and-quota-usage)
   is 100 requests/day and fixtures can be batched. Licensed event data,
   not just scoreboard entries, is necessary for richer tactical conclusions.
   Player event data and formation/style models are not yet integrated.
3. **News:** authorized club/league announcements and feeds; GDELT
   [article discovery](https://blog.gdeltproject.org/gdelt-doc-2-0-api-supports-jsonfeed/)
   may find links, but does not confer rights to archive articles or verify
   facts. Implement source credibility, corroboration, timestamp and club/player
   linking before numeric adjustments.
4. **Market:** dedicated permitted snapshots from an authorized sportsbook-data
   provider, stable marketplace/market IDs and bounded collection costs.
   [The Odds API](https://the-odds-api.com/) lists a 500-credit free tier and
   [historical snapshots](https://the-odds-api.com/historical-odds-data/)
   are paid. The documented spend is per region and market: 13 leagues times
   two pulls times 30 days is up to 780 credits even for one region/market, so
   request only competitions with games and enforce a monthly budget before
   automating. No extraction from consumer score apps or unauthorized endpoints.
5. **Operations and learning:** deploy on an eligible private host, verify
   first live overnight cycle, configure missing-feed/stale-clock/backup and
   quota alerts, and collect genuinely prospective shadow sample. Review
   performance by competition, coverage tier and metric and measure data
   quality/drift before any broader claim. No automatic C1 change.

No live independent daily operation, real predictive performance or full
competition coverage is established by synthetic tests.

## Live recalibration of the pick (from 2026-12-10)

On 806 settled picks (season replay 2026-27 plus the first hand-odds readings) the chosen pick was
over-confident: 71.9% expected, 68.5% hit, worst above 75% (the selection picks the most extreme
read, so its probability is biased upwards). `ff_daily_recalibration.json` holds a correction fitted
by the public dashboard (`ff_dashboard.py`) and applied in `ff_daily_select.choose()`:

- p' = sigmoid(a + b·logit p + family shift), a = +0.102, b = 0.697; family shifts fitted on the
  residuals after Platt, shrunk with 30 pseudo-picks. Out of sample (last 30%): Brier 0.2051 → 0.2021.
- Only the chosen pick and the alternatives shown are corrected. Market ranking, the 75% cap and the
  frozen parameters of `ff_daily_selection.json` are unchanged; the price check uses the corrected
  probability, so it asks for higher minimum odds on over-confident picks.
- The raw value stays in `raw_probability`, and `selection.recalibration` names the version used.
  The dashboard always refits on raw probabilities; a new version is applied only by editing the file.

## Europa and Conference League from Bzzoiro (from 2026-12-10)

Football-Data.org's plan does not include the Europa League or the Conference League. With
`"bsd": {"cups": ["EL", "ECL"]}` in `autonomous.json`, every non-idle cycle reads both cups from
Bzzoiro Sports Data (league ids 8 and 83):

- **Calendar**: events from yesterday to tomorrow (Rome), as `fixture` rows with match ids
  `bsd-<event>`; one `coverage` row per cup.
- **Results**: regulation-time `home_score`/`away_score` (extra time and shoot-outs are separate
  fields at BSD), the whole season once, then the last three days; timing is the scheduled
  estimate, as for Football-Data.org.
- **Clubs**: a club gets its Football-Data.org id from the domestic-league mappings (refreshed
  weekly), so the cup profile reads its league form; clubs of other leagues keep `bsd-<team>`
  and are forecast from the consensus price. A club keeps the first id it was given.
- **Context**: cup fixtures are linked to BSD lineups, absences and consensus odds by event id.
- **Policy**: BSD needs reviewed `fixture` and `result` use (owner approval 2026-12-10). Results
  are single-origin, like Football-Data.org's under the owner's relaxation.

## Pick above base rate (from 2026-12-10)

The pick skips any side stated below its own base rate: such a side is a read *against* it
(Kairat-Craiova, Conference League: "1X" at 54% where it usually lands 72%). The ranking, the
75% cap and the alternatives are unchanged; when no read qualifies the rule is as before.
Owner approval 2026-12-10, after this check:

- Live, 806 settled picks: the 31 below their base rate hit 45.2% for 54.9% stated; the 775
  above hit 69.4% for 72.6%.
- Ten-season league replay (football-data.co.uk, six leagues 2017-18..2026-27, 19,581 matches;
  1X2 and goal markets from the de-margined average price, count models v2 on season venue
  history, frozen parameters): the rule changes 10.8% of picks. On those, hit 58.7% -> 63.2%,
  stated 56.1% -> 63.5%, mean fair odds 1.80 -> 1.60, Brier gain over base rate 0.0193 -> 0.0220
  (difference +0.0027, 95% bootstrap CI -0.0050..0.0106: not significant). Overall: hit 62.1% ->
  62.6%, Brier gain 0.0483 -> 0.0486, positive in 10 of 10 seasons either way.

## Continuous calibration (from 2026-12-10)

`select.calibrated` no longer returns one value per decile: each frozen decile table is made
monotone (pool adjacent violators) and read as a curve, linear between decile centres and flat
beyond the outer ones; a decile without a value keeps the raw probability, as before. The same
applies to the cup tables (not separately replayed). Owner approval 2026-12-10.

Ten-season league replay as in "Pick above base rate", raw market probabilities kept so that
each calibration can be applied; the tables were learned on 2024-25 and 2025-26, so the other
eight seasons (15,465 matches) are out of sample:

| Calibration | Brier, every market | Log loss | Pick hit | Stated | Pick Brier gain | Distinct pick probabilities |
|---|---|---|---|---|---|---|
| Decile steps (before) | 0.20324 | 0.59126 | 62.9% | 64.3% | 0.0508 | 488 |
| Continuous | 0.20259 | 0.58955 | 64.8% | 65.0% | 0.0543 | 2,447 |
| Continuous, monotone (used) | 0.20261 | 0.58960 | 64.8% | 65.1% | 0.0543 | 2,445 |

Pick gain difference against the steps: +0.0035 (95% paired bootstrap CI +0.0008..+0.0062);
positive gain in 8 of 8 seasons either way. The live recalibration of the pick
(`ff_daily_recalibration.json`) was fitted on step-calibrated picks: refit it when enough
picks with continuous calibration are settled.

## Engine health and CLV (dashboard, from 2026-12-10)

Tab "Salute e CLV": last engine cycle, source status, failed runs (public Actions API) and a
warning after two failures in a row. Closing line value of each first pick on a priced market
(1X2 and double chance, over/under 1.5/2.5/3.5, BTTS): the consensus fair probability of the
pick's side at issue against the last quote before kickoff (the pre-match odds read); > 0 when
the market moved towards the pick.

## Playable picks only: no "not multigol" (from 2026-12-10)

Every market is ranked as a yes/no pair and its likelier side is the read. For 1X2 (double
chance), over/under and BTTS the "no" side is a real bet; for a multigol it is not ("home team
not 2-3 goals" is offered by no bookmaker). A multigol is now ranked, picked and shown as an
alternative only on its range ("yes"); otherwise the engine says it with over/under or another
multigol. Owner request 2026-12-10. Ten-season replay: 0.3% of picks were a "not multigol";
hit 64.8% and pick gain 0.0543 -> 0.0542, unchanged.

## Strategy, revision check and auto-reload (dashboard, from 2026-12-10)

Tab "Strategia e salute" adds a bankroll simulation of the value picks ("play"): flat 1-unit
stakes against fractional Kelly (a quarter of (p*o - 1)/(o - 1), at most 5% of the bank, p the
pick probability shown, o the price found), with both curves and maximum drawdowns; and the hit
rate of the morning pick against the pick after the pre-match revision, on settled forecasts
where the revision changed it. The page checks `version.txt` every five minutes while visible
and reloads itself when a new version is published.

## Cross-league Elo challenger for the cups (from 2026-12-10)

Bzzoiro publishes a global club rating: an Elo over about 420,000 club results, one scale for
every linked league, home advantage 65 points. Once a day the cup step reads the clubs of the
day's EL/ECL fixtures from `/ratings/?ordering=global` (at most six pages of 500) into
`bsd-state.json`. For every cup forecast the profile `global_elo` is computed beside the
applied one: the Elo expected score (win 1, draw ½) is turned into two Poisson goal rates whose
sum is the competition's goals per match (its stored results, shrunk to 2.75 with 20 pseudo
matches). It is stored and scored like every profile, but it is never applied and it is not
in the promotion rule's list.

Why live only: the rating history is a paid add-on, and a cross-league Elo rebuilt here from
football-data.co.uk (11 leagues) and openfootball (CL/EL 2017-26) did worse than the current
cup profile on 1,812 cup matches (Brier 1X2 0.631 against 0.571 on 2024-26), because clubs of
leagues outside those files get a rating only from their few cup matches. That test says
nothing about Bzzoiro's rating, which covers those leagues; the live scores will.

## Absence index and challenger (from 2026-12-10)

When Bzzoiro lists unavailable players for a match, the adapter reads each club's season player
totals (`/teams/{id}/player-stats/?season_id=`, kept three days, at most 40 reads a run and never
the last 100 calls of the day) and stores per side: players absent, how many have season stats,
the missing share of minutes (each player's minutes over the club's most-used player's) and of
goal contributions (goals + assists over the club's goals); a doubtful player counts half.
Every forecast keeps it as `diagnostics.absences` and adds the challenger profile `absences`:
the applied forecast's goal rates times exp(-0.3 x missing goal share) per side. 0.3 is a prior,
not a fit: there is no absence history to learn from. The profile is scored like the others,
never applied and not promotable; once a few hundred matches carry the index, the effect will
be fitted on them.

## Cups are never fitted like a league (fix, 2026-12-10)

Once Bzzoiro's EL/ECL results were stored, clubs with three or more cup games this season met
the league fit's minimum, and 11 of 36 cup forecasts of 2026-12-10 were issued from it: a
league model on a handful of cup games, qualifiers included, with no validation (Getafe 34%
to win at home to Inter Club d'Escaldes while the goal markets, priced from the market, gave
2.4 to 0.6 expected goals). Cup fixtures now always take the path they were designed for:
the de-margined price (`market_only`) or, without one, the club profile.

Alternatives are listed like the pick: sides stated above their base rate first.

## Value test against Pinnacle (2026-12-10, research only)

Seven league seasons 2019-20 to 2025-26, six leagues, football-data.co.uk opening and closing
prices; about 13,400 matches. Script `value_test.py` (session scratchpad); nothing changed in
the engine.

- Brier 1X2: Pinnacle close 0.573, open 0.575; our models strength 0.599, blend 0.603,
  base 0.615.
- Independent models betting where their EV against the price exceeds 5/10/20%: ROI -3% to
  -10% per bet, every confidence interval below zero, larger "edges" lose more.
- The engine's picks on priced markets (1X2 sides and over/under 2.5, 26% of picks): ROI
  -3.3% at the average price (CI -5.7% to -0.7%), -0.3% at the best price; expected value
  at Pinnacle's closing fair price -4.2% and -1.3%.
- Best price against Pinnacle's opening fair price, no model: ROI about zero (CI includes
  zero) but closing-line value +2% to +8%, the only positive CLV in the test.

Reading: the price is the right probability source; on these markets the engine forecasts,
it does not find value. Any edge has to come from line shopping (needs per-bookmaker prices)
or from secondary markets, which the files do not price.

Bzzoiro's free odds feed (`/odds/?event_id=`, consensus rows) also prices double chance, draw
no bet, Asian handicap, total goals 0.5-4.5, total corners 7.5-11.5, clean sheet and win to
nil, with opening and closing prices; not team totals over 0.5, multigol, cards or shots.
Per-bookmaker rows (Pinnacle, best price) need the paid plan.

## Total-corners prices and their CLV (from 2026-12-11)

With every Bzzoiro odds read (morning and pre-match) the adapter also reads the free consensus
rows of `/odds/?event_id=&market=total_corners&is_live=false` and stores the lines 7.5-11.5
that have both sides priced as market `CORNERS<line>_FT` [over, under]: one extra call per
read, about two per match a day. The engine does not use them for forecasts; the dashboard's
closing-line value now covers corner picks (`corners_over_<line>`, both sides) like goals and
1X2. Double chance needs no quote of its own: its value is already read from the 1X2 price
(1X = not away). Team goals, multigol, cards and shots stay unpriced on the free plan.

## Live score on the page (from 2026-12-10)

`ff_live.py` runs in the dashboard job after the build: while a forecast match is in play
(5 minutes before kickoff to 150 minutes after) it makes one call to Bzzoiro's
`/events/live/` and writes `live.json` (score, minute, state per dashboard row). The engine
comes first: no call when its count for the day plus the live calls would come within what it
may still need of the daily budget (6 calls per forecast match not yet kicked off, plus 60),
and never more than 60 live calls a day, or 80 when the engine's count, what it still needs
and the live calls stay within half the daily budget; the list holds every live match in the world, 200 a
page, so on busy days a run may read up to three pages; the count is carried in the
published `live.json`. The page reads it every minute and shows the score next to the
forecast, with whether the pick would win if the match ended now (goal and result markets
only). The score lags 5-15 minutes (the workflow runs about every 10 minutes); settled
results still come from the engine. Bzzoiro's licence allows displaying its data on our own
site; we show only the day's forecast matches.

## Cup match statistics and the fouls fix (2026-12-10)

Finished EL/ECL matches are queued for Bzzoiro's `/events/{id}/stats/` (the season so far
once, then each new result): shots, shots on target, corners, fouls, possession, xG when
reported, cards (yellow + red). At most 25 reads a run; recent matches while three quarters of
the day's budget is unused, older ones only while half is. They are stored as tactical
evidence (reviewed use `tactical` for bzzoiro), so cup forecasts get expected corners, cards
and shots once clubs have three venue games with statistics; cup base rates still keep those
markets out of the pick.

Fix: `fouls` was not an admitted tactical metric, so every statistics row carrying it would
have been refused whole (football-data.co.uk added fouls on 2026-12-09; no row had been lost
yet). It is now admitted, and season rows stored without fouls are read once more, so the
cards model gets its fouls signal.

## Final scores the live list missed (2026-12-10)

The engine reads results at night (23:55). Until then the page shows the live score. A
match over (kick-off + 130 min) with no final score in `live.json` is now read from its
competition's finished results on Bzzoiro: one call per competition, at most every 30
minutes, within the same budget rule as the live calls. Cause: on 2026-12-10 the 18:45
matches ran while the live parser still expected `results` instead of `events`.

## Total shots no longer picked; why, one alternative, likely scores (2026-12-11)

Bookmakers quote one, high line for team shots (15.5 / 18.5) where the engine's team lines
stop at 13.5, and the engine's expected shots run about two below this season's counts.
A first attempt read the pick at the half line nearest the engine's own expected count;
that line was the engine's, not the bookmaker's, and gave the opposite side: dropped.
Total-shots markets are now never chosen (owner 2026-12-11). Ten-season replay: hit 64.5%
-> 64.1%, mean fair odds 1.59 -> 1.67, Brier gain over base 0.0506 -> 0.0440; picks move
to 1X2 (50%), shots on target (23%) and team goals (18%).

Each card shows why the market was chosen (base rate, edge, family reliability, score
against the strong threshold), one alternative only, and the three most likely final
scores from the expected goals (Dixon-Coles, rho -0.05).

The header has two buttons: page rebuild (mode `dashboard`) and engine cycle (mode `cycle`).
The page holds no token: both open GitHub's own Run workflow page with the steps.

## Minimum for a straight 1X2 (from 2026-12-13)

A straight 1, X or 2 is picked only at 68% or more (`MIN_STRAIGHT`); below, the next read of the
ranking takes its place (a double chance, team goals...). Owner approval 2026-12-13.
Live 9-13 December: straight "2" picks under 60% hit 5 of 12; away-side 1X2 picks 13 of 26 for
61.5% stated. Ten-season league replay (19,581 matches, `raw.json` as above):

Corrected 2026-12-13 (the first tables above this note came from a filter that did not
reproduce the engine's ranking and priced picks at fair odds). Rerun through `select.choose`
itself (recalibration and the 75% cap included), real prices from the CSV, thresholds checked
on two separate halves:

| Straight 1X2 minimum | Hit | Priced picks | Return at average odds | At bet365 | 2017-22 / 2022-27 (avg) |
|---|---|---|---|---|---|
| none | 64.1% | 51% | -2.3% | -2.9% | -1.4% / -3.1% |
| 58% | 65.0% | 41% | -2.3% | | -1.6% / -2.9% |
| 62% | 65.3% | 33% | -1.7% | -2.2% | -0.7% / -2.8% |
| **68% (kept)** | 65.2% | 25% | -2.1% | -2.6% | -2.1% / -2.2% |

The threshold barely matters; no priced segment (1, X, 2, double chance, over/under 2.5 by
odds band) returns above zero in both halves. Reason: on priced markets the engine's
probabilities ARE the de-margined price, so it cannot beat the book there. The page now marks
each pick as a market read (1X2, over/under, BTTS), a derived read (team goals, multigol: from
the price, not quoted the same way by the book) or a model read (corners, cards, shots: the
engine's own estimate, the only place an edge over the bookmaker can exist).

Better in 10 of 10 seasons and in 6 of 6 leagues. Checked and not adopted: blocking "under"
on shots on target. Ten seasons show those markets calibrated (team over-side stated 60.1%,
landed 60.9%; this season 65.4% / 66.2%), and the block lowered hit x odds 1.070 -> 1.060.

League match stats (corners, cards, shots) come from the football-data.co.uk CSV, published
2-5 days after the match: count picks of league matches stay "in attesa statistiche (2-5 gg)"
until then. Cup stats come from Bzzoiro the same evening.

## Price of every quoted pick (from 2026-12-13)

`best_prices` now reads every market the feeds quote: 1X2, double chance (1X2 key, side "no",
1/(1/x + 1/y) from the same book), over/under 1.5 2.5 3.5 and BTTS. The Bzzoiro consensus
(an average of books) is used only where no single book quotes the outcome, so cup picks get a
reference price. Before: 81 of 97 live forecasts had no price (all cup picks); team goals, shots
on target, cards and multigol still have none (no free feed quotes them). The page's return
columns (`pick_return`, units per pick at the stored odds) and the Tuesday AI analysis read it.

## Shots on target: no engine bias (checked 2026-12-13)

The season replay shown on the page (`dashboard/history.json`, a stored end-to-end replay made
with an earlier engine) expects 9.08 shots on target a match for 9.75 played (766 matches). The
current count model does not: rerun on the same season from the CSV, 9.59 expected for 9.64
played (433 matches with 3+ venue games each side); 2024-25 8.78 / 8.74, 2025-26 8.67 / 8.91.
The engine's 8-game venue window gives the same figures as the full season. Shot-on-target
market probabilities are calibrated over ten seasons (team over side 60.1% stated, 60.9%
landed). No change; the live league picks (from 2026-12-09) will confirm once their stats land.
This season runs about 0.8 shots on target a match above the two before.

## Recalibration refit on ten seasons; corners no longer picked (from 2026-12-13)

The 2026-12-10 recalibration was fitted on 806 picks of the old stored replay; its family
shifts (shots on target -0.30, over/under -0.35) came from cells of 2-17 picks. Refit on the
ten-season league replay (19,581 picks chosen by the current rule, raw probabilities), fitted
on 2017-22 and tested on 2022-27:

| Recalibration | Brier | Log-loss |
|---|---|---|
| none | 0.2226 | 0.6367 |
| 2026-12-10 | 0.2252 | 0.6424 |
| ten seasons (adopted, refit on all) | 0.2224 | 0.6363 |

Shown vs landed on 2022-27: shots on target 56.1% -> 64.8% (landed 63.0%), 1X2 65.6% -> 70.2%
(70.6%), over/under 57.1% -> 70.3% (69.4%), corners 63.6% -> 59.0% (58.6%).

Corners are no longer picked (owner 2026-12-13): picks landed 58.6% for 62.1% stated; without
them hit 65.25% -> 65.60% (2017-22) and 65.22% -> 65.65% (2022-27), gain over base rates
unchanged (0.0503 -> 0.0501, 0.0385 -> 0.0390). Expected corners stay in the match analysis.

## Pick cap 85%, cards no longer picked, two match flags (from 2026-12-13)

Ten-season replay through `choose()` (owner approval 2026-12-13), 2017-22 / 2022-27:

| Rule | Hit | Gain over base rates | Return at average odds |
|---|---|---|---|
| cap 75% | 65.6% / 65.7% | 0.0500 / 0.0388 | -2.2% / -2.0% |
| cap 85% | 71.0% / 72.2% | 0.0549 / 0.0463 | -3.4% / -2.1% |
| cap 85%, no cards | 71.1% / 72.4% | 0.0546 / 0.0462 | -3.4% / -2.0% |

Cards picks landed 3-5 points under their stated probability in both halves; expected cards
stay in the analysis. Two flags on the page and in Telegram, information only (the pick is
unchanged): 🌀 favourite between 45% and 60% (hit about 1 point under stated, -4.7% / -3.2% at
real odds) and 🌱 August-September (hit 2-2.6 points over stated, +1.3% / +0.3%).
The recalibration file keeps the page's holdout format ([before, after]).

## Pre-match revision keeps the morning pick unless its price moved against it (from 2026-12-13)

The revision 55 minutes before kickoff re-runs the forecast with fresher data. Before, its pick
replaced the morning one in every case. Now (`keep_morning_pick`, owner 2026-12-13) the morning
pick stays unless its own raw probability fell by more than 2 points (`KEEP_MOVE`); the revision's
choice is then kept in `selection.kept_morning.revision_pick`. Ten-season replay with the CSV's
opening and closing prices, 2017-22 / 2022-27:

| Price of the morning pick | Picks | Morning pick kept | Re-chosen at the close |
|---|---|---|---|
| moved against (> 2 pt) | 1,394 / 1,366 | 66.1% / 67.2% | 69.1% / 71.6% |
| moved for it (> 2 pt) | 2,111 / 1,746 | 75.1% / 76.3% | 73.3% / 73.4% |
| stable | 6,974 / 5,985 | 70.9% / 72.5% | 71.3% / 72.2% |

Mixed rule: hit 71.1% -> 71.5% and 72.4% -> 73.1%. The replay used closing prices; at 55 minutes
part of the move is still to come, so the live gain should be smaller.

Not adopted (no stable sign in both halves): rest under 5 days, April-May, table distance. The
🌱 early-season flag was removed: with the 85% cap its edge fell to +1.2 / +0.4 points.

## League match stats and xG from Bzzoiro (from 2026-12-13)

Owner approval 2026-12-13, phase 1 of the xG study: collect, no effect on forecasts yet.
`queue_league_stats` lists each covered league's finished BSD events once a day (the season so
far the first time), links them to the Football-Data.org match by mapped clubs and kickoff, and
queues them for `/events/{id}/stats/`. Reads: cups first, then leagues newest first, at most
`LEAGUE_STATS_PER_DAY` = 80 league reads a day inside the existing budget rules. Rows carry xG,
shots, shots on target, corners, fouls and cards. About 10 days to backfill the season.

Two sources for one league match: `stat_value` settles a count on the shared value, else on
football-data.co.uk (the count models' source), else on BSD. Before, any disagreement left the
outcome unsettled. Count models (`fit`, `league_counts`) also take football-data.co.uk first when
it has enough games, so their inputs do not change. BSD settles league count picks the same
evening until the CSV arrives. Phase 2 (after the backfill): test an xG team-strength model
against the price, match by match on information available before kickoff.

## No bet under 68% (from 2026-12-14)

Owner 2026-12-14, after Crystal Palace - Manchester United (X2 at 66%, lost 1-0). `NO_BET` = 0.68 in
`ff_daily_select`: the page keeps every pick and marks those below it "no bet" (`row.no_bet`, card
"Bet / no bet"); Telegram sends only the others, and a sent pick that a revision turns no bet is
announced as withdrawn. Ten-season replay through `choose()`, 2017-22 / 2022-27:

| Filter | Left out | Hit of the rest | Hit minus stated |
|---|---|---|---|
| none | 0% | 70.7% / 72.4% | -0.8 / 0.0 |
| favourite under 45% | 34.6% / 34.4% | 72.8% / 75.0% | -1.2 / +0.3 |
| pick under 65% | 23.5% / 21.2% | 74.1% / 75.8% | -1.0 / +0.1 |
| **pick under 68%** | 33.3% / 29.4% | **74.9% / 77.0%** | -1.4 / +0.2 |
| model-market split 10+ pt (Elo proxy) | 20.0% / 10.9% | 70.1% / 72.3% | -1.1 / -0.1 |

The filter raises the hit rate, not the return: the picks left out are riskier, not mispriced.
Model-market disagreement did not predict misses (10-15 pt: +0.5 / +1.5 over stated).

Details panel: domestic table before kickoff (position, played, points, goal difference), last five
results in any competition, next listed match, confirmed line-up and reported absences of each side
(`team_context`, `teamsheet`). Context only: the engine does not use the table, the next match or
motivation; form enters through recency (last 8 games by venue, strength decay 0.01 a day) and
mostly through the price, which leads on priced matches.

## Serie B (from 2026-12-14)

Owner 2026-12-14. Football-Data.org's free plan has no Serie B, so its calendar and results come
from BSD (league 100) through the `cups` path, and football-data.co.uk's I2 file adds odds, a
second result origin and match stats. Clubs keep BSD ids (`bsd-<id>`); the reviewed CSV aliases
are in `config/autonomous.json` (19 of 20 at start: Sudtirol to add once BSD lists its id). The
engine treats SB as a league (score model, all markets) and ranks markets with Serie A's base
rates (`RATES_AS`). Ten seasons of I2 (3,615 matches), 2017-22 / 2022-27, current rules:

| Base rates | No bet | Hit at 68%+ | Return at bet365 |
|---|---|---|---|
| Serie A (adopted) | 21.3% / 17.8% | 77.3% / 76.5% | -2.6% / -3.9% |
| Serie B, fitted 2017-22 | 38.7% / 35.2% | 73.6% / 73.5% | -2.2% / -7.5% |

Serie B has more draws (32% against 27%) and fewer goals (over 2.5 at 45%). With its own rates
about half of the picks were shots on target; with Serie A's the engine prefers double chances.
Each season, update the aliases for promoted and relegated clubs.

## Coppa Italia (from 2026-12-16)

Owner 2026-12-16, after a Coppa Italia match was missing. Football-Data.org's free plan lists
no domestic cups, so the calendar, results and consensus odds come from BSD (league 42) through
the `cups` path, like the Europa and Conference League. It is a cup (`ff_daily_cup.CUPS`): with a
price the market is the forecast and the cup profile and the Elo rating are challengers; without
a price the cup profile reads each club from its own league. Serie A clubs get Serie A's frozen
strength, Serie B clubs count as "other" (0, about 0.31 below Serie A in log goals) and lower
clubs without stored league form are read from the price alone. The profile was fitted on
European cups only: on domestic cups it is untested, which the live log will show. To enable,
add "CI" to `bsd.cups` and to `target_competitions` in `config/autonomous.json` and to the BSD
source's competitions in `config/source-policy.json`.

## National cups (from 2026-12-22)

Owner 2026-12-22. Same path and model as the Coppa Italia, calendar, results and consensus odds
from BSD: FA Cup (FAC, league 39), Carabao Cup (FLC, 40), Copa del Rey (CDR, 41), DFB-Pokal
(DFB, 43), Coupe de France (CDF, 44), Taca de Portugal (TDP, 92), Taca da Liga (TDL, 93).
Only matches with at least one club of a followed league are kept: the early rounds are hundreds
of amateur matches. Untested on domestic cups, like the Coppa Italia. Cost: about 4 calls a day
per cup plus the odds, teamsheets and statistics of the matches kept.
Not available: BSD lists neither the KNVB Beker nor the national super cups (for the
Supercoppa Italiana see below), checked 2026-12-22 on its public league list and day page.
To enable, same three lists as the Coppa Italia; merge this code first, an unknown code stops the run.

## Supercoppa Italiana (TheSportsDB, 2026-12-23)

`ff_daily_tsdb.py`, code SCI, league 4507: calendar and regulation-time results from TheSportsDB's
documented free API (public key 123, 30 requests a minute). Checked 2026-12-23: Inter-Lazio of
22/12/2026 and matches of the two previous editions, with a shoot-out listed as PEN with the
90-minute score. Four calls in the morning run and four at night; a pre-match run calls only when a
Supercoppa forecast is due. The source is optional: an error is reported and the cycle goes on.
No odds: the cup profile is the forecast, untested on domestic cups. The venue is neutral, without
home advantage, unless the home club plays at its own ground in Italy (`GROUNDS`).
Each season, update `CLUBS` for the promoted clubs. The provider's terms allow storing API data and
describe the free key as for developing and testing projects.

To enable, after merging this code: `"thesportsdb": {"cups": ["SCI"]}` and "SCI" in
`target_competitions` in `autonomous.json`, and a `thesportsdb` source in `source-policy.json`
with `uses: ["fixture", "result"]` and `archive_raw: true`.

## Price markets read from the price (2026-12-14 audit)

Owner request after Hull-Tottenham 14/12: X2 shown at 83% from a 79.5% price, the 2 marked worth
playing at 1.84 from a 54% price, "model agreement" 97% with the price 20 points away. Tested out
of sample on bet365 and market-maximum prices, six leagues, 2017-18..2023-24 (14,674 matches, all
outside the 2024-26 seasons the decile tables were learned on); scripts and the data source in
`audit/calibration_2026_12_14/`.

| Read | 1X2 Brier | Goal markets Brier (30 keys) |
|---|---|---|
| Price, proportional de-margin | 0.57123 | 0.19940 |
| Price through the decile tables (before) | 0.57144 | 0.19975 (worse on 29 of 30) |
| Price, Shin de-margin (now) | 0.57109 | - |

Changes:

- **1X2 and goal markets keep the price's probability** (`select.PRICE_FAMILIES`): no league
  decile table. The tables pulled totals towards 50% where the price is already too timid (over
  2.5 priced 69%, landed 71%), and calibrated the three 1X2 outcomes one by one, so they summed
  0.98-1.06 (Hull: 103%) and the double chance and the straight sides disagreed. Count markets
  (corners, cards, shots) and cup tables keep their tables; the three 1X2 sides are always
  normalised (`select.calibrated_all`).
- **Ends of a decile curve run to (0, 0) and (1, 1)** instead of staying flat: flat, every 2%
  longshot read 8.5% and a home win at 21.0 showed an 82% "edge".
- **Shin de-margin** for the 1X2 consensus (`model.shin`): proportional scaling leaves the
  longshot too much of the margin (away priced 12.6% in the 10-15% band, landed 9.7%). Shin beat
  proportional in 2017-24 and again in 2024-26.
- **Exchange prices net of commission** (`model.EXCHANGES`, Betfair 5% on winnings): a 1.84 pays
  1.80. Before, the exchange was the "best price" for most longshots.
- **No live recalibration for 1X2, over/under and BTTS** (`select.NO_RECAL`): fitted on
  table-calibrated reads, it now overshoots the price (sides at 60-85%: over/under 75.2% shown for
  74.2% landed, BTTS 68.7% for 64.0%, 1X2 +1 point). Team goals and count markets keep it.
- `diagnostics.market_agreement` (applied model against the price) beside `model_agreement`
  (base against strength only); the page shows both.

Live forecasts with quotes in the store (56): Hull-Tottenham X2 80% (was 83%), value alternatives
15 -> 0, 9 picks change market.

### What the price check can and cannot find

Every outcome at the market maximum, 2017-26: -1.1% a bet; at bet365 -6.0%. The engine's value
rule (odds >= fair x 1.07 and >= 1.30) on the old table probabilities: 7,974 plays, -2.1% (95% CI
-8%..+4%), three quarters of them draws at 3-8. On the price itself (1X2 and over/under 2.5, max
price): 783 plays, -10.7% (CI -29%..+8%); margins 3-10% all within noise. A probability taken from
the price cannot beat that price: a "play" can only come from a market the engine prices on its
own (count models), and those have no bookmaker quote in the feeds yet.

### Patterns tested against the Shin price (fit 2005-18, test 2018-26, 16,657 matches)

Log-loss gain over the price, multinomial logit with the price as offset:

| Signal | Gain (mnats, 95% CI) |
|---|---|
| Elo difference | +0.03 (-0.02..+0.09) |
| Form over 5 games | +0.03 (-0.15..+0.18) |
| Promoted clubs, whole season / first 10 games | -0.12 / -0.15 (CI include 0) |
| First 5 rounds | +0.10 (-0.01..+0.20) |
| Last rounds (33+) | -0.01 (-0.16..+0.16) |
| Max vs bet365 price gap | -0.00 (-0.24..+0.32) |
| Home/away intercept | -0.28 (-0.50..-0.06): the old home edge no longer holds |
| Over 2.5: goals vs shots-on-target form (fit 2012-19, test 2019-26) | +0.31 (-0.28..+0.87) |

None beats the price reliably. The venue model behind the `base` profile (same season, last 8 by
venue, at least 3) is far behind it (2015-26, 18,982 matches): Brier 0.612 against 0.575, and the
gap widens with disagreement: model and price 20-30 points apart 0.568 against 0.465, over 30
points 0.576 against 0.379. Promoted clubs are not a special case (0.605 against 0.563). The
challenger rule keeps `base` active because the price's second-window gain (0.009) is under the
0.02 bar; the evidence above is the case for promoting `market`, an owner decision.
## Owner promotion of the price (2026-12-14)

`ff_daily.OWNER_PROFILE = "market"`: on the next cycle the engine writes one strategy decision
(`{"owner": "2026-12-14", ...}`) and `market` becomes the active 1X2 profile; the challenger rule
then runs from it unchanged (another profile replaces it only with 0.02 Brier gain in both windows).
Without a price, `applied` falls back to `base` as before. Setting `OWNER_PROFILE = None` leaves the
rule alone.

Why: the rule kept `base` because the price's second-window gain on 66 live matches (0.009) was
under 0.02. Out of sample, six leagues 2015-26 (18,982 matches), the venue model behind `base`
(same season, last 8 by venue, at least 3 games) scored Brier 0.612 against 0.575 for the
de-margined price. The gap grows with disagreement:

| Base vs price (total variation) | Matches | Base | Price |
|---|---|---|---|
| up to 10 points | 9,135 | 0.632 | 0.624 |
| 10-20 | 6,515 | 0.602 | 0.561 |
| 20-30 | 2,692 | 0.568 | 0.465 |
| over 30 | 640 | 0.576 | 0.379 |

Promoted clubs are no exception (0.605 against 0.563). Live, on the 66 matches where both exist:
0.625 against 0.599. Hull-Tottenham 14/12 sat at 22 points, with `base` reading a Hull win.
Script: `audit/calibration_2026_12_14/base_eval.py`.

Stats queue (2026-12-14): Serie B results came through the cup path and were read before the
league queue, so on the first day their season backlog held up every league. `BSD_LEAGUES` puts
them in the league queue (newest first, inside `LEAGUE_STATS_PER_DAY`); only EL and ECL, which have
no other stats source, keep priority.

## Revisione 2026-12-20 (owner): chiamate, motore, dettaglio, Telegram

- **Chiamate Bzzoiro.** Il 19/12 il motore ha usato 562 delle 600 chiamate, più i punteggi live.
  Ora: coppe (EL, ECL, Serie B, Coppa Italia) lette al mattino e a notte; nei giri pre-partita
  solo il calendario delle coppe con una partita in revisione (`cup_work`). Statistiche
  post-partita solo nel giro delle 23:55 (`STATS_PER_NIGHT` 70, campionati al massimo 40 al
  giorno). Quote angoli solo al mattino; formazioni pre-partita al massimo 2 letture
  (`LINEUP_TRIES`); rose per le assenze ogni 7 giorni, al massimo 15 per giro. Punteggi live
  spenti: il job della pagina non ha più il token Bzzoiro, `ff_live.py` scrive solo il contatore.
- **Motore.** Su 941 pick verificati (ricostruzione 2026-27 + live): tiri in porta ottimisti
  (68%+: 69,8% presi per 74,0% dichiarati), shift di famiglia -0,045 -> -0,20; sopra l'80% i pick
  prendono circa il 77% (1X2 all'83-86%: 70,8% per 84,2%), quindi oltre il 78% la probabilità
  mostrata cresce di un decimo (`tail`). Soglia di consiglio invariata al 68% (sotto il 60% i pick
  prendono il 50% per il 56% dichiarato).
- **Dettaglio partita.** 1-2 pronostici sopra soglia con attendibilità, mercato, rendimento storico
  del mercato (`track`) e frequenza di base, con lo scarto in punti; sotto-tab Dati (range 20°-80°
  percentile, partita o per squadra), Analisi, Profilo motore, Quote. Tolte le barre 1X2 e gol, che
  con il profilo «mercato» riproducevano le quote. Filtri per consiglio, campionato e ricerca.
- **Telegram.** Solo pick forti (⭐ e sopra soglia) e loro revisioni; un resoconto di tutte le
  partite dopo il giro delle 23:55, solo conteggi (prese/giocate), senza elenco squadre.

## Linee del bookmaker, giocate e mercati (2026-12-20, owner)

- **Linee reali**: la chiamata quote del mattino (`/odds/`) non filtra più per
  mercato, così con la stessa chiamata arrivano anche gol squadra e tiri in
  porta. Le linee riconosciute diventano chiavi del motore (`KEY:<chiave>`) e
  il motore sceglie solo le linee che il bookmaker elenca, quando per quel
  gruppo ne ha almeno una. I nomi dei mercati BSD sono registrati in
  `odds_catalog` nello stato per verificarne la mappatura.
- **Soglia per famiglia**: Gol squadra entra da 60% (75.0% presi contro 64.0%
  dichiarati nella fascia 60–68%, n=80); le altre famiglie restano a 68%.
- **Telegram**: la domenica il resoconto aggiunge il controllo delle ultime 4
  settimane per famiglia, con ⚠️ se lo scarto supera 5 punti.
- **Pagina**: filtro per probabilità minima e per icone (⭐ ✅ 💪 ⚽ 🟨 🌀, tutte
  insieme); sul web restano tutti i pronostici. Nel dettaglio le probabilità per
  linea sono evidenziate in verde quando quella linea finora è uscita almeno
  quanto dichiarato. Nuove schede «Le mie giocate» (salvate nel browser) e
  «Mercati» (andamento per famiglia, mercato, settimana e linea).

## Ricalibrazione automatica settimanale (2026-12-21, owner)

`ff_daily_autocal.py`, eseguita dal giro notturno della domenica (o dalla prima notte dopo una
domenica saltata), salva `recalibration-auto.json` nel checkpoint:

- **Correzione per famiglia** (logit, sopra `ff_daily_recalibration.json`, che resta la base delle
  dieci stagioni): bersaglio stimato sui pick live verificati, ristretto verso zero con 150
  pick fittizi (150 pick → metà del peso, 600 → 80%), al massimo 0,10 logit a settimana
  (~2 punti a 70%) e 0,50 in tutto. Vale per tutte le famiglie, 1X2 compreso, prima della regola
  della coda (>78%). La scelta e l'ordine dei mercati non cambiano.
- **Minimo**: nessuna correzione sotto i 150 pick live della famiglia (30/12/26, prima 20); quelle già salvate sotto il
  minimo sono ignorate. I tiri in porta erano saliti di 2 punti su 57 pick, contro la ricostruzione (62,6% per 67,9%, 206 pick).
- **Verifica**: la correzione stimata senza le ultime 2 settimane deve prevederle (log loss)
  in modo netto meglio di quella in uso (margine unilaterale al 90%, sui soli pick che può spostare), con almeno
  30 pick recenti e 50 precedenti; altrimenti resta la precedente.
- **Soglia per famiglia**: ±2 punti (limiti 58–76%) solo se i pick nei 4 punti sotto (o sopra)
  la soglia sono almeno 40 e sono usciti sopra (o sotto) il dichiarato con margine unilaterale
  al 90%.
- I mercati letti dalle quote (`PRICE_FAMILIES`) sono esclusi dallo spostamento live (29/12/26): vedi «Revisione su undici
  stagioni». La correzione vale per tiri in porta, tiri, angoli e cartellini. La soglia per famiglia resta per tutti.
- Ogni esecuzione è registrata (scheda Ricalibrazione, resoconto Telegram della domenica).
  Interruttore: `auto.enabled` in `ff_daily_recalibration.json`. I parametri dei modelli non
  vengono toccati.

## Giocata del giorno e capitale virtuale (2026-12-21, owner)

`ff_daily_giocata.py`, a ogni giro fino al via della prima partita della giocata, salva
`giocata.json` nel checkpoint:

- **Gambe**: pronostici ⭐ (scelta del motore o un'alternativa della stessa partita) sopra la
  soglia della loro famiglia e con una quota reale da almeno 1,10: bet365, poi il miglior
  bookmaker singolo, poi la media dei bookmaker (BSD). Senza quota la gamba non entra.
- **Giocata**: singole e multiple fino a 3 partite con probabilità complessiva da 55% e quota da
  1,40; vince il miglior valore atteso (probabilità × quota − 1).
- **Puntata**: rischio basso (≥70%) 2 u, medio (≥55%) 1 u, alto 0,5 u; ×1,5 se il valore atteso
  supera +3%; al massimo il 5% del capitale. Capitale di partenza 100 u.
- **Ricostruzione**: i giorni dal 9/12 senza giocata salvata sono ricostruiti una volta con la
  stessa regola dai pronostici salvati e dalle quote viste prima della prima partita del giorno.
  Sui dati 9–20/12 nessuna giocata aveva valore atteso positivo (1X2 e gol sono letti dalle quote
  stesse): il valore atteso è mostrato con ogni giocata.
- **Pagina**: righe colorate (⭐ oro, sopra soglia verde, no bet grigio), card della giocata nel
  giorno, calendario in pick presi o unità, scheda «Giocata e capitale» con andamento. Il resoconto
  Telegram della sera riporta la giocata e il capitale.


Dal 22/12/26 la scelta segue la probabilità: fra le singole e le multiple ammesse vince la più probabile
(a parità, il valore atteso migliore). Se fra i ⭐ non c'è nessuna combinazione, si allarga a tutti i pronostici sopra soglia.
Nelle giornate con poche partite c'è un ripiego: prima quota da 1,30 con probabilità da 55%, poi quota da 1,40 con probabilità
sotto il 55% (rischio alto, 0,5 u). La pagina lo segnala sotto la giocata. Giorni senza nessun pronostico quotato restano senza giocata.

## Combinati da controllare su bet365

Quando la matrice dei punteggi viene dalle quote (`market_implied`), il motore calcola anche quattro combinati
(`ff_daily_markets.COMBOS`): 1X + multigol 1-4, 1X + multigol 1-3, casa multigol 1-3, casa multigol 1-2.
Su 10 stagioni di 8 campionati (33.491 partite, football-data.co.uk) sono usciti più spesso di quanto dice
la matrice, in quasi tutte le stagioni. Per questo la probabilità mostrata è quella della matrice più la correzione
misurata: metà più bassa dello scarto, ridotta con n/(n+500). Il combinato compare solo se la stima della matrice è fra il 55% e l'85%.
La «quota minima» è la quota di pareggio × 1,03: conviene giocarlo solo se bet365 paga almeno quella.
La pagina li mostra nel dettaglio partita e nella lista del giorno. La scheda Mercati confronta la stima con quanto è uscito.
Con ➕ si segna la quota bet365 trovata in «Le mie giocate» (puntata 0 per segnarla soltanto), così si verifica se il vantaggio esiste davvero alle quote reali.
X2 + under 4.5 è escluso perché il risultato cambia troppo fra i due periodi.

Dal 22/12/26 ci sono anche 1X + over 2.5 (+1,2 / +1,2 punti) e 1X + under 3.5 (+1,0 / +0,8). Per ogni partita si mostrano
i 3 combinati più probabili. Fra 1X + multigol 1-3 e 1X + under 3.5, che differiscono solo per lo 0-0, resta il più probabile.
Esclusi: 1X + over 1.5 e 1X + multigol 2-5, che con la correzione del pareggio scendono a +0,2 / +0,3 nel 2020-26.
Esclusi anche tutti i combinati con 12 o X2 e 1 + over 1.5, che il motore sovrastima o che sono instabili.

Nella stessa revisione la matrice dalle quote usa `MARKET_RHO = -0.10` al posto di −0.05. Prima il pareggio
era stimato al 24,7% contro il 26,3% uscito; ora è al 25,7%. Il punteggio di Brier migliora sia sul 2015-19
(dove il valore è stato scelto) sia sul 2020-26.

**Rendimento storico dei multigol (29/12/26).** Nella scheda partita un multigol è confrontato con tutte le partite concluse
dello stesso mercato (stima media contro uscito), non più con i soli pick o con la famiglia «Gol squadra», che mescola
mercati diversi. I combinati con meno di 30 partite sono segnati «pochi dati». Controllo su 1.075 partite 2026-27 di sette
campionati (quote bet365): i 18 multigol escono entro 3 punti dalla stima, tutti dentro il margine al 95%.
Nessuna modifica alle probabilità.

## Alternativa tracciata e ricalibrazione dei combinati

Ogni gamba della giocata del giorno salva anche la sua alternativa più probabile: il combinato della stessa partita
con probabilità più alta della gamba, con la quota minima bet365. Il capitale resta sulla giocata, che ha una quota reale.
L'esito dell'alternativa è registrato accanto a quello della giocata: nella pagina (scheda Giocata e capitale, riquadro
«Giocata contro alternativa») e nel resoconto Telegram di fine giornata.

Il motore salva la stima di tutti i combinati in fascia per ogni partita, anche quelli non mostrati (`combo_models`).
Ogni domenica notte la ricalibrazione automatica (`ff_daily_autocal.combo_fit`) sposta la correzione di ogni combinato
verso lo scarto reale (uscito meno stima del motore). Il valore delle dieci stagioni pesa come 500 partite, si muove
al massimo di 2 punti a settimana e resta fra −10 e +10 punti. Un combinato la cui correzione arriva a zero non viene
più proposto (niente vantaggio), ma resta tracciato e torna se gli esiti cambiano. Le modifiche compaiono nella scheda
Ricalibrazione e nel resoconto Telegram della domenica.

## Revisione su undici stagioni (2026-12-29, owner)

38.390 partite 2015-16 / 2026-27 di nove campionati (E0, E1, SP1, I1, I2, D1, F1, N1, P1), quote di apertura
football-data.co.uk, due metà: 2015-20 / 2020-27. Script: `audit/strategies_2026_12_29/`.

**Stime.** Le quote senza margine sono già calibrate, i combinati con la correzione in uso stanno entro un punto e mezzo.
La coda (oltre il 78% la stima cresceva di un decimo) era stata tarata su 176 pick ed era sbagliata sui mercati letti dalle quote:

| Vittoria secca | Uscito | Quota senza margine | Mostrato prima |
|---|---|---|---|
| da 84% (419 / 365 partite) | 88,3% / 89,0% | 87,4% / 87,1% | 78,9% / 78,8% |

Coda e spostamento live non si applicano più a 1X2, Over/Under gol, Gol/NoGol, Gol squadra e multigol letti dalle quote.

**Rendimento a quote bet365** (probabilità da 68%): vittoria secca -2,4% / -1,4%; doppia chance -4,4% / -5,3%; Over/Under 2.5
-3,9% / -4,7%. Nessun mercato e nessuna fascia rende sopra zero in modo affidabile in entrambe le metà.

**Giocata del giorno** (una al giorno, 1 unità):

| Regola | 2015-20 | 2020-27 |
|---|---|---|
| Prima: più probabile, fino a 3 gambe, doppie chance incluse | -9,9% | -5,3% |
| Ora: singola, vittoria secca prima | -2,9% | -0,9% |

Il margine atteso sulle vittorie secche resta circa -3% (misurato sulla chiusura Pinnacle): il -0,9% è anche fortuna.

**Miglior quota fra tutti i bookmaker**: la favorita (da 50%) quando la quota massima supera quella equa ha reso +5,0% / +3,6%,
unico risultato positivo in entrambe le metà. Richiede molti conti aperti; dal 2025 la fonte raccoglie meno bookmaker e i casi
scendono da circa 600 a 55 a stagione. Non adottata.

## Probabilità per linea (2026-12-30, owner)

Motore rifatto girare su 29.896 partite 2015-27 con le sole informazioni disponibili prima di ogni partita
(`audit/strategies_2026_12_29/lines.py`), più 38.377 partite per i gol letti dalle quote.

- **Gli over non sono gonfiati.** Gol: stima e uscito entro 2 punti su ogni linea in tutti i periodi. Conteggi: gli over
  escono in media 1-2 punti più spesso del dichiarato, gli under 1-3 punti meno. Le percentuali sono alte perché le linee sono basse.
- **Totali di angoli e tiri.** Le due squadre sono correlate in negativo (-0,17/-0,19): `TOTAL_RHO = -0.20` stringe la
  distribuzione del totale. Le linee basse salgono di 2-3 punti, le più alte scendono di circa 1. Cartellini e tiri in porta invariati.
- **Verde.** Prima indicava «finora uscito almeno quanto dichiarato»: sulle partite successive le linee verdi hanno
  reso +0,7 punti e le grigie -0,8, troppo poco per chiamarle attendibili. Ora indica una linea che la strategia può
  giocare, fra la soglia di famiglia e `MAX_PICK`.

## Pronostico probabile e non scontato (2026-12-30, owner)

- **Scelta.** `choose` prende la lettura più probabile fra quelle sopra la soglia di famiglia, sopra la propria frequenza
  di base e che valgono almeno `MIN_QUOTE` 1,30 (quota reale se c'è, altrimenti quota equa). Se una quota reale paga più
  della stima con il margine della `value_rule`, quella lettura passa davanti. Prima vinceva la lettura più lontana dalla
  media anche sotto soglia: 97 pronostici live su 225 erano «no bet» con un'alternativa sopra soglia.
- **Prova** (gol e 1X2, 2020-27): partite con un pronostico sopra soglia 77% -> 98%; stimato 74,4%, uscito 74,9%.
  Tiri in porta fra 68% e 77%: 11 stagioni, usciti 2-5 punti più del dichiarato.
- **Vantaggio sulla quota: non trovato.** `edge.py`, 28.022 partite in nove stagioni mai viste dal modello. Log loss 1X2:
  quote 0,9831, soli dati 0,9982, dati e quote 0,9857. Dove il modello dava 68%+ e un valore oltre il 10% (535 casi):
  stimato 74,1%, bookmaker 61,0%, uscito 63,7%, ROI -0,3% ± 6,4. Con valore oltre il 20%: ROI -9,6% ± 14,9 (130 casi).
  Perciò `MAX_EDGE` 10%: un vantaggio più grande è trattato come errore, non come occasione.
- **Conferma pre-partita.** `keep_morning_pick` tiene la scelta del mattino solo se era giocabile (`playable`): altrimenti
  vale quella ricalcolata con le quote della sera.

## Tiri, angoli e cartellini: modello v4 (2026-12-30, owner)

- **Modello.** `expected_v4` corregge la media v2/v3 con i prezzi 1X2 e over 2,5 e con le ultime 15 gare delle due squadre
  (fatti e concessi: tiri, tiri in porta, angoli, cartellini, falli). Totale di partita con dispersione propria. Vale quando
  ci sono storico di stagione e prezzi; altrimenti resta il modello precedente e la pagina lo dice.
- **Prova** (`audit/strategies_2026_12_29/counts_v4.py`): otto stagioni previste solo con le precedenti, 20.231 partite.
  Guadagno di log loss sulla media del campionato, prima -> dopo: angoli 0,0018 -> 0,0067, tiri 0,0187 -> 0,0318, tiri in
  porta 0,0126 -> 0,0245, cartellini 0,0169 -> 0,0206. Dichiarato 70%: uscito 69,8-71,1%.
- **Live** (145 partite ricalcolate dal motore): Brier angoli 0,2193 -> 0,2155, tiri 0,1626 -> 0,1615, tiri in porta
  0,1920 -> 0,1916, cartellini 0,2080 -> 0,2104 (peggio, campione piccolo).
- **Limite.** Gli angoli totali restano poco prevedibili: correlazione fra stima e uscito 0,16.
- **Linee.** Coprono ora tutta la fascia; la pagina mostra le cinque intorno al valore atteso, con la quota degli angoli se
  c'è. Le letture v4 non passano dalle tabelle a decili né dalle ricalibrazioni, stimate sul modello precedente.

## Percentuale prudente (2026-12-30, owner)

- **Cosa si vede.** `prudent` toglie alla probabilità calcolata il margine d'errore del suo mercato. Punti tolti a un 70%: 1X2,
  over/under, gol squadra e multigol 3; BTTS 4; tiri in porta 6 (squadra 4,5); cartellini 6 (6,5); tiri 7 (5,5); angoli 7 (5).
- **Da dove vengono.** `error`: scarto fra leghe-stagioni (2019-27) combinato con il movimento delle quote fino alla chiusura
  o con il disaccordo fra due modelli. `predictability`: scelta dell'owner per tiri, angoli e cartellini, 5 x (1 - correlazione / 0,5).
- **Uso.** Ordina i pronostici, si confronta con la soglia e alza la quota minima. Il registro valuta la probabilità calcolata:
  quella prudente, per costruzione, sta sotto a quanto esce davvero.
- **Gol e 1X2 restano letti dal prezzo.** Provato un modello che parte dal prezzo e aggiunge tiri, angoli, forma, Elo e
  riposo (20.231 partite, 2019-27): log loss dei gol +0,00057 ± 0,00054, Brier over 2,5 0,24071 -> 0,24078. Dove dava la
  squadra di casa sopra 1,5 gol 3+ punti sotto il prezzo (280 casi): prezzo 65,9%, modello 62,4%, uscito 68,6%.
