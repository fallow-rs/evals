# Results: dead-code lifecycle and dependency hygiene (Study 02)

Date: 2026-12-28. Pre-registration: [`PREREGISTRATION.md`](PREREGISTRATION.md),
commit `a529152399b7e89c992a03bca65165b15b4003c0`, server-timestamped release
[`prereg/02-dead-code-lifecycle`](https://github.com/fallow-rs/evals/releases/tag/prereg/02-dead-code-lifecycle).
Tool: `fallow` version `4.0.1` (`e36b983adf074a1382fb1041fa1a40068986a69d`).

## Summary

- **H1 (180-day verified resurrection rate < 5%) is `supported` for all four
  confirmatory rules** under the pre-registered repository cluster bootstrap
  (seed `20261228`), and unchanged in the installed-only sensitivity check:
  - `unused-export`: **2.8%** (95% CI 1.4% to 4.0%; raw Clopper-Pearson 2.2%
    to 4.3%; post-hoc full 35-of-35 audit: 32 of 1,136 = 2.82%, H1 unchanged)
  - `unused-type`: **1.0%** (95% CI 0.0% to 1.4%; exact Clopper-Pearson 0.6% to 1.7%)
  - `unused-file`: **1.0%** (95% CI 0.1% to 2.2%; exact Clopper-Pearson 0.5% to 1.9%)
  - `unused-dependency`: **1.9%** (95% CI 0.0% to 3.4%; exact Clopper-Pearson
    on 2 of 103 is 0.2% to 6.8%, see Limits)
- **H2 (> 50% of non-resurrected findings remain dead after 180 days) splits
  across rule kinds:**
  - `unused-export` (**71.2%**, 95% CI 51.5% to 85.4%) and `unused-dependency`
    (**81.2%**, 95% CI 64.2% to 95.5%) are **`supported`**.
  - `unused-type` (**84.1%**, 95% CI 36.2% to 96.7%) and `unused-file`
    (**53.2%**, 95% CI 21.4% to 94.4%) are **`inconclusive`** due to wide
    repository-level spread.
- **Q3 (Mechanical dependency impact at `T1`, importer-resolved and
  deduplicated per repository):**
  - Across the 8 held-out repositories, 84 `unused-dependency` findings include
    **32 direct-exclusive dependencies** (the other 52 are still used by
    another workspace in the same monorepo), removing **109 unique exclusive
    transitive packages**, **61.1 MiB** of installed exclusive disk footprint
    (across the 7 installed repos), and **2 unique OSV security advisories** on
    exclusive transitive packages (`fflate@0.7.4:GHSA-px8p-9vwx-vf98` and
    `satori@0.12.1:GHSA-wx4j-mvgx-mqwp`, pulled in exclusively via unused
    `@vercel/og@0.6.5` in `dub`). Two additional direct OSV advisories exist on
    an unused `axios@1.20.0` declaration in `hoppscotch` that remains shared by
    another workspace (`GHSA-26pv-57r2-4g6r`, `GHSA-6746-99mh-37fc`).
  - Exploratory `unused-dev-dependency` (69 findings, 31 direct-exclusive; 74%
    held-out precision, below the 80% error floor) accounts for **322 unique
    exclusive transitive packages**, **150.7 MiB**, and **9 unique OSV
    advisories** on exclusive transitive packages.
- **Governance status:** Under [`GOVERNANCE.md`](../../GOVERNANCE.md), default
  changes in agent surfaces require `supported` **plus an independent
  replication** on another corpus. This single study makes `unused-export` and
  `unused-dependency` candidates for replication, not automatic default changes.

## Corpus and snapshots

All eight `held_out` repositories in [`ledger/corpus.json`](../../ledger/corpus.json)
had a valid first-parent ancestor at least 180 days before `T1` (180.1 to 181.5
days). Seven of eight installed cleanly with `--ignore-scripts` at both `T0`
and `T1`. `immich` failed `pnpm install` at `T1` due to a `.pnpmfile.cjs`
`updateConfig` hook error under pnpm 11 and ran in paired `no_node_modules`
mode at both `T0` and `T1` per the pre-registered fallback rule.

| Project | T0 commit | T1 commit | Days | Install mode | T0 findings | T1 findings |
|---|---|---|---|---|---|---|
| `documenso` | `22ceff43e32e` | `cc491f1ec224` | 180.8 | `installed` | 1277 | 1588 |
| `plane` | `0acb32e65e8c` | `723bb178f97b` | 180.9 | `installed` | 651 | 668 |
| `immich` | `a838167f110d` | `7b27863b13d7` | 180.3 | `no_node_modules` | 188 | 147 |
| `react-hook-form` | `54198d9d807d` | `f3fd1bf4a3cb` | 181.5 | `installed` | 95 | 99 |
| `dub` | `8f4b0f535054` | `6b463b4bdd9e` | 180.5 | `installed` | 638 | 279 |
| `ghostfolio` | `fea5ee33bb51` | `9cad9e102795` | 180.3 | `installed` | 64 | 67 |
| `hoppscotch` | `feaf990af650` | `6177eae1875e` | 180.1 | `installed` | 716 | 760 |
| `uptime-kuma` | `9f3b837c8c7f` | `d35c3fafa1da` | 180.2 | `installed` | 165 | 298 |

## Primary results: Q1 (resurrection) and Q2 (persistence)

### Resurrection audit provenance

Measurement (`measure.py`) and statistical computation (`analyze.py`) are
deterministic and use zero LLM calls. The manual verification of the 58 sampled
`resurrected_candidate` rows (`data/resurrection_audit.csv`) inspected `T0` and
`T1` git checkouts and `git grep` diffs with coding-assistant assistance,
followed by independent cross-family spot-checks by GPT-6.3 Astra on borderline
rows and on the 5 unsampled `unused-export` candidates.

Audit breakdown across the 58 pre-registered sample rows:
- `unused-export`: 30 of 35 candidates sampled; 27 `true_resurrection` (90.0%),
  3 `analysis_shift` (`ghostfolio` `libs/common/src/lib/config.ts` namespace
  import filtering `PROPERTY_` keys; `immich` SvelteKit `$lib` to `#lib`
  subpath import migration). Sensitivity: direct inspection of the 5 unsampled
  `unused-export` candidates found new consumers for all 5, giving a complete
  audit count of 32 of 1,136 (2.82%), which matches the pre-registered sample
  estimate (2.77%, H1 still `supported`).
- `unused-type`: all 14 candidates audited; 14 `true_resurrection` (100.0%).
- `unused-file`: all 12 candidates audited; 9 `true_resurrection` (75.0%), 3
  `analysis_shift` (`hoppscotch` `layouts/default.vue` and its child
  `ui-extension.service.ts` gaining a static test import; `immich`
  `hash-file.ts` already loaded via `new Worker(new URL(...))` at `T0`).
- `unused-dependency`: all 2 candidates audited; 2 `true_resurrection` (100.0%).

### All 8 repositories (primary)

| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | Repo-avg ver. res. | H1 (<5%) | Persistence (95% CI) | Repo-avg pers. | H2 (>50%) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `unused-export` | 7 | 1136 | 784 | 317 | 110 | 35 (3.1%) | 2.8% (1.4% to 4.0%) | 5.0% | **supported** | 71.2% (51.5% to 85.4%) | 67.1% | **supported** |
| `unused-type` | 6 | 1363 | 1134 | 215 | 95 | 14 (1.0%) | 1.0% (0.0% to 1.4%) | 0.5% | **supported** | 84.1% (36.2% to 96.7%) | 68.3% | **inconclusive** |
| `unused-file` | 8 | 912 | 479 | 421 | 75 | 12 (1.3%) | 1.0% (0.1% to 2.2%) | 1.0% | **supported** | 53.2% (21.4% to 94.4%) | 63.0% | **inconclusive** |
| `unused-dependency` | 7 | 103 | 82 | 19 | 0 | 2 (1.9%) | 1.9% (0.0% to 3.4%) | 1.0% | **supported** | 81.2% (64.2% to 95.5%) | 72.7% | **supported** |

Exact Clopper-Pearson 95% reference intervals on pooled integer counts:
- `unused-export`: raw resurrection 2.2% to 4.3%; persistence 68.4% to 73.9%
  (verified count is extrapolated from 30/35 sample, so exact binomial CI is
  omitted for the sample estimate; on the post-hoc 32/1,136 full audit it is
  1.9% to 4.0%).
- `unused-type`: raw and verified resurrection 0.6% to 1.7%; persistence 82.0% to 86.0%.
- `unused-file`: raw resurrection 0.7% to 2.3%; verified resurrection 0.5% to 1.9%; persistence 49.9% to 56.5%.
- `unused-dependency`: raw and verified resurrection 0.2% to 6.8%; persistence 72.2% to 88.3%.

### Sensitivity: 7 installed repositories only (excluding `immich`)

| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | H1 (<5%) | Persistence (95% CI) | H2 (>50%) |
|---|---|---|---|---|---|---|---|---|---|---|
| `unused-export` | 6 | 1027 | 732 | 264 | 110 | 31 (3.0%) | 2.8% (1.1% to 4.2%) | **supported** | 73.5% (52.1% to 88.3%) | **supported** |
| `unused-type` | 5 | 1303 | 1104 | 185 | 95 | 14 (1.1%) | 1.1% (0.0% to 1.4%) | **supported** | 85.6% (33.5% to 98.4%) | **inconclusive** |
| `unused-file` | 7 | 898 | 473 | 414 | 75 | 11 (1.2%) | 1.0% (0.1% to 2.3%) | **supported** | 53.3% (21.3% to 95.0%) | **inconclusive** |
| `unused-dependency` | 6 | 98 | 77 | 19 | 0 | 2 (2.0%) | 2.0% (0.0% to 3.5%) | **supported** | 80.2% (60.8% to 94.4%) | **supported** |

### Per-repository persistence and raw resurrection rates

| Project | `unused-export` pers. (res.) | `unused-type` pers. (res.) | `unused-file` pers. (res.) | `unused-dependency` pers. (res.) |
|---|---|---|---|---|
| `documenso` | 87.8% (3.7%) | 97.7% (1.2%) | 35.9% (5.9%) | 70.4% (3.6%) |
| `dub` | 47.2% (2.1%) | 37.9% (0.0%) | 9.8% (1.3%) | 88.5% (3.7%) |
| `ghostfolio` | 66.7% (25.0%) | 100.0% (0.0%) | 92.3% (0.0%) | n/a |
| `hoppscotch` | 91.7% (4.5%) | 100.0% (2.0%) | 100.0% (0.9%) | 100.0% (0.0%) |
| `immich` | 49.5% (3.7%) | 50.0% (0.0%) | 46.2% (7.1%) | 100.0% (0.0%) |
| `plane` | 52.7% (0.0%) | 23.9% (0.0%) | 24.0% (0.8%) | 50.0% (0.0%) |
| `react-hook-form` | n/a | n/a | 100.0% (0.0%) | 100.0% (0.0%) |
| `uptime-kuma` | 74.4% (0.0%) | n/a | 95.5% (0.0%) | 0.0% (0.0%) |

Note: `ghostfolio`'s 25.0% raw `unused-export` rate reflects 3 candidates out of
12 total findings, 2 of which were `analysis_shift` (only 1 of 12 = 8.3% was a
true resurrection).

## Q3: Mechanical dependency impact at `T1` (deduplicated per repository)

Each repository's lockfile (`pnpm-lock.yaml` importers and snapshots, or
`package-lock.json` v2/v3 package paths, including nested workspace lockfiles)
was resolved per workspace importer. A dependency counts as **direct exclusive**
only if no other workspace in the same lockfile uses that package version;
exclusive transitive package counts and disk sizes (MiB) are deduplicated per
repository.

