# Results: dead-code lifecycle and dependency hygiene replication (Study 03)

Date: 2026-12-29. Pre-registration: [`PREREGISTRATION.md`](PREREGISTRATION.md),
commit `15886828d4d68bf3e64a3bffe6766fc8d3b5ce94`, server-timestamped release
[`prereg/03-dead-code-lifecycle-replication`](https://github.com/fallow-rs/evals/releases/tag/prereg/03-dead-code-lifecycle-replication).
Tool: `fallow` version `4.0.1` (`e36b983adf074a1382fb1041fa1a40068986a69d`).

## Summary

- **None of [Study 02](../02-dead-code-lifecycle/RESULTS.md)'s `supported`
  verdicts replicated on this independent 8-repository corpus.** Every
  repository installed cleanly (`8 of 8` in `installed` mode; 9,225 `T0`
  findings across endpoint spans of 180.0 to 249.0 days).
- **H1 (verified resurrection rate < 5%) is `contradicted` for `unused-export`
  and `unused-type`, and `inconclusive` for `unused-file` and
  `unused-dependency` under the pre-registered estimator:**
  - `unused-export`: **7.7%** (95% CI 5.8% to 12.3%, bootstrap tail share
    0.9939, **contradicted**; common-share repo-average 8.6%; within-repo
    audited average 8.1%). Fragility note: under a post-hoc repository-stratified
    two-stage bootstrap reflecting `sim`'s 4-of-242 sampling fraction, the
    Horvitz-Thompson estimate is **7.0%** with 95% CI **4.3% to 11.3%**
    (crossing 5.0%; see Sensitivity).
  - `unused-type`: **7.3%** (95% CI 5.8% to 11.8%, bootstrap tail share 0.9917,
    **contradicted**; common-share repo-average 8.2%; within-repo audited
    average 8.3%; post-hoc Horvitz-Thompson **8.0%**, stratified 95% CI 5.7% to
    12.2%, remaining above 5.0%).
  - `unused-file`: **9.0%** (95% CI 2.5% to 17.4%, bootstrap tail share 0.7205,
    **inconclusive**; common-share repo-average 5.8%; within-repo audited
    average 5.1%; post-hoc Horvitz-Thompson **5.3%**, stratified 95% CI 1.8% to
    9.5%).
  - `unused-dependency`: **6.3%** (13 of 207 full audit; 95% CI 2.9% to 12.2%,
    bootstrap tail share 0.7420, **inconclusive**; exact Clopper-Pearson 3.4%
    to 10.5%; repo-average 9.1%).
- **H2 (> 50% of `still_dead + deleted` findings remain `still_dead`) is
  `inconclusive` for all four rules:**
  - `unused-export`: **30.3%** pooled (95% CI 19.0% to 84.1%, tail share
    0.7101; repo-average 60.6%).
  - `unused-type`: **43.2%** pooled (95% CI 39.2% to 85.5%, tail share 0.6718;
    repo-average 68.3%).
  - `unused-file`: **48.3%** pooled (95% CI 17.2% to 80.7%, tail share 0.5384;
    repo-average 52.5%).
  - `unused-dependency`: **42.2%** pooled (95% CI 14.3% to 70.7%, tail share
    0.7155; repo-average 47.7%).
- **Q3 (Static lockfile reachability and installed disk footprint at `T1`,
  importer-resolved, internal `workspace:*` links excluded, deduplicated per
  repository):**
  - Across the 8 repositories, 100 `unused-dependency` findings correspond to
    **47 direct-exclusive external declarations**, **799 unique exclusive
    lockfile-reachable transitive packages** (195 measured on disk totaling
    **113.5 MiB**, plus 604 unmeasured packages inside an uninstalled nested
    Docker lockfile in `formbricks`), **3 unique direct OSV advisories** (on
    shared declarations), and **9 unique exclusive lockfile-reachable OSV
    advisories**. No actual package removal was executed; static lockfile
    reachability includes precision false positives (such as `formbricks`'s
    Docker Cube server CLI).
  - Exploratory `unused-dev-dependency` (57 findings, 17 direct-exclusive; 74%
    held-out precision, below the 80% error floor) accounts for **91 unique
    exclusive lockfile-reachable transitive packages** (91 measured on disk,
    **17.1 MiB**), **1 direct OSV advisory**, and **5 unique exclusive
    lockfile-reachable OSV advisories**.
- **Governance actions:** Under [`GOVERNANCE.md`](../../GOVERNANCE.md) and the
  pre-registered product consequences:
  1. Neither `unused-export` nor `unused-dependency` replicates Study 02; no
     rule clears the 2-study bar for default cleanup guidance in agent
     surfaces.
  2. Because H1 is **`contradicted`** for `unused-export` and `unused-type` on
     this corpus, automatic deletion and agent auto-removal for both rules must
     be off immediately (report-only), never a default error, and rule docs and
     agent instructions must add an explicit resurrection warning. A public
     decision record in `fallow` is tracked as a follow-up (`decision_ref: null`
     until filed).

## Corpus and snapshots

All eight fresh `held_out` repositories had a valid first-parent ancestor at
least 180 days before `T1` (spanning 180.0 to 249.0 days) and installed cleanly
with `--ignore-scripts` (or `--mode=skip-build`) at both `T0` and `T1`. Because
all eight repositories ran in `installed` mode, the `installed_only`
sensitivity subset equals the primary all-repository set.

| Project | T0 commit | T1 commit | Days | Commits (T0..T1) | Lockfiles (T0; T1) | T0 findings | T1 findings |
|---|---|---|---|---|---|---|---|
| `dokploy` | `d87229ccd3bc` | `f6c718a79351` | 180.7 | 2,156 | `pnpm`; `pnpm` | 224 | 240 |
| `formbricks` | `c6f9af98d2dd` | `55dc188a11c2` | 180.2 | 1,757 | `pnpm`; `pnpm` | 602 | 2,213 |
| `linkwarden` | `22723575b045` | `3bfe4e55aeac` | 249.0 | 544 | `yarn`; `yarn` | 55 | 125 |
| `karakeep` | `a787ee4704b5` | `1ebfb1dc7dd3` | 184.3 | 676 | `pnpm`; `pnpm` | 273 | 291 |
| `postiz-app` | `d167233e063b` | `06fb2b78ab93` | 180.0 | 1,395 | `pnpm`; `pnpm` | 244 | 244 |
| `kaneo` | `36683724fecc` | `16b18d3d2c17` | 180.2 | 2,570 | `pnpm`; `pnpm` | 461 | 267 |
| `openpanel` | `8fe898a43bbb` | `a8ac25a95beb` | 183.1 | 630 | `pnpm`; `bun` | 509 | 1,427 |
| `sim` | `6e426f853912` | `856f949a3418` | 180.1 | 5,542 | `bun`; `bun` | 6,857 | 7,745 |

## Primary results: Q1 (resurrection) and Q2 (persistence)

### Separation of deterministic scripts and judgment-based audit

Measurement (`scripts/measure.py`) and statistical aggregation
(`scripts/analyze.py`) are deterministic zero-LLM scripts. Classification of
the 117 sampled `resurrected_candidate` rows in `data/resurrection_audit.csv`
is judgment-based: each row was inspected against the `T0` and `T1` git
checkouts by the study author (assisted by a coding assistant), and an
independent cross-family auditor (GPT-6.3 Astra) spot-checked over 20 paired
cases across all four rules (identifying one misclassified row, `kaneo`
`formatDate`, which was corrected before freezing). No full second independent
rater or formal inter-rater calibration subset was run across all 117 rows;
every row's `file:line` evidence is committed in `data/resurrection_audit.csv`
for direct external verification.

Audit breakdown across the 117 pre-registered sample rows:
- `unused-export`: 30 of 376 candidates sampled (stratified across all 8
  repos); **24 `true_resurrection` (80.0%)**, 6 `analysis_shift`
  (`formbricks` `sidebar/index.tsx:692-693` became an `unused-file` at `T1`,
  suppressing 2 export findings; `karakeep` `packages/trpc/package.json:48`
  added wildcard `"./*": "./*.ts"` exports for 2 findings; `kaneo`
  `apps/site/components/ui/menu.tsx:187` removed the unaliased `MenuSeparator`
  export leaving only `MenuSeparator as DropdownMenuSeparator`; `sim`
  `apps/sim/tools/stripe/types.ts:349,517` had zero external references at `T0`
  or `T1`).
- `unused-type`: 30 of 365 candidates sampled; **27 `true_resurrection`
  (90.0%)**, 3 `analysis_shift` (`kaneo` `packages/mcp/package.json:27-29`
  added a `"./device-flow"` subpath export; `karakeep`
  `packages/trpc/package.json:48` added wildcard exports; `postiz-app`
  `stars.and.forks.interface.ts:13` became an `unused-file` at `T1`).
- `unused-file`: 30 of 77 candidates sampled; **17 `true_resurrection`
  (56.7%)**, 13 `analysis_shift` (7 `kaneo` files under `tests/api/` and
  `tests/api-integration/` whose test globs already existed at `T0` in
  `apps/api/vitest.config.ts:6` and `vitest.integration.config.ts:7` before
  migrating to `vite-plus` at `T1`; `sim` `trigger.config.ts:49`, `docx.cjs`,
  `pptxgenjs.cjs` already active at `T0` and `scripts/check-migrations-safety.test.ts`
  gaining Vitest CI discovery at `.github/workflows/checks.yml:1222` and
  `scripts/vitest.config.ts:24`; `formbricks` `charts/formbricks/cube/cube.js:198`
  active Helm config gaining a test `require.resolve`; `openpanel` static
  public CDN asset `apps/public/public/op1.js`).
- `unused-dependency`: all 27 of 27 candidates audited; **13
  `true_resurrection` (48.1%)**, 14 `analysis_shift` (8 `@radix-ui/react-*`
  declarations in `sim/apps/sim/package.json` with zero code imports in
  `apps/sim`, imported in `packages/emcn` and for dialog/dropdown also in
  `apps/docs/package.json:44-45`; 3 `openpanel` declarations retained in
  `apps/api/package.json:26` and `apps/start/package.json:135,163` while other
  workspaces in `packages/core` use them; 2 `linkwarden` Expo packages in
  `apps/mobile/package.json:48,67` after `app.json` migrated to
  `app.config.ts:1`; 1 `postiz-app` `@langchain/community` at `package.json:59`
  with zero imports repo-wide).
  - Adjudication of borderline `true_resurrection` rows: `sim` `docx` and
    `pdfjs-dist` both gained genuinely new direct static TS imports
    (`document.server.ts:2`, `pdf-parser.ts:3`), satisfying the pre-registered
    new-import criterion even though both had dynamic/bundler runtime usage at
    `T0` (`build.ts:72-78`, `pdf-renderer.ts:28,184-191`). `dokploy`
    `@octokit/auth-app` gained test-only `vi.mock("@octokit/auth-app")` in
    `apps/dokploy/__test__/git-provider/clone-token-header.test.ts:14` (the
    production import lives in `packages/server/src/utils/providers/github.ts:6`
    with its own declaration in `packages/server/package.json:54`). Sensitivities
    excluding these rows appear below.

### All 8 repositories (primary and installed-only)

Note: `H1 tail` and `H2 tail` report percentile-bootstrap tail shares
(`P(draw >= 0.05)` and `P(draw <= 0.50)`), per the pre-registered formula, not
null-calibrated hypothesis test p-values. `Common-share repo-avg` applies the
rule-level pooled audit share to each repository; within-repo audited averages
are reported in the Sensitivity section. The H2 denominator (`still_dead +
deleted`) excludes all `resurrected_candidate` rows (including those later
audited as `analysis_shift`).

| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | H1 tail | Common-share repo-avg | H1 (<5%) | Persistence (95% CI) | H2 tail | Repo-avg pers. | H2 (>50%) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `unused-export` | 8 | 3,899 | 1,069 | 2,454 | 72 | 376 (9.6%) | 7.7% (5.8% to 12.3%) | 0.9939 | 8.6% | **contradicted** | 30.3% (19.0% to 84.1%) | 0.7101 | 60.6% | **inconclusive** |
| `unused-type` | 8 | 4,512 | 1,791 | 2,356 | 34 | 365 (8.1%) | 7.3% (5.8% to 11.8%) | 0.9917 | 8.2% | **contradicted** | 43.2% (39.2% to 85.5%) | 0.6718 | 68.3% | **inconclusive** |
| `unused-file` | 8 | 485 | 197 | 211 | 16 | 77 (15.9%) | 9.0% (2.5% to 17.4%) | 0.7205 | 5.8% | **inconclusive** | 48.3% (17.2% to 80.7%) | 0.5384 | 52.5% | **inconclusive** |
| `unused-dependency` | 8 | 207 | 76 | 104 | 0 | 27 (13.0%) | 6.3% (2.9% to 12.2%) | 0.7420 | 9.1% | **inconclusive** | 42.2% (14.3% to 70.7%) | 0.7155 | 47.7% | **inconclusive** |

Exact Clopper-Pearson 95% reference intervals on pooled integer counts:
- `unused-export`: raw resurrection 8.7% to 10.6%; persistence 28.8% to 31.9%
  (verified count is extrapolated from a 30/376 sample, so exact binomial CI is
  omitted).
- `unused-type`: raw resurrection 7.3% to 8.9%; persistence 41.7% to 44.7%
  (verified count extrapolated from a 30/365 sample).
- `unused-file`: raw resurrection 12.7% to 19.4%; persistence 43.3% to 53.3%
  (verified count extrapolated from a 30/77 sample).
- `unused-dependency`: raw resurrection 8.8% to 18.4%; verified resurrection
  (13/207) 3.4% to 10.5%; persistence 34.9% to 49.8%.

### Per-repository persistence and raw resurrection rates

| Project | `unused-export` pers. (raw res.) | `unused-type` pers. (raw res.) | `unused-file` pers. (raw res.) | `unused-dependency` pers. (raw res.; audited true) |
|---|---|---|---|---|
| `dokploy` | 44.6% (6.3%) | 42.9% (0.0%) | 40.0% (0.0%) | 90.0% (9.1%; 3/3) |
| `formbricks` | 90.6% (14.5%) | 83.9% (14.8%) | 94.9% (4.9%) | 100.0% (14.3%; 1/1) |
| `kaneo` | 0.6% (19.1%) | 11.9% (15.2%) | 0.0% (39.5%) | 0.0% (0.0%; 0/0) |
| `karakeep` | 74.8% (15.6%) | 96.9% (11.0%) | 5.3% (17.4%) | 16.7% (14.3%; 2/2) |
| `linkwarden` | 85.7% (12.5%) | 100.0% (16.7%) | 100.0% (0.0%) | 100.0% (23.1%; 1/3) |
| `openpanel` | 73.7% (7.3%) | 71.8% (5.7%) | 69.0% (12.1%) | 49.1% (6.6%; 1/4) |
| `postiz-app` | 97.6% (1.6%) | 100.0% (1.7%) | 96.8% (3.1%) | 9.5% (12.5%; 2/3) |
| `sim` | 16.9% (8.6%) | 38.8% (7.8%) | 14.0% (5.5%) | 16.7% (64.7%; 3/11) |

## Post-hoc sensitivity analyses and exploratory synthesis

All post-hoc sensitivities below are non-confirmatory and logged in Deviations.
The stratified resurrection sensitivity and 16-repository synthesis are
reproduced automatically by `scripts/analyze.py` in
`results/summary.json["exploratory_sensitivity"]`.

1. **Repository-stratified audit sensitivity (unequal sampling weights):**
   Because `generate_audit_sample()` allocates 30 audits evenly across
   repositories while `sim` supplies 242 of 376 `unused-export` candidates
   (audited 4/242) and 305 of 365 `unused-type` candidates (audited 5/305), the
   pre-registered global binomial draw ignores unequal inclusion probabilities
   and within-repo share variance. Re-estimating via Horvitz-Thompson with a
   repository-stratified two-stage bootstrap (`B = 10,000`, seed `20261229`,
   independent binomial draw per selected non-census repository occurrence,
   census repositories fixed):
   - `unused-export`: HT **7.0%**, stratified 95% CI **4.3% to 11.3%** (tail
     share 0.9285, crosses 5.0%; within-repo audited average **8.1%**). This
     shows the primary `contradicted` verdict for `unused-export` is sensitive
     to the sampling-weight model.
   - `unused-type`: HT **8.0%**, stratified 95% CI **5.7% to 12.2%** (tail
     share 0.9873, stays above 5.0%; within-repo audited average **8.3%**).
   - `unused-file`: HT **5.3%**, stratified 95% CI **1.8% to 9.5%** (tail
     share 0.5437; within-repo audited average **5.1%**; lower than the 9.0%
     common-share estimate because `kaneo` held 51 of 77 candidates with only 1
     of 8 audited true).
   - `unused-dependency`: HT **6.3%**, stratified 95% CI **2.9% to 12.2%**
     (100% census audit; within-repo average **9.1%**).
2. **Unlimited `git diff` rename matching (`-M -l0`) sensitivity:** Git's
   default `diff.renameLimit` skipped exhaustive rename detection in `sim`,
   `formbricks`, and `kaneo`. Re-running rename matching with `-l0` moves 313
   `deleted` rows to `renamed_or_moved` (`sim`: 130 exports, 177 types, 1 file;
   `formbricks`: 2 exports, 3 types; `kaneo`: 0 matched `T0` findings):
   - `unused-export`: persistence rises from 30.3% to **31.5%** (95% CI 19.9%
     to 84.4%, still `inconclusive`); verified resurrection rises from 7.7% to
     **8.0%** (95% CI 6.0% to 12.4%, still `contradicted`).
   - `unused-type`: persistence rises from 43.2% to **45.1%** (95% CI 41.1% to
     86.2%, still `inconclusive`); verified resurrection rises from 7.3% to
     **7.6%** (95% CI 5.9% to 11.9%, still `contradicted`).
   - `unused-file`: persistence 48.4% (17.2% to 80.7%), verified resurrection
     9.0% (2.5% to 17.4%), both unchanged.
3. **Aliased export regex bug (`export { A as B }`) sensitivity:**
   `export_exists_in_text()` matched the local name `A` inside aliased export
   blocks (`export { A as B }`), leaving 15 deleted public export names in
   `kaneo` (`apps/site/components/ui/menu.tsx` and 3 `apps/web/src/components/ui/`
   files, including sampled `MenuSeparator`) classified as `resurrected_candidate`
   instead of `deleted`. Reclassifying those 15 rows as `deleted` and drawing a
   fresh deterministic 30-row audit sample (`25/30` true on audit) gives
   `unused-export` raw resurrection 361/3,899 (9.3%), primary verified
   resurrection **7.7%** (95% CI **5.9% to 11.2%**, tail share 0.9950,
   `contradicted`), and stratified HT **8.4%** (95% CI **5.3% to 10.0%**).
4. **`unused-dependency` first-use and non-mock sensitivity:**
   - Excluding `sim` `docx` and `pdfjs-dist` (already used dynamically/in
     bundlers at `T0`): **11 of 207 = 5.3%** (95% CI 2.5% to 9.9%, tail share
     0.5883, still `inconclusive`).
   - Also excluding `dokploy` `@octokit/auth-app` (mock-only `vi.mock`
     reference in `apps/dokploy`): **10 of 207 = 4.8%** (95% CI 2.4% to 9.2%,
     tail share 0.4734, still `inconclusive`).

**Secondary exploratory synthesis (Studies 02 + 03 combined, 16 repositories,
non-confirmatory):** Reproduced by `analyze.py` (`summarize_lifecycle(L2+L3,
A2+A3)`). Assumption: this combined calculation pools Study 02 and Study 03
audit samples that have different per-study sampling fractions into a single
common true-resurrection share per rule.

| Rule | Repos | N (eff) | Verified res. (95% CI) | Combined H1 | Persistence (95% CI) | Repo-avg pers. | Combined H2 |
|---|---|---|---|---|---|---|---|
| `unused-export` | 15 | 5,035 | 6.9% (4.0% to 9.0%) | **inconclusive** | 40.1% (24.5% to 79.8%) | 63.6% | **inconclusive** |
| `unused-type` | 14 | 5,875 | 6.0% (1.8% to 7.7%) | **inconclusive** | 53.2% (40.4% to 90.9%) | 68.3% | **inconclusive** |
| `unused-file` | 16 | 1,397 | 3.9% (1.0% to 9.7%) | **inconclusive** | 51.7% (26.6% to 80.8%) | 57.7% | **inconclusive** |
| `unused-dependency` | 15 | 310 | 4.8% (2.5% to 8.3%) | **inconclusive** | 56.2% (34.4% to 78.8%) | 59.4% | **inconclusive** |

## Q3: Static lockfile dependency footprint at `T1` (deduplicated per repository)

Each repository's nearest lockfile (`pnpm-lock.yaml`, `package-lock.json`,
`yarn.lock`, or `bun.lock`) was resolved per workspace importer. Internal
`workspace:*`, `link:`, and `file:` declarations are excluded from external
exclusive counts. Exclusive package counts, measured vs unmeasured disk
coverage, and installed disk footprints (MiB) are deduplicated per repository.
No dependency was actually removed or runtime-tested; counts reflect static
lockfile reachability from Fallow's `T1` findings.

