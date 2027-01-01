# Pre-registration: False-dead curve of `get_proven_dead` and runtime `never_called` across observation windows and traffic models (Study 07)

Date: 2027-01-01. This document is committed, pushed, and tagged as a GitHub
release (`prereg/07-proven-dead-curve`) before any measurement reads outcome
data from the held-out applications. Any change after tagging goes to an
append-only `Deviations` section in `RESULTS.md`, numbered and dated, with the
reason and whether outcomes were known.

## Purpose

Fallow Cloud exposes `get_proven_dead` and `assess_change_safety` so engineers
and coding agents can decide whether a function is safe to delete. Absence of
runtime calls during an observation window is necessary for proving dead code,
but absence alone can be misleading: rare paths such as administrative actions,
error handlers, scheduled jobs, and graceful shutdown routines often do not run
during normal traffic.

`get_proven_dead` addresses this risk by requiring three conditions together:

1. Static reachability flags the function or its file as `unused` (`fallow
   dead-code`).
2. Runtime capture (`@fallow-cli/beacon`) observes the file with zero hits
   (`tracking_state == "never_called"`, `hit_count == 0`, not positive-only
   capture).
3. Completeness gates pass: `file_observed == true`, `workspace_instrumented ==
   true`, `observed_calls >= 10,000`, and `observed_hours >= 6.0`.

By contrast, runtime-only absence evidence (`never_called` regardless of static
status, surfaced as `review_required` + `safe_to_delete` in
`assess_change_safety`) flags every unhit function in observed files.

This deterministic, zero-LLM study measures the empirical false-dead curve of
both surfaces on real containerized open-source Node.js server applications
instrumented with `@fallow-cli/beacon`, judged against held-out rare-path
traffic.

## Question

When `@fallow-cli/beacon` observes normal traffic on containerized open-source
Node.js server applications across observation windows (1h to 168h) and three
traffic models (`uniform`, `skewed`, `sparse`), what share of functions
classified as:

1. `proven_dead` by the `get_proven_dead` policy (static `unused` + runtime
   `never_called` + completeness gates), and
2. runtime-only `never_called` (observed zero-hit functions regardless of static
   status)

are invoked by held-out traffic (administrative actions, error paths, scheduled
jobs, graceful `SIGTERM` shutdown, and unseen normal tail routes)?

## Corpus and frozen selection rule

Primary corpus: 3 self-contained open-source Node.js server applications
registered as `held_out` in [`ledger/corpus.json`](../../ledger/corpus.json),
selected before inspecting any runtime coverage outcomes on the criteria:
Node.js HTTP server, embedded storage (SQLite or filesystem, no external
microservices required), non-trivial server codebase with distinct normal
endpoints plus real admin, error, scheduled/background job, and `SIGTERM`
shutdown paths, and permissive or standard open-source license:

1. **`uptime-kuma`** (`louislam/uptime-kuma`, MIT, pinned commit
   `d35c3fafa1da1fe42d86de55e60632255fd9a225`): Express + Socket.io + SQLite
   monitoring server (Node 26). Already pinned in `ledger/corpus.json`
   (`role: "held_out"`).
2. **`audiobookshelf`** (`audiobookshelf/audiobookshelf`, GPL-3.0, pinned commit
   `d590a580e83909a1098dfd51d804e191274686a6`): Express + Socket.io + SQLite
   media server (Node 24).
3. **`node-red`** (`node-red/node-red`, Apache-2.0, pinned commit
   `3d7a7c4b7432a52189bce4fc53fbdd8b8e281252`): Express + WebSockets flow
   runtime and admin server (Node 24).

Pre-registered fallback rule: if any primary application fails to build or boot
cleanly in a `linux/aarch64` Docker container within 10 minutes (for example,
due to a native addon compilation failure), log the exact failure in `apps.csv`
and substitute **`etherpad`** (`ether/etherpad`, Apache-2.0, pinned commit
`5332cc988ed32f35415ab9ad83a05b220db7324e`, Node 24, zero native dependencies).

No application in this corpus has `role: "tuning"` in `ledger/corpus.json` or in
`fallow`'s precision ledger.

## Tool pins and execution environment

- **Static analyzer:** `fallow` version `4.1.0` (peeled commit
  `79cb25b6b597cb95599d61d7afc10c332c29ffbb`). `scripts/measure.py` resolves the
  verified binary directly (bypassing `mise` shims), disables telemetry
  (`FALLOW_TELEMETRY=off`, `FALLOW_TELEMETRY_DISABLED=1`, `DO_NOT_TRACK=1`), and
  asserts `version == "4.1.0"` and `protocol_version == 1` on every JSON report.
- **Runtime beacon:** public npm package `@fallow-cli/beacon@0.19.0` (MIT),
  installed inside each Docker image at `/opt/fallow-beacon` (outside the app's
  `node_modules` so static analysis never changes).