| Rule | Unused deps | Direct exclusive | Exclusive transitive pkgs | Exclusive disk (MiB) | Direct OSV | Exclusive OSV |
|---|---|---|---|---|---|---|
| `unused-dependency` (confirmatory) | 84 | 32 | 109 | 61.1 | 2 | 2 |
| `unused-dev-dependency` (exploratory) | 69 | 31 | 322 | 150.7 | 0 | 9 |

Per-repository breakdown for `unused-dependency`:

| Project | Unused deps | Direct excl. | Excl. pkgs | Excl. disk (MiB) | Direct OSV (declaration) | Exclusive transitive OSV (removable) |
|---|---|---|---|---|---|---|
| `documenso` | 19 | 3 | 12 | 22.5 | 0 | 0 |
| `dub` | 25 | 15 | 63 | 30.0 | 0 | 2 (`fflate@0.7.4:GHSA-px8p-9vwx-vf98(MODERATE)`, `satori@0.12.1:GHSA-wx4j-mvgx-mqwp(MODERATE)` via `@vercel/og@0.6.5`) |
| `hoppscotch` | 26 | 9 | 27 | 5.9 | 2 (`axios@1.20.0:GHSA-26pv-57r2-4g6r(MODERATE)`, `GHSA-6746-99mh-37fc(HIGH)`, shared with another workspace) | 0 |
| `immich` | 5 | 2 | 3 | n/a (`no_node_modules`) | 0 | 0 |
| `plane` | 7 | 3 | 4 | 2.7 | 0 | 0 |
| `react-hook-form` | 2 | 0 | 0 | 0.0 | 0 | 0 |