| Rule | Unused deps | Direct exclusive | Exclusive transitive pkgs (measured / unmeasured disk) | Observed installed disk (MiB) | Direct OSV | Exclusive OSV |
|---|---|---|---|---|---|---|
| `unused-dependency` (confirmatory) | 100 | 47 | 799 (195 / 604) | 113.5 | 3 | 9 |
| `unused-dev-dependency` (exploratory) | 57 | 17 | 91 (91 / 0) | 17.1 | 1 | 5 |

Per-repository breakdown for `unused-dependency`:

| Project | Unused deps | Direct excl. | Excl. pkgs (meas. / unmeas.) | Observed disk (MiB) | Direct OSV (shared declaration) | Exclusive lockfile-reachable OSV |
|---|---|---|---|---|---|---|
| `dokploy` | 33 | 5 | 18 (18 / 0) | 3.5 | 1 (`@better-auth/oauth-provider@1.6.23:GHSA-p2fr-6hmx-4528(MODERATE)`) | 0 |
| `formbricks` | 14 | 8 | 660 (56 / 604) | 13.8 | 0 | 2 (`cron-parser@4.9.0:GHSA-r9w7-75q6-r884(MODERATE)`, `elliptic@6.6.1:GHSA-848j-6mx2-7j84(LOW)` via `docker/cube-image` `@cubejs-backend/server@1.8.45`) |
| `karakeep` | 2 | 0 | 0 (0 / 0) | 0.0 | 0 | 0 |
| `linkwarden` | 14 | 9 | 42 (42 / 0) | 8.4 | 0 | 5 (`domutils@2.8.0`: 2 `HIGH`, 3 `MODERATE` via `@linkwarden/react-native-render-html@6.3.4`) |
| `openpanel` | 33 | 22 | 66 (66 / 0) | 41.1 | 2 (`@faker-js/faker@9.9.0:GHSA-qxc2-j82w-r537(HIGH)`, `semver@7.6.0:GHSA-rfgr-cjwv-66j6(MODERATE)`) | 2 (`postcss-selector-parser@6.0.10`: 2 `MODERATE` via `@tailwindcss/typography@0.5.15`) |
| `postiz-app` | 3 | 2 | 8 (8 / 0) | 41.6 | 0 | 0 |
| `sim` | 1 | 1 | 5 (5 / 0) | 5.0 | 0 | 0 |

