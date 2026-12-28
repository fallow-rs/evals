# Pre-registration: dead-code lifecycle and dependency hygiene (Study 02)

Date: 2026-12-28. This document is committed, pushed, and tagged as a GitHub
release (`prereg/02-dead-code-lifecycle`) before any measurement runs on the
held-out corpus. Changes after tagging go to an append-only `Deviations`
section in `RESULTS.md`, numbered and dated, with the reason.

## Questions

Fallow's precision ledger (`fallow-rs/fallow` `benchmarks/rule-precision.json`)
measures whether dead-code and dependency findings are true at a single commit.
Precision does not measure whether deleting those findings is safe over time or
whether humans clean them up without tooling. This study asks three
deterministic, zero-LLM questions on held-out open-source repositories:

1. **Resurrection rate (safety of deletion):** Over 180 days of subsequent
   development (`T0` to `T1`), what share of dead-code findings flagged at `T0`
   (`unused-export`, `unused-type`, `unused-file`, `unused-dependency`) still
   exist at `T1` and become used ("resurrected")?
2. **Persistence rate (cost of inaction):** Among non-resurrected findings at
   `T0` that were not renamed, what share remain dead 180 days later at `T1`
   instead of being deleted by developers?
3. **Mechanical dependency impact:** At the pinned commit `T1`, what transitive
   package count, disk footprint, and known OSV vulnerability exposure do
   `unused-dependency` findings (and exploratory `unused-dev-dependency`
   findings) represent?

## Corpus

All eight pinned `held_out` repositories from [`ledger/corpus.json`](../../ledger/corpus.json),
matching Fallow's rule-precision corpus:

- `documenso` (`documenso/documenso`, `T1 = cc491f1ec224bda8d3e09338e291ca11fe47641a`)
- `plane` (`makeplane/plane`, `T1 = 723bb178f97b87e80a23df9eed134eb1388d7465`)
- `immich` (`immich-app/immich`, `T1 = 7b27863b13d7ec52340e87637d71a39aa8d7efc0`)
- `react-hook-form` (`react-hook-form/react-hook-form`, `T1 = f3fd1bf4a3cb1265171adfc778f279a3c7e06fc5`)
- `dub` (`dubinc/dub`, `T1 = 6b463b4bdd9ed2fd9aa416f67b5b77d317b1471e`)
- `ghostfolio` (`ghostfolio/ghostfolio`, `T1 = 9cad9e102795aca04a6a58232a22a3fadc680383`)
- `hoppscotch` (`hoppscotch/hoppscotch`, `T1 = 6177eae1875ea4cc8fc46604d65bf85478912d85`)
- `uptime-kuma` (`louislam/uptime-kuma`, `T1 = d35c3fafa1da1fe42d86de55e60632255fd9a225`)

No repository is tuned for this study. Running this study records
`02-dead-code-lifecycle` in `spent_by` for each repository.

## Snapshot selection rule (`T0` and `T1`)

- `T1` is the pinned commit SHA in `ledger/corpus.json`.
- Let `t1_epoch` be the committer Unix timestamp of `T1`.
- `T0` is selected deterministically as the most recent first-parent ancestor
  of `T1` whose committer timestamp is at most `t1_epoch - 180 * 86400`
  (180 days before `T1`), found by:
  `git rev-list --first-parent -n 1 --before=<t1_epoch - 15552000> <T1>`.
- Exclusion: if a repository has no first-parent ancestor at or before 180 days
  prior to `T1`, it is excluded from Q1 and Q2 and reported in `RESULTS.md`.

## Tool pin and execution mode

- Tool: `fallow` version `4.0.1` (commit `e36b983adf074a1382fb1041fa1a40068986a69d`).
- Command: `fallow dead-code --format json --quiet --no-cache` with
  `FALLOW_TELEMETRY=off`.
- Dependency installation rule (paired mode):
  1. For each repository, attempt lockfile installation with install scripts
     disabled (`pnpm install --frozen-lockfile --ignore-scripts`,
     `npm ci --ignore-scripts --no-audit --no-fund`,
     `yarn install --immutable --mode=skip-build`, or
     `bun install --frozen-lockfile --ignore-scripts`) at both `T0` and `T1`.
  2. If installation succeeds at both `T0` and `T1`, measure both commits with
     installed dependencies (`install_mode = "installed"`).
  3. If installation fails at either `T0` or `T1` (for example, due to a
     historical lockfile or package-manager mismatch), remove `node_modules` at
     both commits and measure both `T0` and `T1` without `node_modules`
     (`install_mode = "no_node_modules"`). Never compare an installed snapshot
     against an uninstalled snapshot.
  4. Report both the full-corpus estimates and the sensitivity estimates
     restricted to `install_mode = "installed"` repositories.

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
   (`R*`) to a new path. Excluded from the `deleted` and `resurrected`
   denominators to prevent file moves from biasing deletion counts.