Exploratory `unused-dev-dependency` exclusive transitive OSV advisories:
- `ghostfolio` (3): `cross-spawn@6.0.6` (`GHSA-ghv9-86vm-4v8m(CRITICAL)`,
  `GHSA-m6qr-m48x-3xhh(HIGH)`, `GHSA-w3gc-668g-rf8f(HIGH)`).
- `hoppscotch` (2): `diff@7.0.0` (`GHSA-73rr-hh4g-fpgx(LOW)`),
  `esbuild@0.17.19` (`GHSA-67mh-4wv8-2f99(MODERATE)`).
- `plane` (4): `minimatch@11.0.6` (`GHSA-3924-r96c-gp9w(LOW)`,
  `GHSA-c859-jr93-m5j4(MODERATE)`, `GHSA-cf2h-pxjq-68xw(HIGH)`,
  `GHSA-hqmv-qgp3-jx75(MODERATE)`, pulled in exclusively via `react-doctor@0.9.22`,
  91.9 MiB across 139 exclusive packages).

## Interpretation and governance implications

1. **What gets resurrected:** Verified resurrections cluster around UI
   primitive libraries scaffolded ahead of use (for example Radix/shadcn
   primitives in `documenso/packages/ui/primitives/`), tRPC/Zod request and
   response schemas defined before a client or e2e test consumes them, and
   helpers later imported by new unit tests or sibling handlers. Across all
   four rules, 180-day verified resurrection stays at 1.0% to 2.8%.
