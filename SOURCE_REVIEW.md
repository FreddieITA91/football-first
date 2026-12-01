# Source review — 2026-11-29

- OpenFootball football.json: CC0 1.0, https://github.com/openfootball/football.json/blob/master/LICENSE.md . README documents upstream Football.TXT and score.ft array; bare score arrays remain unsupported until their semantics are documented. Upstream updates are not guaranteed daily.
- OpenLigaDB: ODbL 1.0, https://www.openligadb.de/en/license . Data from OpenLigaDB (www.openligadb.de), licensed under ODbL 1.0. Public modified database redistribution requires share-alike; aggregate reports retain attribution. API access terms are separate and require review. Provider describes community-entered data and no immutable public snapshots.
- Independent origin has not been established for the pair; no scientific approval is issued.
- Neither source has yet been established as a verified supplier of corner, shot or xG data.
- No registration or retrospective reconstruction is authorized by this review.

## 2026-11-30 — Operational source due diligence (not enrollment approval)

- OpenFootball: public CC0 declaration and Football.TXT upstream generation confirmed: https://github.com/openfootball/football.json/blob/master/LICENSE.md ; https://github.com/openfootball/football.json/blob/master/README.md ; https://github.com/openfootball/deutschland . Upstream original observation/collection provenance is not established by the license or JSON conversion. Obtain a review of where current Bundesliga fixtures and scores actually originate, including possible common upstream sources. No pair independence attestation is issued.
- OpenLigaDB: authoritative German license https://www.openligadb.de/lizenz and API terms https://www.openligadb.de/nutzungsbedingungen (both dated 2026-11-07). The service declares community entry, no third-party database imports, no editorial review, no immutable public history, and no accuracy/SLA guarantee. ODbL permits private research/storage; comply with attribution, applicable share-alike and redistribution requirements. No individual license addenda are offered. The API terms call for change-date polling, caching, jitter, backoff on 429/5xx, limited requests, and a contactable User-Agent. Current collector's plain User-Agent, full season fetches and ephemeral CI do not implement these controls in full; do not activate unattended production polling before compliance. No external contact or approval is represented as completed.
- The repository aggregate audit on 2026-11-30 at approximately 20:20 UTC reports six available OpenFootball leagues, three OpenLigaDB leagues, and only de.1 in the intersection. OpenLigaDB candidate feed: 626 future fixtures, 366 historical scores, 626 feature-ready; no scientific admission. Comparison: 243 matched fixtures, 29 score agreements, 0 conflicts among comparable scores, 214 missing scores, 63 unmatched (29 date discrepancies, 34 unresolved identity). These are candidate diagnostics, not independent outcome evidence. Source overlap, canonical identity, actual kickoff timezone, regulation time, source event ID, independently supported final time, and exact raw payload retention must be reviewed before formal admission.
- Initial pilot recommendation: de.1 only, no broader league claim. No source pair approval, persistence approval, external timestamp authority approval, or retrospective enrollment issued. See docs/operational_activation.md. FF-P0 and FF-P0-C1 remain unchanged. The model's currently implemented prospective primary/secondary endpoints concern goals and 1X2/BTTS, not a fully validated corner/xG/shot/card engine.

## 2026-12-01 — Additional provenance finding and alternative sources

OpenFootball's German upstream repository contains a separate openliga/ directory explicitly converted from OpenLigaDB, including the 2026/27 Bundesliga:
https://github.com/openfootball/deutschland/blob/master/openliga/README.md
https://github.com/openfootball/deutschland/blob/master/openliga/2026-27_de.1.txt
The main Football.TXT file is distinct:
https://github.com/openfootball/deutschland/blob/master/2026-27/1-bundesliga.txt
No proof was found that the main file is independently observed or that it is always derived from OpenLigaDB. The documented connection is sufficient to withhold independent-pair approval until the maintainers establish actual origin and update processes for the specific main file and JSON export. Do not treat agreement as evidence of independence.

Alternative candidate: football-data.org free tier includes Bundesliga fixtures/results and requires registration, a private API token and attribution. Terms section 9.1 restricts referencing retrieved data after cancellation; private long-term archival rights and upstream independence need clarification before use. No registration or data collection initiated.
https://www.football-data.org/client/register
https://www.football-data.org/coverage
https://docs.football-data.org/general/v4/policies.html

Football-Data.co.uk is not chosen as a replacement automated model-training source: its fair use policy limits automated downloads to twice a week for permitted personal/academic research and excludes AI data training projects. No ingestion initiated.
https://football-data.co.uk/contact.php

OpenLigaDB API terms still require change-date polling, caching, meaningful contactable User-Agent, jitter and backoff. The existing exploratory collector is not yet a compliant unattended intake; do not activate it on alwaysdata. https://openligadb.de/en/terms-of-use