Note on `formbricks` Q3: 606 exclusive transitive packages (604 Docker-only
plus 2 shared with other unused Formbricks declarations; the remaining unused
Formbricks declarations contribute 56 measured packages totaling 13.8 MiB) and
both exclusive OSV advisories come from `docker/cube-image/package.json`
(`@cubejs-backend/server` and `@cubejs-backend/postgres-driver`). That nested
Docker directory uses its own `package-lock.json` that root `pnpm install` does
not install (604 unmeasured packages), and `docker/cube-image/Dockerfile:62`
invokes the Cube server at runtime rather than via JS imports, making those
Docker findings a concrete instance of Fallow's ~9% `unused-dependency`
precision noise rather than removable packages.

Exploratory `unused-dev-dependency` exclusive lockfile-reachable OSV advisories:
- `openpanel` (5): `brace-expansion@1.1.18` (`GHSA-6j4f-fj2g-mc7p(HIGH)`,
  `GHSA-q2hr-2g5m-vwhr(MODERATE)`, `GHSA-qhr7-859c-m2p7(HIGH)`) and
  `minimatch@7.4.9` (`GHSA-c859-jr93-m5j4(MODERATE)`,
  `GHSA-g3hv-75wg-m249(MODERATE)`), reachable exclusively via unused
  `depcheck@1.4.7`.
