# Autonomous private FootballFirst

This runner replaces the manually supplied snapshot on a configured private
host or via [GitHub Actions with a dedicated private checkpoint](daily_github.md).
It does not depend on a ChatGPT conversation.
No live accounts, paid plans, secrets, feeds or deployed hosts are shipped.
It never places bets, publishes predictions or enrolls matches in FF-P0-C1.

## Setup and one-shot acceptance

1. Use a private Linux host with local persistent disk, reliable time sync,
   owner-only service account/state, Python 3.12+, backup and a monitored
   scheduler. Keep this state separate from scientific cohort state. Review
   provider terms, request budgets, retention, rights and evidence origins.
2. Install the checkout to the path in the units. As the service user, create
   an owner-only state directory with owner-only source-policy.json and
   autonomous.json. Keep secrets in the private systemd EnvironmentFile, not
   in either JSON file. The policy contract is in [daily_shadow.md](daily_shadow.md).
   Each remote source needs its real review reference, policy uses, origin
   group and archive_raw: true. Do not copy fixture review references or
   example domains as a substitute for provider approval. Two feeds from the
   same underlying sports-data origin are not independent.
3. Example autonomous.json (placeholder domains and codes):

       {
         "mode": "private_autonomous_shadow",
         "use_football_data": false,
         "target_competitions": ["BL1", "SA", "PL", "FL1", "PD", "CL", "EL", "ECL"],
         "feeds": [
           {"provider":"your-reviewed-results-a","url":"https://results-a.example/current.json","token_env":"FF_FEED_RESULTS_A"},
           {"provider":"your-reviewed-results-b","url":"https://results-b.example/current.json","token_env":"FF_FEED_RESULTS_B"},
           {"provider":"your-reviewed-context","url":"https://context.example/current.json","token_env":"FF_FEED_CONTEXT"}
         ]
       }

   Each endpoint must be an authorized HTTPS producer of the normalized
   snapshot contract, not a consumer site's UI or an arbitrary vendor's JSON.
   It can bundle only data it is allowed to supply under its policy roles.
   Rows must use that endpoint's exact provider ID. Use the same canonical
   match/team IDs across providers, e.g. fd-* when using Football-Data.org;
   do not infer mappings from similar names or times. Feeds can include recent
   and historical results with independently documented actual kickoff and
   final time; fetch enough verified history to start (minimum three previous
   venue matches per side). Return fresh envelopes even if there is no match.
   The collector rejects envelopes over two hours old or from the future and
   archives exact received bytes by SHA-256. A transport archive is not proof
   of original observation or rights to its underlying raw source; keep
   referenced raw evidence and documented mappings independently. Set allowed
   traffic to one GET per feed per 15-minute cycle with transient backoff.
   Use bounded rolling results and preserve earlier data in SQLite; don't
   keep re-stamping the same observation on each poll.

   Optional player rows add provider, observed_at, source_ref, payload_hash,
   match_id, kickoff, team, player, period_start, period_end and a metrics
   object with only observed minutes, goals, assists, xg, xa, shots, key_passes
   or appearances. Data from a later period or from another fixture is not
   used. This is measured pre-match context, not yet a coefficient. News and
   tactical features are similarly provenance-scoped; only xG is eligible as
   a numerical tactical challenger now. Report missing inputs rather than
   substituting league means or reconstructed odds.

4. Optional direct calendar: enable use_football_data only after reviewed
   Football-Data.org calendar/raw archival authorization and configure
   FF_FD_TOKEN. This adapter does not treat lastUpdated as the final whistle:
   verified results still require independent reviewed sources.
5. Optional direct odds: configure policy provider the-odds-api with market
   and archive_raw only if licensed, add FF_ODDS_API_TOKEN and this optional
   autonomous.json object (sport keys and canonical identities below are
   examples; record separate per-competition aliases):

       "odds": {
         "region": "eu",
         "monthly_request_cap": 400,
         "sports": {"BL1":"soccer_germany_bundesliga"},
         "team_aliases": {"BL1":{"Bayern Munich":"fd-5","Borussia Dortmund":"fd-4"}}
       }

   Per UTC calendar month reserve one request before each contact, capped by
   this local budget (configure below the actual account allowance, with
   headroom for reset timing and any other consumers). Never activate a paid
   plan or enable overage for this service. One region, one h2h market
   [documented by The Odds API](https://the-odds-api.com/liveapi/guides/v4/).
   Only confirmed games today trigger collection. Up to two slots per league
   per Rome day: early (5–16h before its next match) and near match (up to 5h),
   at least 30 minutes apart. Later matches on a crowded day may lack a
   fresh quote. Require exact competition, kickoff and reviewed home/away
   aliases; accept only regular 1X2 triple, not two-way or other lines.
   Capture time and upstream update time are separate. No historical odds
   reconstruction. Missing odds never block a goals-only forecast.
6. Run a private one-shot as the service user with the intended environment:

       python -m ff_daily_autonomous --state /var/lib/football-first-shadow

   Inspect autonomous-health.json and daily.json, check permissions, verify
   input timestamps and monitor one real prospective match through kickoff
   and verified regulation result before enabling the timer. Verify private
   backup/restoration and disk/archive retention policy. Each run takes a
   nonblocking owner-only writer lock, replaces the snapshot/report atomically,
   retries unverified results and produces 7 days of Rome-local scoring,
   including late finishes. The health file differentiates an absent role,
   collection failure, incomplete coverage and a completed cycle; a zero
   prediction count is not evidence that the full slate ran. Persist and
   monitor the timer's exit/noncompletion and stale health file.
7. Only after these checks, enable the provided football-first-shadow.timer.
   It runs every 15 minutes, including late matches and recovery after downtime.
   There is no dependency on Dot/ChatGPT. Coverage is configuration and
   evidence dependent. The runner never backfills a missed pre-match prediction.

## Test status

test_ff_daily_autonomous.py exercises prospectively collected synthetic
snapshots, a retained forecast, two independent sources arriving on separate
runs after midnight, metrics, and failure isolation including 429,
stale envelopes, incompatible source identity and quota limits.
This does not certify a live provider, production host or market performance.
