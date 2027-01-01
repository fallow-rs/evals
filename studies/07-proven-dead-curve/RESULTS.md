# Results: False-dead curve of `get_proven_dead` and runtime `never_called` across observation windows and traffic models (Study 07)

Date: 2027-01-01. Pre-registration tag:
[`prereg/07-proven-dead-curve`](https://github.com/fallow-rs/evals/releases/tag/prereg/07-proven-dead-curve)
(commit `7ccf43248cf801bcd614622c4f2b74ca52099c7c`).

## Disposition: ABANDONED (do not cite as confirmatory)

**Verdict for H1, H2, and H3: `abandoned`.**

An independent cross-family audit conducted before freezing confirmed that only
1 of the 3 primary applications (`node-red`, which also had 0 `proven_dead`
candidates) completed its intended workload phases cleanly. The other two
applications failed workload execution in ways that did not trigger errors in
the harness:

1. **`uptime-kuma` never authenticated or ran its admin and cron workloads.**
   The pinned commit (`d35c3fafa1da1fe42d86de55e60632255fd9a225`) uses Better
   Auth HTTP setup (`/api/setup`) rather than legacy Socket.IO `setup`/`login`
   events. The Socket.IO helper timed out silently after 15 seconds, leaving
   `startMonitor`, `shrink`, `sendMaintenanceList`, and
   `sendUpdateMonitorIntoList` at 0 hits. Because `sendMaintenanceList` was
   itself classified as `proven_dead`, a single missed admin hit would push the
   exact Clopper-Pearson upper 95% bound from 4.31% to 5.22% (`3/165`),
   reversing H1.
2. **`audiobookshelf` never executed graceful shutdown.** The pinned server
   listens for `SIGINT` (`server/Server.js:274`), not `SIGTERM`. Because
   `beacon-preload.mjs` attached a `SIGTERM` listener, Node suppressed default
   termination and the pre-kill flush captured only 4 `nodeCron` scheduler
   functions (`matchTime`, `apply`, `match`, `matchPattern`, 126 calls total),
   while `Server.stop` received 0 hits.

Under the pre-registered stop rule in [`PREREGISTRATION.md`](PREREGISTRATION.md)
(minimum 2 of 3 applications completing all phases cleanly), Study 07 fails the
confirmatory threshold and is published as **`abandoned`** per
[`GOVERNANCE.md`](../../GOVERNANCE.md). Because outcomes and application
sources were inspected during this run and audit, `uptime-kuma`,
`audiobookshelf`, and `node-red` are retired to `role: "tuning"` in
[`ledger/corpus.json`](../../ledger/corpus.json) and will not be reused in a
future confirmatory study.

Per `GOVERNANCE.md`, the raw captured dataset (`data/*.csv`) and the exact
byte-identical output of `scripts/analyze.py` (`results/*`) are preserved
below as a transparent diagnostic record alongside the audit findings that
invalidated confirmatory claims.

## Audit findings that invalidate confirmatory claims

All seven high-severity and eight medium-severity findings from the independent
cross-family audit were reproduced directly against the captured data and
application source trees:

1. **H1 (`uptime-kuma` unexecuted authenticated workloads):** `better-auth-router.ts:41`
   registers `POST /api/setup` and `better-auth-socket-handler.ts:8` registers
   only `needSetup`. Neither `socket.on("setup")` nor `socket.on("login")`
   exists at commit `d35c3fafa1da1fe42d86de55e60632255fd9a225`. All monitor,
   maintenance, and database shrink operations had 0 hits.
2. **H2 (`audiobookshelf` `SIGINT` vs `SIGTERM` shutdown mismatch):**
   `server/Server.js:274` handles `SIGINT` only. `Server.stop` had 0 hits; the
   reported 4 functions in `heldout_shutdown` were background `nodeCron` ticks.
3. **H3 (Transpiler-generated export getters inflated the H1 denominator):**
   Under `tsx`, `export const` values (strings, numbers, and objects such as
   `CONSOLE_STYLE_*`, `SQL_DATE_FORMAT`, `isNode`, `SHAKE256_LENGTH`, and
   `__test`) emit V8 getter functions that matched `unused-export` under the
   unique-name matcher (35 non-function candidates). Excluding those 35
   non-function exports changes the preserved direct-live H1 ratio from
   `2/165` (1.21%, exact 95% CI 0.15% to 4.31%) to `2/130` (1.54%, exact 95% CI
   0.19% to **5.45%**), moving H1 from supported to inconclusive even before
   fixing `uptime-kuma` authentication.
4. **H4 (H3 overlap and application-composition confounding):** Every
   `proven_dead` candidate is a subset of runtime `never_called`, violating the
   independence assumption of two-sample Fisher and Newcombe intervals. More
   severely, `uptime-kuma` supplied 76.36% of `proven_dead` candidates (126/165)
   but only 19.02% of runtime `never_called` candidates (1,037/5,453), while
   `node-red` supplied 0% of `proven_dead` and 21.51% of runtime `never_called`.
   An exact application-stratified hypergeometric permutation across
   `audiobookshelf` (`39` of `3,243`, `360` false-cold) and `uptime-kuma`
   (`126` of `1,037`, `13` false-cold) gives one-sided `p = 0.05458`, two-sided
   `p = 0.11902`, and a standardized runtime risk of **3.58%** (not 9.11%).
   No causal risk-reduction claim is supported.
5. **H5 (Deviation history completeness):** Earlier draft text omitted the
   attempted and failed `etherpad` fallback, intermediate phase-count
   inspections, the preliminary 2-app `analyze.py` run that returned
   `inconclusive` for all three hypotheses, and four small harness edits
   (15s flush timeout, zero-episode failure check, workspace `node_modules`
   path admission, and stub `FFMPEG_PATH`/`FFPROBE_PATH` binaries). All of
   these are recorded in the complete UTC chronology in the Deviations section
   below.
6. **H6 (`file_not_observed` vs `function_untracked`):** Of the 142 late-called
   functions previously attributed to `file_not_observed`, **141** belonged to
   files already observed during boot or normal traffic (lazy-compiled inner
   functions that only appear in V8 coverage when called, which correspond to
   `function_untracked`, not `file_not_observed`), 1 was a synthetic Node-RED
   function-node identifier, and **0** of the 142 had `static_prod_unused=true`.
   File observation did not prevent 142 `proven_dead` classifications.
7. **H7 (`GOVERNANCE.md` 80% precision entry gate unmet):** `measure.py`
   matched ordinary (non-type-aware) `unused-class-member` findings, whose
   held-out precision in `fallow`'s precision ledger is **76%** (below the 80%
   entry gate; the type-aware variant is 88% and was not enabled).