- `dokploy` (1 direct shared): `@better-auth/scim@1.6.23`
  (`GHSA-j8v8-g9cx-5qf4(HIGH)`).

## Observed differences between Study 02 and Study 03

This study is observational over repository history and does not establish
causal mechanisms for why rates differed across the two 8-repository corpora.
Three descriptive differences are observable in the data:

1. **Higher observed resurrection across most Study 03 repositories:** Raw
   `unused-export` candidate rates exceeded 6% in 7 of 8 Study 03 repositories
   and raw `unused-type` exceeded 5% in 6 of 8 (endpoint spans 180.0 to 249.0
   days; 544 to 5,542 commits per repository), compared with 1.0% to 2.8%
   verified resurrection in Study 02. Audited true resurrections in Study 03
   frequently involved API contract schemas, UI primitives, and test helpers
   that gained consumers or tests after `T0`.
2. **Wide persistence spread and one large repository:** `sim` accounts for
   6,857 of 9,225 `T0` findings (74.3%) and deleted 2,135 of 2,570
   non-resurrected `unused-export` findings (16.9% persistence; `knip.jsonc`
   and `scripts/check-unused-exports.baseline.json` appear in `sim` between
   `T0` and `T1`, though causal attribution was not measured). `kaneo` had 0.6%
   `unused-export` persistence. Five repositories (`formbricks`, `karakeep`,
   `linkwarden`, `openpanel`, `postiz-app`) retained 73.7% to 97.6% of
   non-resurrected unused exports, overlapping Study 02's range.