3. `deleted`: `path` was not renamed, and:
   - for `unused-file`: `path` does not exist at `T1`;
   - for `unused-export` and `unused-type`: `path` does not exist at `T1`, or
     `path` exists at `T1` and no longer declares an export matching `symbol`
     (checked via deterministic export-declaration pattern on `T1` file text);
   - for `unused-dependency`: `path` (`package.json`) does not exist at `T1`,
     or `symbol` is no longer a key in `dependencies` of that `package.json`
     at `T1`.
4. `resurrected_candidate`: the file and symbol/dependency declaration still
   exist at `T1`, and Fallow no longer reports `(rule, path, symbol)` at `T1`.

### External verification of `resurrected_candidate`

Disappearance from Fallow output can happen either because a developer started
using the code (`true_resurrection`) or because a config, entry point, or
resolver boundary changed (`analysis_shift`).

For each confirmatory rule:
- Inspect all `resurrected_candidate` findings if there are at most 30, or a
  seeded random sample of 30 (seed `"02-dead-code-lifecycle:<rule>"`,
  stratified evenly across repositories with candidates) if more than 30.
- For each sampled candidate, inspect `git diff T0..T1` and `T1` consumer files
  for a real reference or import added after `T0` (independent of Fallow).
- Classify each sampled candidate as `true_resurrection` or `analysis_shift`
  and record the evidence file/line in `data/resurrection_audit.csv`.
- Estimate the verified resurrection rate as:
  `raw_resurrection_rate * verified_true_share` (exact when all candidates are
  audited).

## Mechanical dependency impact (Q3)

At `T1`, for every `unused-dependency` finding (confirmatory) and
`unused-dev-dependency` finding (exploratory):

1. Parse the workspace lockfile (`pnpm-lock.yaml`, `package-lock.json`, or
   `yarn.lock`) to resolve the installed package version and dependency graph
   where supported.
2. Compute **exclusive transitive packages**: packages reachable in the
   lockfile graph from the unused dependency (including itself) that are not
   reachable from any remaining used dependency in the same workspace.
3. Where `node_modules` is installed at `T1`, compute the disk size in bytes of
   those exclusive packages.
4. Query the public OSV.dev batch API (`https://api.osv.dev/v1/querybatch`,
   ecosystem `"npm"`) for the exact resolved `(package, version)` pairs of
   unused dependencies and their exclusive transitive packages. Record every
   advisory ID (`CVE-*` / `GHSA-*`) and severity.

## Statistical model and estimates

For each confirmatory rule `r`:
- `N_r` = count of `T0` findings excluding `renamed_or_moved`.
- `raw_resurrection_rate` = `resurrected_candidate / N_r`.
- `verified_resurrection_rate` = audited true resurrections / `N_r` (or
  extrapolated via audited share when sampled).
- `persistence_rate` = `still_dead / (still_dead + deleted)` (share of
  non-resurrected, non-renamed findings still dead after 180 days).

Report both:
- **Pooled rate** across all findings, with cluster bootstrap 95% confidence
  interval resampling repositories (`B = 10,000`, fixed seed `20261228`) plus
  exact Clopper-Pearson 95% interval for reference.
- **Repository-average rate** (unweighted mean across repositories with at
  least 1 finding for rule `r`).

## Pre-registered hypotheses and decision rules

Primary confirmatory tests use the **pooled estimate with repository cluster
bootstrap 95% CI** (falling back to exact Clopper-Pearson only when fewer than
3 repositories have findings, noted explicitly):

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
- **Q3 (Mechanical dependency impact):** Descriptive deterministic table
  (no hypothesis test; exact counts of unused dependencies, exclusive
  transitive packages, disk bytes where installed, and OSV advisories).

## Product consequences fixed in advance

- If a rule is **H1 `supported` (< 5% verified resurrection) AND H2 `supported`
  (> 50% persistence):** the rule is eligible for default cleanup guidance in
  agent surfaces, citing this study row.
- If a rule is **H1 `contradicted` (> 5% verified resurrection):** automatic
  deletion or agent auto-removal for that rule must be off by default and carry
  an explicit resurrection warning in docs and agent instructions.
- If a rule is **H2 `contradicted` (< 50% persistence):** Fallow docs do not
  claim that findings from that rule linger indefinitely without tooling.
- If **H1 or H2 is `inconclusive`:** no change to defaults; record as not shown.