- **Beacon configuration:** `createNodeBeacon({ transport: "fs", writeToDir:
  "/data/beacon-out", coverageOrigin: "production", runtimeSurface: "server",
  projectId: "<app>", commitSha: "<sha>", flushIntervalMs: 0 })` with
  `NODE_V8_COVERAGE=/data/v8-coverage` preloaded via
  `NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs"`.
- **Flush and shutdown protocol:** `preload.mjs` flushes `@fallow-cli/beacon`
  deterministically on `SIGUSR2` (writing an atomic ack marker after `flush()`
  completes) and intercepts `process.exit` strictly after `SIGTERM` is received
  (plus `beforeExit`) so the real `@fallow-cli/beacon` drains final shutdown
  coverage after the application's own `SIGTERM` handlers execute.
- **Static analysis runs:** `fallow dead-code --root <app_dir> --production
  --format json --quiet --no-cache` with the application's installed
  `node_modules` present so framework plugins are active. A secondary run
  without `--production` is also captured for sensitivity reporting.

## Containerized traffic capture protocol (time split)

Each application runs inside a fresh Docker container with an isolated data
volume across three strictly separated sequential phases:

1. **Phase 0 (`boot`):** Start the server, wait for HTTP readiness, and complete
   minimal initial database/auth seeding required for normal routes to serve
   requests. Send `SIGUSR2` to record the boot baseline beacon payload.
2. **Phase 1 (`normal`, $E = 6$ to $8$ distinct normal workflow categories per
   application):**
   - Pass 1 (warmup): execute one burst of each normal category to load steady-
     state normal modules and record the full live normal observation union.
   - Pass 2 (per-category steady-state capture): execute each normal category
     $c \in \{1, \dots, E\}$ for a fixed burst of requests and flush via
     `SIGUSR2` immediately after each category. Because V8 resets function
     counters on each `v8.takeCoverage()`, each flush records the exact
     incremental `@fallow-cli/beacon` call counts $\mathbf{h}_{a,c}$ for
     category $c$.
3. **Phase 2 (`heldout`, 4 rare-path classes, each flushed separately):**
   - **`admin`:** Authenticated administrative operations (settings update, user
     or role listing/creation, backup/export trigger, diagnostics, resource
     admin CRUD). Flush via `SIGUSR2`.
   - **`error`:** Error and recovery paths (401/403 unauthorized requests, 404
     unknown resources, 400 malformed JSON or schema validation errors, and
     runtime error/catch paths). Flush via `SIGUSR2`.
   - **`cron`:** Real scheduled or background jobs (monitor heartbeat checks and
     retention/cleanup tasks in `uptime-kuma`; cron backup, cache purge, or
     library scan tasks in `audiobookshelf`; inject interval/cron timers and
     context store flush in `node-red`). Flush via `SIGUSR2`.
   - **`shutdown`:** Send `SIGTERM` to PID 1. Wait for the application's real
     graceful shutdown handlers to close servers/databases and for
     `@fallow-cli/beacon` to flush before process exit.

## Function identity, static join, and completeness policy

- **Path normalization:** Strip the container prefix `/app/` from every beacon
  `filePath` to obtain repo-relative POSIX paths. For TypeScript servers
  compiled with `tsc --sourceMap` (`audiobookshelf`), map compiled `dist-server/`
  paths and line numbers back to original `server/` source paths using the
  emitted source maps (falling back to 1:1 `dist-server/` -> repo root mirror
  only if a map entry is absent, logged as a diagnostic count). Exclude
  `node_modules/`, Node built-ins (`node:*`), `/opt/fallow-beacon/`, and test
  files.
