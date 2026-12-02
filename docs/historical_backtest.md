# Historical calibration: Bundesliga, 2018/19–2025/26

This is a retrospective, non-monetary test, not a reconstruction of past
published forecasts and not an enrollment in FF-P0 or FF-P0-C1. All official
ledgers, frozen coefficients and admission rules are untouched.

## What was available before play

Use the [OpenFootball CC0 archive](https://github.com/openfootball/football.json/blob/master/LICENSE.md) at
[e6744429ee395bc86f247348c6184bb08d4eb361](https://github.com/openfootball/football.json/tree/e6744429ee395bc86f247348c6184bb08d4eb361).
For 2024/25 and 2025/26 the engine reconstructs the latest source revision with
Git committer time strictly before midnight in Germany on the match day. It
requires the fixture to be listed and unscored at that cutoff, excludes all
current-day scores, and uses the later pinned snapshot only for the outcome.
Unknown results, undated fixtures and ambiguous arrays without an explicit
full-time field are never imputed. Earlier seasons lack a sufficiently
continuous revision archive: training and initial rule selection use a
separate conservative date approximation, prior results through D−2. That
is not evidence of when results were actually published. The Git snapshot
test is stronger, but Git timestamps are not independent publication proof.

Training: 750 qualifying observations from 2018/19–2020/21. Rule selection:
752 from 2021/22–2023/24. Independent chronological validation: 250 archived
2024/25 fixtures. Final archival holdout: **205 of 306** 2025/26 fixtures.
Of the 101 skips, 68 lacked sufficient earlier venue history, 25 were absent
or already scored in the applicable pre-day archive, and eight otherwise
eligible fixtures lacked a supported final label. Across the whole final
season archive, only 294/306 final labels were in the supported schema.
A date-only sensitivity run used 236 qualifying holdout fixtures. It does
not add to the archival holdout. This is a single football data source,
not multiple independent confirmations of every outcome.

## Rules and findings

The baseline uses the last eight same-season home and away games at the
relevant venue. Candidate variants included the last four, weighted last
eight, all season-to-date qualifying games up to 17 per venue, partial
shrinkage towards the current league average, and fitted probability
recalibration. Fixed candidate selection happened on prior seasons; the
candidate had to pass the separate archival validation before the holdout
test. Decision gates are identical for the three markets: paired incremental
Brier/log loss (both lower are better); a positive 95% interval based on
weekly-block bootstrap on the holdout is needed to recommend shadow review.

- **Bundesliga 1X2: season-to-date qualified for shadow review.** On the
  2024/25 archive, Brier was 0.65178 → 0.64005. On the untouched 2025/26
  archive, Brier was **0.62060 → 0.61363** and log loss
  **1.03301 → 1.02344**. Brier improvement 0.00697, weekly bootstrap
  interval 0.00158–0.01347. Exact top-pick accuracy moved from
  52.20% to 51.22%; this is a probability-quality gain, not a pick-rate gain.
  D−2 sensitivity was directionally consistent (0.60436 → 0.59877).
- **Over 2.5 and BTTS: no recalibration passed the pre-holdout gates.** Keep
  current variants unchanged. In the holdout a simple frequency benchmark
  fixed from training beat the current model in both markets: respectively
  0.22155 vs 0.22915 and 0.22875 vs 0.23140 Brier. These are negative
  results for the current model, not an instruction to switch using test
  data. Predeclare a new prospective test that includes this benchmark.
- **Serie A transfer without tuning:** 291 archived fixtures in 2024/25
  and 220 in 2025/26. Same 1X2 rule yielded Brier 0.61202 → 0.61072 in
  2024/25 (interval includes zero), then **0.60907 → 0.61526** in
  2025/26, i.e. worse. Do not copy the Bundesliga change to Serie A.

Example: on 7 November 2025 the 4 November archive would have produced
1X2 37.0% home / 26.1% draw / 36.9% away for Werder–Wolfsburg.
The [official result](https://www.bundesliga.com/en/bundesliga/matchday/2025-2026/10/sv-werder-bremen-vs-vfl-wolfsburg/liveticker)
was 2–1. The replay's 49.3% Over 2.5 was close to even; the actual match
went over. This example isn't evidence by itself.

Historical, time-stamped odds movement, xG, player context, lineups, corners
and news were not available with consistent coverage and suitable access for
this test; none was imputed or calibrated. Do not infer return, profitability
or performance of the full multi-source daily engine from these metrics.

## What changed in the engine

`season_1x2` is now an extra comparison column in future Bundesliga-only
private shadow forecasts and scored reports. It does not drive the issued
prediction, change over/BTTS, enter the automatic profile-promotion list or
apply to any other league. Existing forecasts are not rewritten. Require a
fresh prospective paired sample before reconsidering this status. The
`bl1_frequency_goals` variant also logs the fixed training-frequency
Over/BTTS benchmark alongside the base forecast, without changing
its 1X2 or driving any issued prediction or automatic promotion.

## Reproduce

From the repository, using an adjacent full clone of the public upstream
archive (no account or live-feed token needed):

    git clone --single-branch https://github.com/openfootball/football.json.git ../offball
    python -m ff_backtest --archive ../offball \
      --commit e6744429ee395bc86f247348c6184bb08d4eb361 \
      --output /tmp/footballfirst-backtest.json

The [aggregate machine-readable audit](../audit/backtest_bl1_2018_2026.json)
includes source blob digests, snapshot revisions, skip reasons, train
parameters, metrics and illustrative resolved examples.