2. **Persistence differs sharply between files and exports/dependencies:**
   Developers delete obsolete files during major refactors (`dub` deleted 277
   of 311 dead files; `plane` deleted 92 of 121), whereas orphaned exports
   inside live files (71.2%) and unused `package.json` dependencies (81.2%)
   mostly remain after 180 days.
3. **Monorepo sharing moderates Q3 disk savings:** Of 84 unused production
   dependency declarations, 52 were still used by another workspace in the same
   monorepo (0 exclusive lockfile packages removed), while the 32 exclusive
   declarations accounted for 109 unique transitive packages, 61.1 MiB, and 2
   removable transitive OSV advisories.
4. **Governance status:** Study 02 satisfies H1 and H2 for `unused-export` and
   `unused-dependency` on this first 8-repository corpus. Under
   [`GOVERNANCE.md`](../../GOVERNANCE.md), one independent replication on a
   separate corpus is still required before changing agent-surface defaults.

## Deviations from the pre-registration

1. **2026-12-28 (`measure.py` worktree path resolution, outcomes unknown):**
   Fixed relative `--work-dir` handling with `os.path.abspath(args.work_dir)`.
2. **2026-12-28 (`measure.py` binary resolution and pinned version check,
   outcomes unknown):** Bypassed `mise` shims via `resolve_bin()` so repository
   `.nvmrc` and `mise.toml` files cannot override the pinned Fallow binary
   (`plane` initially ran Fallow 3.59.1; `immich` aborted on untrusted
   `mise.toml`), and enforced `version == "4.0.1"` and `protocol_version == 1`.
   Re-ran all 8 repositories cleanly from scratch.