- **Function key:** `(rel_path, function_name, line)`. Anonymous functions use
  `""` (or V8's emitted name) with their exact 1-based line number.
- **Static join (`fallow 4.1.0 dead-code --production`):**
  - `static_status = "unused"` if `rel_path` has an `unused-file` finding, OR if
    `(rel_path, function_name)` matches a non-type-only `unused-export` or
    `unused-class-member` finding whose reported `line` is within 2 lines of
    the runtime line OR whose `function_name` is unique in `rel_path` (which
    handles CommonJS `module.exports = { fn }` declarations whose export line
    differs from the function declaration line).
  - `static_status = "used"` otherwise.
  - Sensitivity check: strict exact-line matching (`unused-file` or exact
    `finding.line == fn.line` only) is computed and reported alongside the
    primary rule.
- **Completeness proof (exact `get_proven_dead` thresholds):**
  - `workspace_instrumented == true`
  - `file_observed == true` (the file appeared in at least one observation-window
    beacon payload)
  - `positive_only_capture == false`
  - `excluded_by_config == false`
  - `tracking_state == "never_called"` and `hit_count == 0` in the observation
    window
  - `meets_volume_threshold`: `observed_calls >= 10,000`
  - `meets_window_threshold`: `observed_hours >= 6.0`
- **Evaluated classifiers:**
  - **`get_proven_dead` (`proven_dead == true`):** `static_status == "unused"`
    AND `tracking_state == "never_called"` AND `hit_count == 0` AND all
    completeness proof checks pass.
  - **Runtime-only `never_called`:** `tracking_state == "never_called"` AND
    `hit_count == 0` AND `file_observed == true` AND completeness volume/window
    checks pass (regardless of `static_status`).
  - **Unconditional curve (gate-off diagnostic):** At windows below 6h or below
    10,000 calls, also report the raw `never_called` and `static_unused &
    never_called` false-dead rates alongside the gated rates so the protective
    effect of the 6h and 10,000-call gates is visible on the curve.

## Observation windows, traffic models, and external judges

Two evaluation modes run on the recorded `@fallow-cli/beacon` payloads:

1. **Direct empirical observation (unresampled live capture):** Union of `boot`
   plus all normal workflow categories executed live in the container, evaluated
   with the completeness volume/window gates satisfied (isolating the structural
   rare-path asymptote when every normal workflow has run).
2. **Traffic-model observation curve:** Observation windows
   $W \in \{1, 2, 4, 6, 12, 24, 48, 72, 168\}$ hours across three traffic models,
   with $M = 100$ deterministic Monte Carlo draws per `(app, model, W)` seeded
   by SHA-256 of `"07-proven-dead-curve:{app}:{model}:{W}:{draw}"`:
   - **`uniform`:** $\Lambda = 100$ normal episodes/hour, equal category weights
     $p_c = 1 / E$.
   - **`skewed`:** $\Lambda = 100$ normal episodes/hour, Zipf($s = 1.5$) weights
     $p_{\pi(r)} \propto r^{-1.5}$ over a random permutation $\pi$ of the $E$
     categories per draw (isolating route popularity skew at equal request
     volume).
   - **`sparse`:** $\Lambda = 2$ normal episodes/hour, Zipf($s = 1.5$) weights
     over a random permutation $\pi$ per draw (low-traffic service testing the
     10,000-call and 6-hour completeness gates).
   - In each draw, total episodes $N_{\text{total}} \sim \text{Poisson}(\Lambda
     \cdot W)$ and $(N_1, \dots, N_E) \sim \text{Multinomial}(N_{\text{total}},
     \mathbf{p})$. Cumulative function calls are
     $H_{\text{obs}}(f) = h_{\text{boot}}(f) + \sum_{c: N_c > 0} N_c \cdot
     h_{a,c}(f)$, and `observed_calls` equals $\sum_f H_{\text{obs}}(f)$. A file
     is `file_observed` iff it appeared in `boot` or in at least one category
     $c$ with $N_c > 0$.

Two external judges (grounded strictly in real `@fallow-cli/beacon` executions
outside the observation window):

- **Judge A (rare-path held-out traffic):** A function is `heldout_called` iff
  it had `hit_count > 0` in at least one of `heldout_admin`, `heldout_error`,
  `heldout_cron`, or `heldout_shutdown`.
- **Judge B (combined held-out traffic = rare-path + unseen normal tail):** A
  function is `heldout_called` iff it ran in Judge A OR in any normal workflow
  category $c$ that received $N_c = 0$ episodes during window $W$.

## Hypotheses and decision rules

Primary safety threshold fixed before measurement: **$\tau = 2.0\%$** false-dead
rate for `get_proven_dead` (a function labeled `proven_dead: true` /
`safe_to_delete` with `very_high` confidence must not be called by held-out
traffic more than 2% of the time).

Default policy evaluation point: `skewed` traffic at $W = 6\text{h}$ under
Judge B (the exact `PROVEN_DEAD_MIN_OBSERVED_HOURS = 6` threshold with
production-like route skew and unseen-tail + rare-path risk), alongside the
direct unresampled live capture under Judge A (structural rare-path floor).

1. **H1 (`get_proven_dead` false-dead rate is below 2.0% at the default 6h /
   10k-call policy):**
   - Outcome: pooled false-dead rate $\text{FDR}_{\text{PD}} = \text{false\_dead}
     / N_{\text{proven\_dead}}$ (evaluated on draws where completeness gates
     pass, and on the direct live capture) with exact Clopper-Pearson 95% CI on
     direct live capture and Monte Carlo 95% interval on the `skewed` $W = 6\text{h}$
     policy point.
   - `supported`: both direct live capture (Judge A) and `skewed` $W = 6\text{h}$
     (Judge B) have pooled $N_{\text{proven\_dead}} \ge 20$, point estimate
     $< 2.0\%$, upper 95% bound $< 5.0\%$, and every app with
     $N_{\text{proven\_dead}} \ge 10$ has false-dead rate $< 5.0\%$.
   - `contradicted`: on either direct live capture (Judge A) or `skewed`
     $W = 6\text{h}$ (Judge B), pooled point estimate $\ge 2.0\%$ with lower 95%
     bound $> 2.0\%$, OR any single app has $\ge 5$ false-dead functions AND
     false-dead rate $> 5.0\%$.
   - `inconclusive`: otherwise (including when pooled $N_{\text{proven\_dead}} <
     20$, which leaves insufficient precision to bound the false-dead rate below
     5.0%).
2. **H2 (Runtime-only `never_called` false-cold rate exceeds 5.0%):**
   - Outcome: pooled false-cold rate $\text{FCR}_{\text{RT}} =
     \text{heldout\_called\_among\_never\_called} / N_{\text{never\_called}}$ on
     direct live capture (Judge A) and `skewed` $W = 6\text{h}$ (Judge B).
   - `supported`: both direct live capture (Judge A) and `skewed` $W = 6\text{h}$
     (Judge B) have pooled rate $> 5.0\%$ with lower 95% bound $> 5.0\%$, and at
     least 2 of 3 applications exceed $5.0\%$.
   - `contradicted`: both have pooled rate $< 2.0\%$ with upper 95% bound
     $< 5.0\%$.
   - `inconclusive`: otherwise.
3. **H3 (Static-reachability join reduces false-dead risk relative to
   runtime-only `never_called`):**
   - Outcome: risk difference $\Delta = \text{FDR}_{\text{PD}} -
     \text{FCR}_{\text{RT}}$ on direct live capture (Judge A) and `skewed`
     $W = 6\text{h}$ (Judge B), with Newcombe 95% CI and two-sided Fisher's
     exact test (direct live capture).
   - `supported`: $N_{\text{proven\_dead}} \ge 20$, $\Delta < 0$ with upper 95%
     bound $< 0$ and Fisher $p < 0.05$ on direct live capture, and same sign at
     `skewed` $W = 6\text{h}$.
   - `contradicted`: $\Delta > 0$ with lower 95% bound $> 0$ and Fisher
     $p < 0.05$.
   - `inconclusive`: otherwise (including $N_{\text{proven\_dead}} < 20$).

No multiple-comparison correction is needed across H1, H2, and H3 because each
tests a distinct pre-registered surface and operational decision; exact p-values
and intervals are reported for all three.

## Secondary diagnostics

1. Full false-dead curve across $W \in \{1, 2, 4, 6, 12, 24, 48, 72, 168\}$ hours
   and all three traffic models (`uniform`, `skewed`, `sparse`), for both
   `get_proven_dead` and runtime-only `never_called`, under Judge A and Judge B.
2. Breakdown of false-dead and false-cold functions by rare-path class
   (`admin`, `error`, `cron`, `shutdown`).
3. Completeness-gate protection counts: share of held-out called functions
   blocked by `file_not_observed` (`untracked`), by `below_volume_threshold`,
   and by `below_window_threshold`.
4. Static sensitivity: `fallow dead-code` without `--production`, and strict
   exact-line static-to-runtime matching.

## Exclusions and stop rules

- An application is excluded and replaced by the pre-registered fallback
  (`etherpad`) only if its Docker build or server startup fails within 10
  minutes, or if `@fallow-cli/beacon` fails to capture server coverage (zero
  observed app functions).
- Functions inside `node_modules/`, Node built-ins, `/opt/fallow-beacon/`, and
  test directories are excluded symmetrically from both observation and
  held-out sets.
- Minimum app count to freeze as confirmatory: 2 of 3 applications completing
  all phases cleanly (target: all 3). If fewer than 2 applications complete,
  record the study as `abandoned` with the exact blocker.

## Inference limits

Three open-source Node.js server applications are too few to generalize
statistically to all JavaScript and TypeScript production services. All metrics
are reported both per application and pooled; claims apply strictly to these
applications, the pinned `fallow 4.1.0` + `@fallow-cli/beacon@0.19.0` stack, and
the tested workload regimes.

## Product consequences

- **H1 `contradicted`:** Tighten `get_proven_dead`'s completeness gates (higher
  window/volume thresholds or stricter static/runtime proof) or relabel its
  output from "proven dead" to "not observed in window" in Fallow Cloud
  documentation and MCP tool descriptions.
- **H1 `supported` and H2 `supported`:** Keep the static-reachability join
  mandatory in `get_proven_dead`, and document the measured rare-path false-cold
  risk of runtime-only `never_called` evidence.
- **H1 `inconclusive`:** Record as "not shown" in the outcome ledger and make no
  bounded false-dead safety claim until a larger multi-application study runs.