3. **Scope of product implication:** On this 8-repository corpus, verified
   resurrection exceeded 5% for `unused-export` and `unused-type` under the
   pre-registered estimator. Without claiming a universal rate across all JS/TS
   repositories, this result fails to replicate Study 02's < 5% safety finding
   and triggers `GOVERNANCE.md`'s safeguards against auto-removal for both
   rules.

## Deviations from the pre-registration

1. **2026-12-29 (`measure.py` Q3 disk store indexing and workspace-link
   exclusion, after initial measurement run with Q1/Q2 outcomes known):**
   Initial Q3 output showed `0` disk bytes on hoisted `pnpm` repositories
   (`formbricks`, `postiz-app`, `karakeep`) and Bun's isolated `.bun/` store
   (`openpanel`), and counted internal `workspace:*` declarations as exclusive
   external packages. Added `build_bun_store_index()`, flat `node_modules`
   fallback for hoisted `pnpm`, `is_workspace_dep()` filtering, and a check for
   installed `node_modules` at each nested lockfile root. Re-ran `measure.py
   --reuse-worktrees`; Q1 and Q2 counts and verdicts were unchanged.
2. **2026-12-29 (`measure.py` display-only `t1_external_ref` em-dash
   sanitization and Unix LF CSV normalization, after outcomes known):**
   Replaced upstream `\u2014` characters inside the display-only
   `t1_external_ref` grep hint column with `-` (16 occurrences in
   `data/lifecycle.csv`, 1 in `data/resurrection_audit.csv`) to satisfy
   `scripts/check_repo.py`, and set `lineterminator="\n"` in `write_csv()` and
   `generate_audit_sample()`. Final `data/lifecycle.csv` SHA-256 is
   `5cd99aa4c402277da9e89fe53116f6f3cc2fd0ff49435e2794917672aa94d6d4`.
