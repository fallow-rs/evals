# Pre-registration: dead-code lifecycle and dependency hygiene replication (Study 03)

Date: 2026-12-29. This document is committed, pushed, and tagged as a GitHub
release (`prereg/03-dead-code-lifecycle-replication`) before any measurement
runs on the held-out corpus. Changes after tagging go to an append-only
`Deviations` section in `RESULTS.md`, numbered and dated, with the reason and
whether outcomes were known.

## Purpose and relation to Study 02

[Study 02](../02-dead-code-lifecycle/RESULTS.md) (`02-dead-code-lifecycle`)
measured 180-day verified resurrection rates (H1), 180-day persistence rates
(H2), and mechanical dependency footprints (Q3) on eight held-out repositories
from Fallow's rule-precision corpus:

- H1 (< 5% verified resurrection): `supported` for all four rules
  (`unused-export`, `unused-type`, `unused-file`, `unused-dependency`).
- H2 (> 50% persistence): `supported` for `unused-export` (71.2%) and
  `unused-dependency` (81.2%); `inconclusive` for `unused-type` (84.1%) and
  `unused-file` (53.2%).

Under [`GOVERNANCE.md`](../../GOVERNANCE.md), a rule is eligible for default
inclusion in agent surfaces and documented outcome claims only after a
`supported` verdict is replicated on a separate corpus (same sign, one-sided
p < 0.05). This study runs the exact Study 02 protocol on eight fresh,
non-overlapping `held_out` JS/TS repositories to test replication of all four
confirmatory rules.

## Questions

1. **Resurrection rate (safety of deletion, H1):** Over 180 days of subsequent
   development (`T0` to `T1`), what share of dead-code findings flagged at `T0`
   (`unused-export`, `unused-type`, `unused-file`, `unused-dependency`) still
   exist at `T1` and become used ("resurrected")?
2. **Persistence rate (cost of inaction, H2):** Among non-resurrected findings
   at `T0` that were not renamed, what share remain `still_dead` 180 days later
   at `T1` instead of being deleted by developers?
3. **Mechanical dependency impact (Q3):** At the pinned commit `T1`, what
   exclusive transitive package count, installed disk footprint, and known OSV
   vulnerability exposure do `unused-dependency` findings (and exploratory
   `unused-dev-dependency` findings) represent?

## Corpus

Eight fresh `held_out` repositories added to [`ledger/corpus.json`](../../ledger/corpus.json),
completely disjoint from Study 02 and from Fallow's `benchmarks/rule-precision.json`.
Each `T1` commit is the default-branch HEAD at pre-registration time (2026-12-29):

- `dokploy` (`Dokploy/dokploy`, `T1 = f6c718a79351d85b0060f345374e6a3cecea787b`)
- `formbricks` (`formbricks/formbricks`, `T1 = 55dc188a11c220ae7c99dbba8da8f89db674bbe8`)
- `linkwarden` (`linkwarden/linkwarden`, `T1 = 3bfe4e55aeacdfdc07f1c1a39ec441d7f86c6493`)
- `karakeep` (`karakeep-app/karakeep`, `T1 = 1ebfb1dc7dd39a05686309a36d3850162000c5b6`)
- `postiz-app` (`gitroomhq/postiz-app`, `T1 = 06fb2b78ab93970614b8538e51b6df92b0e62830`)
- `kaneo` (`usekaneo/kaneo`, `T1 = 16b18d3d2c17da9b8ca71f3229b594dbe0e4e5e4`)
- `openpanel` (`Openpanel-dev/openpanel`, `T1 = a8ac25a95beb2a8deab1e5c083ab0a081329d8df`)
- `sim` (`simstudioai/sim`, `T1 = 856f949a34188e5dbad4f056e957957859ade084`)

No repository was tuned or inspected for Fallow findings before this
pre-registration. Completing this study records
`03-dead-code-lifecycle-replication` in `spent_by` for each repository.

## Snapshot selection rule (`T0` and `T1`)

- `T1` is the pinned commit SHA in `ledger/corpus.json`.
- Let `t1_epoch` be the committer Unix timestamp of `T1`.
- `T0` is selected deterministically as the most recent first-parent ancestor
  of `T1` whose committer timestamp is at most `t1_epoch - 180 * 86400`
  (180 days before `T1`), found by:
  `git rev-list --first-parent -n 1 --before=<t1_epoch - 15552000> <T1>`.
- Exclusion: if a repository has no first-parent ancestor at or before 180 days
  prior to `T1`, exclude it from Q1 and Q2 and report it in `RESULTS.md`.

## Tool pin and execution mode

- Tool: `fallow` version `4.0.1` (commit `e36b983adf074a1382fb1041fa1a40068986a69d`),
  identical to Study 02.