8. **Medium-severity diagnostic corrections (M1 to M8):**
   - **M1 (Assumed completeness in direct capture):** `analyze.py` forced
     `assume_gates_pass=True` for direct live capture, even though
     `uptime-kuma` recorded only 5,228 actual calls (below `MIN_PRODUCTION_CALLS
     = 10,000`) and no app ran for 6 wall-clock hours. Applying the actual
     10,000-call volume gate leaves only `audiobookshelf` (`1/39`, exact 95% CI
     0.06% to 13.48%).
   - **M2 (30-minute response cache in `audiobookshelf`):** Three
     `libraryItemsBookFilters.js` functions ran during Pass 1 warmup
     (`normal_live_hits = 4`) but were cached by `ApiCacheManager.js` (30-minute
     TTL) during Pass 2 bursts. Counting those demonstrated-live functions as a
     diagnostic judge yields `5/168 = 2.98%`. Repeating cached Pass 2 bursts
     across 168 simulated hours cannot prove an irreducible asymptote.
   - **M3 (Column-number key collisions and line-0 rows):** Dropping
     `columnNumber` merged 43 distinct V8 positions (including 58 positions on
     one anonymous Audiobookshelf key) and left 14 rows with `line == 0`. A
     column-aware diagnostic gives `493/5,550` runtime false-cold positions
     versus `497/5,453` under the registered `(rel_path, name, line)` key.
   - **M4 (Candidate-level vs draw-level gate diagnostics):** `proven_dead_eval.py`
     reported draw-level gate pass rates rather than candidate-level shares of
     held-out called functions blocked by each gate.
   - **M5 (Insufficient CSV and phase validation):** `analyze.py` did not fail
     when fewer than 2 apps completed cleanly or when HTTP/Socket workloads
     silently failed.
   - **M6 (`bcryptjs` seeding in Audiobookshelf boot phase):** Of the 562,144
     calls recorded in Audiobookshelf's `boot` phase, **556,552** came from
     bundled `bcryptjs` hashing during explicit root-user creation and login
     seeding. Organic startup without `bcryptjs` accounted for **5,592** calls.
   - **M7 (Sparse 24h gate pass rate):** In `results/curve.csv`, `uptime-kuma`
     passed the 10,000-call gate in 0% of draws at 6h and 12h, **3%** at 24h
     (lowering the pooled gated rate from 2.38% to 2.35%), 84% at 48h, and 100%
     at 72h.
   - **M8 (Untracked local measurement log):** `work-measure.log` was untracked
     and contained an absolute local home path; removed prior to commit so
     `scripts/check_repo.py` passes cleanly.