3. **2026-12-29 (`measure.py` and `analyze.py` post-audit fixes after
   independent GPT-6.3 Astra review, outcomes known):**
   - Fixed Yarn Berry quoted multi-descriptor splitting in `parse_yarn_lock()`
     (updating `linkwarden` from 13 to 9 direct-exclusive and 46 to 42 unique
     exclusive packages, and total installed disk from 112.8 to 113.5 MiB) and
     resolved Bun workspace-nested packages by `ws_meta.name` in
     `parse_bun_lock()`.
   - Hardened `query_osv_batch()` and `osv_get_vuln_severity()` to enforce
     batch response cardinality, handle `next_page_token` pagination, and fail
     loudly on severity fetch errors; added `measured_disk_packages` and
     `unmeasured_disk_packages` to `summarize_q3()`.
   - Surfaced `git diff` rename stderr warnings in `get_renames()` while
     keeping the pre-registered `-M` command for primary `lifecycle.csv`.
   - Corrected `kaneo` `apps/web/src/lib/format.ts` `formatDate` from
     `analysis_shift` to `true_resurrection` in `data/resurrection_audit.csv`
     (`unused-export` moved from 23/30 = 7.4% to 24/30 = 7.7%) and added
     complete `file:line` evidence anchors to all audit rows.
   - Tightened `validate_audit_rows()` to verify exact deterministic sample
     keys, `finding_id` values, non-empty evidence, and non-empty audit file.
   - Added post-hoc exploratory sensitivity analyses (Horvitz-Thompson and
     repository-stratified two-stage bootstrap, within-repo audited averages,
     unlimited `-l0` rename sensitivity, alias-export regex sensitivity,
     first-use and non-mock dependency sensitivities, and the reproducible
     16-repository combined synthesis in `analyze.py`).