- `scripts/measure.py` resolves binaries directly (bypassing `mise` shims so
  repository `.nvmrc` or `mise.toml` files cannot switch tool versions) and
  asserts `version == "4.0.1"` and `protocol_version == 1` on every Fallow JSON
  output.
- Command: `fallow dead-code --format json --quiet --no-cache` with
  `FALLOW_TELEMETRY=off`, `FALLOW_TELEMETRY_DISABLED=1`, and `DO_NOT_TRACK=1`.
- Dependency installation rule (paired mode):
  1. For each repository, attempt lockfile installation with install scripts
     disabled (`pnpm install --frozen-lockfile --ignore-scripts`,
     `npm ci --ignore-scripts --no-audit --no-fund`,
     `corepack yarn install --immutable --mode=skip-build` for Yarn Berry or
     `yarn install --frozen-lockfile --ignore-scripts` for Yarn Classic, or
     `bun install --frozen-lockfile --ignore-scripts`) at both `T0` and `T1`.
  2. If installation succeeds at both `T0` and `T1`, measure both commits with
     installed dependencies (`install_mode = "installed"`).
  3. If installation fails at either `T0` or `T1`, clean untracked build and
     `node_modules` files at both commits and measure both `T0` and `T1`
     without `node_modules` (`install_mode = "no_node_modules"`). Never compare
     an installed snapshot against an uninstalled snapshot.
  4. Report both full-corpus estimates and sensitivity estimates restricted to
     `install_mode = "installed"` repositories.

## Rules in scope

Confirmatory rules (each meets Fallow's >= 80% held-out precision floor in
`benchmarks/rule-precision.json`):

1. `unused-export` (95% held-out precision)
2. `unused-type` (100% held-out precision)
3. `unused-file` (80% held-out precision)
4. `unused-dependency` (91% held-out precision)

Exploratory rule (below the 80% error floor, reported separately for Q3 only):
- `unused-dev-dependency` (74% held-out precision)

## Finding identity and lifecycle classification (Q1 and Q2)

Each `T0` finding is keyed by `(rule, path, symbol)`, where `symbol` is
`details.export_name` for `unused-export` and `unused-type`,
`details.package_name` for `unused-dependency`, and `""` for `unused-file`.
Deduplicate identical `(rule, path, symbol)` tuples within a commit.

Each `T0` finding is classified at `T1` into one of four mutually exclusive
outcomes:

1. `still_dead`: the exact `(rule, path, symbol)` tuple is also reported by
   Fallow at `T1`.
2. `renamed_or_moved`: `path` does not exist at `T1`, and
   `git diff --name-status --find-renames -M T0 T1` records `path` as renamed
   (`R*`) to a new path. Excluded from `deleted` and `resurrected` denominators.
3. `deleted`: `path` was not renamed, and:
   - for `unused-file`: `path` does not exist at `T1`;
   - for `unused-export` and `unused-type`: `path` does not exist at `T1`, or
     `path` exists at `T1` and no longer declares an export matching `symbol`
     (checked via deterministic export-declaration patterns on `T1` file text);
   - for `unused-dependency`: `path` (`package.json`) does not exist at `T1`,
     or `symbol` is no longer a key in `dependencies` of that `package.json`
     at `T1`.
4. `resurrected_candidate`: the file and symbol or dependency declaration still
   exist at `T1`, and Fallow no longer reports `(rule, path, symbol)` at `T1`.

### External verification of `resurrected_candidate`

Disappearance from Fallow output happens either because a developer started
using the code (`true_resurrection`) or because a config, entry point, or
resolver boundary changed (`analysis_shift`).

For each confirmatory rule:
- Inspect all `resurrected_candidate` findings if there are at most 30, or a
  seeded random sample of 30 (seed `"03-dead-code-lifecycle-replication:<rule>"`,
  stratified evenly across repositories with candidates) if more than 30.
- For each sampled candidate, inspect `T0` and `T1` checkouts and `git diff T0..T1`
  for a real consumer reference or import added after `T0` (independent of
  Fallow).
- Classify each sampled candidate as `true_resurrection` or `analysis_shift`
  and record the evidence file and line in `data/resurrection_audit.csv`.
- Estimate the verified resurrection rate as:
  `audited_true / N_r` when all candidates are audited, or
  `raw_resurrection_rate * (audited_true / audited_n)` when sampled.

## Mechanical dependency impact (Q3)

At `T1`, for every `unused-dependency` finding (confirmatory) and
`unused-dev-dependency` finding (exploratory):

1. Locate the nearest workspace lockfile (`pnpm-lock.yaml`, `package-lock.json`,
   `yarn.lock`, or `bun.lock`) and parse importer-level dependency mappings and
   the package dependency graph.
