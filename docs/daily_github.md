# GitHub deployment without Oracle

Keep the existing public code repo. Run on a **standard Linux runner** there
and use a **separate private Git repository** as the persistent store. This
uses no private runner minutes and no GitHub Actions cache or artifact to
store the evidence. It does not activate or enroll any scientific FF-P0/C1
workflow. Only disposable local disk is used during execution.

## One-time setup

1. Under FreddieITA91, create a **private** repository (suggested name:
   football-first-state), initialized on main, not a fork. Keep the archive
   private for its entire life. Use no Actions workflows in that repository.
   On main create:
   - `config/autonomous.json` and `config/source-policy.json` as specified
     in [daily_autonomous.md](daily_autonomous.md). Configure usable permitted
     feeds with stable identities; run the synthetic workflow if they are
     not ready. Set `"github_private_archive": true` in the source policy
     and each source record only after reviewing storage on GitHub, data
     retention and the right to retain original evidence in Git history.
   - a root file named `INITIALIZE_SHADOW` containing exactly
     `INITIALIZE PRIVATE SHADOW ONLY`. The first successful checkpoint
     consumes this marker. Never recreate it if a prior checkpoint is lost:
     restore the archived state instead.
   Never store tokens or secrets in either repository's files. Private
   Git history retains data even when a file is removed, so do not use
   this backend for sources that require automatic history erasure.
2. Create a [fine-grained personal access token](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)
   for only the **private archive repository**, granting Contents read/write
   and associated metadata read. Use an expiry and rotate before it elapses.
   Do not grant the public code repository write permissions to this token.
   Retrieve the private repository's numeric ID from
   `gh api repos/FreddieITA91/football-first-state --jq .id` with gh
   already logged in (or equivalent authorized GitHub API read).
3. In the public football-first repository settings, configure the
   `footballfirst-shadow` environment, with deployment restricted to
   the trusted main branch. Treat anyone able to modify workflow code on
   main as able to access the configured data. Keep Actions debug logs off.
   Set environment secrets `FF_STATE_REPOSITORY` (owner/name),
   `FF_STATE_REPOSITORY_ID`, and `FF_STATE_TOKEN`. Add only the necessary
   `FF_FD_TOKEN`, `FF_ODDS_API_TOKEN`, and/or `FF_FEED_A` to `FF_FEED_D`,
   matching token_env in the private configuration. Keep paid feed plans and
   overage disabled unless separately approved.
4. In [Actions](https://github.com/FreddieITA91/football-first/actions/workflows/autonomous-shadow.yml),
   run `FootballFirst private shadow on GitHub` with mode `preflight`.
   It checks the archive identity, private visibility, checkpoint integrity
   and settings without calling sports providers or writing the checkpoint.
   Synthetic mode works without any secrets.
5. In public code repo Settings → Secrets and variables → Actions →
   Variables, set repository variable `FF_PUBLIC_SHADOW_ENABLED=true`
   only when ready to start network collection. Run once in `cycle` mode.
   Confirm that the private repo contains `checkpoint/shadow.sqlite3`,
   `checkpoint/daily.json` and `checkpoint/autonomous-health.json` and that
   there is meaningful provider coverage. The logs on the public workflow
   show only sanitized completion/failure. A workflow completion does not
   prove the feeds are working. Compare a real match captured before kickoff
   with the final regulation result before treating it as operational.

Every half hour at minute 12 and 42 UTC, the run restores and verifies the
last checkpoint on GitHub, runs the private engine and advances the archive
with a normal fast-forward commit. A competing writer cannot overwrite state.
The engine uses current UTC and Rome calendar dates, never the scheduled cron
time as a fake acquisition timestamp. Scheduled runs can be late, missed, or
disabled for inactivity: [GitHub schedule limitations](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
An exact pre-match service-level guarantee is not possible with GitHub cron.

To pause, remove the opt-in variable or set it false; no archive files are
deleted. Inspect private health/report and set up private backups. The
checkpoint is bounded to 96 MiB and 4,000 files for initial/small-scale
deployment; its Git history can grow, so plan reviewed archival before
hitting these limits. Backups and monitored gaps are not simulated by the
scheduled job. Standard Linux runner time on the public repo is free under
[GitHub billing](https://docs.github.com/en/actions/concepts/billing-and-usage).