## Preserved diagnostic capture (unadjusted, non-confirmatory)

The numbers below are preserved verbatim from `data/*.csv` and
`results/summary.json` (which `scripts/analyze.py` reproduces byte-identically)
for transparency. They must not be interpreted as confirmatory verdicts because
of findings H1 through H7 above.

| App | Repo & Commit | Observed Keys | Never Called | Unadjusted Runtime False-Cold | Unadjusted `proven_dead` | Unadjusted `proven_dead` False-Dead | Workload Completeness |
|---|---|---|---|---|---|---|---|
| `audiobookshelf` | `audiobookshelf/audiobookshelf@d590a580` | 4,046 | 3,243 | 360 / 3,243 (11.10%) | 39 | 1 / 39 (2.56%) | **Incomplete** (`SIGINT` shutdown not executed) |
| `node-red` | `node-red/node-red@3d7a7c4b` | 1,704 | 1,173 | 124 / 1,173 (10.57%) | 0 | 0 / 0 (N/A) | Complete (0 static findings in `packages/node_modules/`) |
| `uptime-kuma` | `louislam/uptime-kuma@d35c3faf` | 1,701 | 1,037 | 13 / 1,037 (1.25%) | 126 (incl. 35 non-fn getters) | 1 / 126 (0.79%) | **Incomplete** (Better Auth admin/cron not executed) |
| **POOLED (invalid)** | 3 apps | 7,451 | 5,453 | 497 / 5,453 (9.11%) | 165 | 2 / 165 (1.21%) | **Failed 2-app stop rule** |

Two real false-dead mechanisms observed in the diagnostic capture remain useful
engineering findings for Fallow Cloud design (non-confirmatory, `tuning`):

1. **`audiobookshelf` `server/libs/recursiveReaddirAsync/index.js:69` (`stat`):**
   `fallow 4.1.0` flagged `exports.stat = stat` as `unused-export` because no
   external file imports it, while the same file calls `stat()` internally
   during the `cron` library scan (3 hits). Joining `unused-export` with
   runtime `never_called` confuses an unused external export with an
   unreachable function body.
2. **`uptime-kuma` `server/uptime-kuma-server.ts` (`stop`, V8 line 301, TS line
   536):** `UptimeKumaServer.stop()` was flagged as `unused-class-member`
   (76% held-out precision in non-type-aware mode) and invoked only during
   `SIGTERM` shutdown.

## Complete deviation and execution chronology (UTC, 2027-01-01)

All post-preregistration events after tagging `prereg/07-proven-dead-curve`
(`7ccf43248cf801bcd614622c4f2b74ca52099c7c`):

1. **01:12 to 01:20 UTC (Attempt 1, outcomes unknown):** Ran `measure.py` on
   `node-red`, `audiobookshelf`, `uptime-kuma`, and fallback `etherpad`.
   `node-red` failed startup (`Circular config node dependency detected:
   out-health`), `audiobookshelf` failed startup (`REACT_CLIENT_PATH is
   required`), `etherpad` failed readiness on `/health` within 90s, and only
   `uptime-kuma` completed. No outcomes were analyzed.
2. **01:21 to 01:25 UTC (Attempt 2, startup config edits; outcomes unknown):**
   Added `x`/`y` coordinates and distinct node names in Node-RED `flows.json`,
   and added `REACT_CLIENT_PATH`, `BACKUP_PATH`, and `SKIP_BINARIES_CHECK=1` to
   Audiobookshelf. Re-ran the 3 primary apps: `node-red` crashed mid-flush
   because Node-RED binds `SIGUSR2` to nodemon exit (`red.js:557`), and
   `audiobookshelf` failed on missing `FFMPEG_PATH`. No outcomes were analyzed.