3. **2026-12-28 (`measure.py` path sanitization, after initial pre-audit run):**
   Replaced local `work_dir` paths in `projects.csv`'s `install_note` column
   with `<work_dir>`.
4. **2026-12-28 (`measure.py` and `analyze.py` Q3 lockfile, disk, and OSV fixes,
   after independent audit by GPT-6.3 Astra):** Rewrote Q3 measurement to parse
   `pnpm-lock.yaml` importers and nested lockfiles, stopped re-adding shared
   workspace dependencies into exclusive sets, measured `.pnpm` store
   directories in MiB, deduplicated exclusive package footprints per repository
   in `analyze.py`, fetched OSV severities and exact affected transitive
   package IDs, and failed loudly on OSV errors. Outcomes for Q1 and Q2 were
   already known when Q3 was fixed; Q1 and Q2 raw counts did not change.
5. **2026-12-28 (`analyze.py` bootstrap seed and audit validation, after
   independent audit):** Restored the pre-registered fixed bootstrap seed
   `20261228` (replacing hashed per-metric seeds; interval endpoints shifted by
   at most 1.2 percentage points and no verdict changed), omitted Clopper-Pearson
   CI on non-integer extrapolated counts, added strict audit CSV validation,
   and added `repo_avg_verified_resurrection` and `raw_resurrection_cp95`.
   Note: the two-stage bootstrap for sampled audits was already present in
   `analyze.py` at the `prereg/02-dead-code-lifecycle` tag, though it was not
   explicitly described in `PREREGISTRATION.md`.

## Limits

- **Small cluster count (`M <= 8` repositories):** Repository cluster bootstrap
  on 7 repositories can underestimate upper tail bounds when individual
  repository rates are small and discrete. For `unused-dependency` (2 verified
  resurrections of 103 across 7 repositories, max repo rate 3.7%), the
  pre-registered cluster bootstrap 95% CI is 0.0% to 3.4% (`supported`),
  whereas the exact Clopper-Pearson interval on 2 of 103 is 0.2% to 6.8%
  (crosses 5%). Treat `unused-dependency` H1 as a low observed rate on a
  moderate sample rather than high-precision proof.
- **Static endpoint measure only:** Study 02 measures 180-day static
  resurrection and persistence between `T0` and `T1`. It does not measure
  dynamic runtime safety (for example reflection or string-constructed imports
  that remain invisible to static analysis at both commits), nor does it
  observe symbols resurrected and deleted again strictly between `T0` and `T1`.
- **Q3 precision and OSV timing:** Roughly 9% of `unused-dependency` findings
  and 26% of `unused-dev-dependency` findings are noise according to Fallow's
  precision ledger. OSV advisories reflect OSV.dev as queried on 2026-12-28.

## Files

- `data/projects.csv`: snapshot commits, dates, install modes, and finding counts.
- `data/lifecycle.csv`: per-finding 180-day lifecycle classification for all
  3,794 `T0` findings.
- `data/resurrection_audit.csv`: audit verdicts and file:line evidence for all
  58 sampled `resurrected_candidate` rows.
- `data/dependencies_t1.csv`: per-finding Q3 importer-resolved exclusive
  package IDs, disk sizes, and direct/exclusive OSV details at `T1`.
- `data/package_disk_sizes_t1.csv`: per-repository measured disk bytes per
  exclusive `package@version` used for deduplicated repository totals.
- `results/summary.json`, `results/summary.md`: computed statistics and tables.