## Limits

- **Pre-registration design gaps:** Mirroring Study 02, `PREREGISTRATION.md`
  did not specify a formal minimum detectable effect (MDE) or a
  multiple-comparison adjustment across the eight primary rule-by-hypothesis
  tests.
- **Dominance of one repository and stratified sampling fragility:** `sim`
  contributes 74.3% of `T0` findings and 64.4% of `unused-export` candidates
  while receiving 4 of 30 stratified audits. Under a repository-stratified
  two-stage bootstrap, `unused-export`'s 95% CI widens to 4.3% to 11.3%
  (crossing 5.0%), so `unused-export` H1 is less robust than `unused-type` H1
  (5.7% to 12.2% under both estimators).
- **Measurement approximations retained for Study 02 comparability:** Git's
  default `diff.renameLimit` missed 313 renames in `sim` and `formbricks`, and
  `export_exists_in_text()` matched 15 alias-only exports in `kaneo`. Both are
  quantified in the Sensitivity section and do not alter any primary verdict.
- **Audit calibration:** All 117 audit rows include committed `file:line`
  evidence and over 20 paired cases were spot-checked by GPT-6.3 Astra, but no
  full second independent human rater or formal inter-rater agreement score was
  computed.
- **Static endpoint measure and OSV timing:** Endpoints span 180.0 to 249.0
  days and observe static states at `T0` and `T1` only. OSV advisories reflect
  OSV.dev as queried on 2026-12-29.

## Files

- `data/projects.csv`: snapshot commits, dates, install modes, and finding counts.
- `data/lifecycle.csv`: per-finding lifecycle classification for all 9,225 `T0`
  findings (Unix LF, SHA-256 `5cd99aa4c402277da9e89fe53116f6f3cc2fd0ff49435e2794917672aa94d6d4`).
- `data/resurrection_audit.csv`: audit verdicts and `file:line` evidence for
  all 117 sampled `resurrected_candidate` rows.
- `data/dependencies_t1.csv`: per-finding Q3 importer-resolved exclusive
  package IDs, disk sizes, and direct/exclusive OSV details at `T1`.
- `data/package_disk_sizes_t1.csv`: per-repository measured disk bytes per
  exclusive `package@version` used for deduplicated repository totals.
- `results/summary.json`, `results/summary.md`: computed primary statistics,
  Q3 tables, and reproducible exploratory sensitivities.