3. **01:26 to 01:31 UTC (Attempt 3, file-based flush trigger and startup fixes;
   phase counts inspected):** Replaced `SIGUSR2` with a 50 ms `.flush-req-<seq>`
   poll in `beacon-preload.mjs` and `measure.py`, and set `ROUTER_BASE_PATH=""`,
   `FFMPEG_PATH=/usr/bin/true`, and `FFPROBE_PATH=/usr/bin/true` for
   Audiobookshelf. Re-ran the 3 primary apps: `audiobookshelf` failed on
   missing `/data/abs-client/node_modules/next`; `node-red` and `uptime-kuma`
   completed, and `beacon_flushes.csv` was inspected, revealing 0 app functions
   in Node-RED (filtered by `/node_modules\//`) and 0 normal-phase functions in
   `uptime-kuma` (the `tsx` loader worker thread hijacked flush requests).
   `analyze.py` failed with `Completed app uptime-kuma has zero normal
   categories in episodes.csv`.
4. **01:32 to 01:36 UTC (Attempt 4, preload/workspace/client fixes; preliminary
   2-app outcomes viewed):** Added `isMainThread` guard, `snapshotSchedule:
   "manual"`, 15s flush timeout (up from 10s), and Node-RED workspace
   `denyPaths` override in `beacon-preload.mjs`; admitted first-party
   `packages/node_modules/{@node-red,node-red}/` in `measure.py`; added a
   zero-normal-episode failure check in `measure.py`; and fetched
   Audiobookshelf's prebuilt React client via
   `scripts/fetch-client-react-runtime.js`. Re-ran the 3 primary apps:
   `audiobookshelf` timed out in `docker wait` during `SIGTERM`; `node-red` and
   `uptime-kuma` completed. `analyze.py` ran on that 2-app capture and returned
   `inconclusive` for all three hypotheses (with `uptime-kuma` still stuck on
   its `setup-database.js` wizard at 0/931 runtime false-cold).
5. **01:37 to 01:39 UTC (Attempt 5, DB/auth/shutdown fixes; 3-app phase counts
   inspected):** Added `UPTIME_KUMA_DB_TYPE=sqlite` to `uptime-kuma`, read
   `user.accessToken` in `run_audiobookshelf`, and added a pre-kill flush on
   `TimeoutExpired` in `shutdown_phase()`. Re-ran all 3 apps: `beacon_flushes.csv`
   was inspected and showed 0 shutdown payloads for `audiobookshelf` because
   `shutdown_phase()` discarded the return value of the pre-kill `flush_phase()`.
6. **01:39 to 01:42 UTC (Attempt 6, pre-kill return fix; final diagnostic
   capture):** Fixed `shutdown_phase()` to return pre-kill payload files and
   re-ran all 3 apps plus `analyze.py`.
7. **01:50 to 02:50 UTC (Independent cross-family audit and abandonment):**
   Independent audit (`gpt-6.3-astra`, high reasoning effort) confirmed H1
   through H7 and M1 through M8 above. Study 07 was reclassified as
   **`abandoned`** under the pre-registered 2-app stop rule, all three primary
   apps were retired to `tuning`, and no confirmatory claims were promoted to
   the ledger.

## Requirements for a clean follow-up study (fresh pre-registration)

Any future confirmatory evaluation of `get_proven_dead` must start from a fresh
pre-registration on **new `held_out` applications** (none of `uptime-kuma`,
`audiobookshelf`, or `node-red`) with:

1. Pre-verified authentication, admin, cron, and graceful-shutdown (`SIGTERM`
   or `SIGINT` per app) assertions that fail loudly if any target route or
   handler returns an error or records zero hits.
2. Separate organic boot vs explicit seeding phases and cache-busting (or
   longer wall-clock / uncached replay) for normal traffic categories.
3. Static rules restricted to rules meeting `GOVERNANCE.md`'s 80% held-out
   precision floor (enabling `--type-aware` if `unused-class-member` is
   included, and excluding transpiler-generated constant export getters).
4. Exact column-aware function keys `(rel_path, name, line, col)` with verified
   source-map remapping for TypeScript runtimes.
5. Application-stratified, overlap-aware statistical inference (replacing
   unstratified pooled Fisher/Newcombe on overlapping sets) and candidate-level
   gate protection reporting.