2. Compute **exclusive transitive packages**: packages reachable from the
   unused dependency (including itself) that are not reachable from any
   remaining used dependency across any importer in the same lockfile.
   Deduplicate exclusive package IDs per repository in `analyze.py`.
3. Where `install_mode = "installed"` at `T1`, compute deduplicated disk size
   in bytes of those exclusive packages from the installed `node_modules` tree.
4. Query the public OSV.dev batch API (`https://api.osv.dev/v1/querybatch`,
   ecosystem `"npm"`) for exact resolved `(package, version)` pairs of unused
   dependencies and their exclusive transitive packages, failing loudly on
   network errors. Record advisory IDs and severities.

## Statistical model and estimates

For each confirmatory rule `r`:
- `N_r` = count of `T0` findings excluding `renamed_or_moved`.
- `raw_resurrection_rate` = `resurrected_candidate / N_r`.
- `verified_resurrection_rate` = audited true resurrections / `N_r` (or
  extrapolated via audited true share when sampled).
- `persistence_rate` = `still_dead / (still_dead + deleted)`.

Primary inference uses **repository cluster bootstrap** (`B = 10,000`, fixed
seed `20261229`):
- Resample repositories with replacement and compute the pooled ratio
  `sum(num) / sum(den)` per draw.
- When `resurrected_candidate > 30` (sampled audit), use a **two-stage cluster
  bootstrap** that resamples repositories and jointly resamples the audited
  candidates (`Binomial(audited_n, audited_true / audited_n) / audited_n`) in
  each draw.
- Fall back to exact Clopper-Pearson 95% CI only when fewer than 3 repositories
  have findings (and the audit is complete).
- Compute exact Clopper-Pearson 95% CI as a reference interval on integer
  pooled counts (omitted for extrapolated sample counts).
- Compute one-sided bootstrap p-values:
  - `h1_p_onesided` = share of bootstrap draws with verified resurrection >= 5.0%.
  - `h2_p_onesided` = share of bootstrap draws with persistence <= 50.0%.
- Report unweighted repository-average rates alongside pooled rates.

## Pre-registered hypotheses, decision rules, and stop rule

Primary confirmatory verdicts on this independent corpus use the pooled
estimate with repository cluster bootstrap 95% CI:

- **H1 (Safe deletion / low resurrection, per rule):**
  Verified 180-day resurrection rate is below 5%.
  - `supported`: 95% CI upper bound < 5.0%.
  - `contradicted`: 95% CI lower bound > 5.0%.
  - `inconclusive`: 95% CI includes 5.0%.
- **H2 (Persistence without tooling, per rule):**
  Among non-resurrected, non-renamed findings, more than 50% remain `still_dead`
  after 180 days.
  - `supported`: 95% CI lower bound > 50.0%.
  - `contradicted`: 95% CI upper bound < 50.0%.
  - `inconclusive`: 95% CI includes 50.0%.
- **Replication of Study 02 (`GOVERNANCE.md` criterion):**
  A rule that was `supported` in Study 02 replicates if Study 03 achieves the
  same direction and one-sided bootstrap p < 0.05 (automatically satisfied
  whenever the two-sided 95% CI clears the threshold).
- **Secondary exploratory analysis (non-confirmatory):**
  Report a pooled 16-repository synthesis combining Study 02 and Study 03 in
  `RESULTS.md` for precision context. This never overrides Study 03's
  independent replication verdicts.
- **Stop rule:** Run all eight pinned repositories once and publish all results
  regardless of verdict. Do not add, drop, or replace repositories after
  measurement begins.

## Product consequences fixed in advance

- If `unused-export` or `unused-dependency` replicates both **H1 `supported`**
  and **H2 `supported`** (same sign, one-sided p < 0.05), that rule clears
  [`GOVERNANCE.md`](../../GOVERNANCE.md)'s replication bar and becomes eligible
  for default cleanup guidance in agent surfaces, linking to the Study 02 and
  Study 03 ledger rows.
- If `unused-type` or `unused-file` is **H1 `supported`** and **H2 `supported`**
  here, it remains at 1-of-2 studies for H2 (Study 02 was `inconclusive`) and
  does not change agent-surface defaults without further replication.
- If any rule is **H1 `contradicted`** (> 5% verified resurrection), automatic
  deletion or agent auto-removal for that rule must remain off by default with
  an explicit resurrection warning.
- If any rule is **H2 `contradicted`** (< 50% persistence), Fallow docs do not
  claim findings from that rule linger indefinitely without tooling.
- If a rule fails to replicate (**H1 or H2 `inconclusive`**), no default
  change occurs; record the replication as not confirmed in `LEDGER.md`.
