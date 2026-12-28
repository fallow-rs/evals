# Publication notes: Study 01

Date: 2026-12-28.

Study 01 (`PREREGISTRATION.md`, `RESULTS.md`, `data/`, `results/`, and
`scripts/`) is published frozen as committed on 2026-10-13. Nothing in those
files was edited for publication. These notes record publication context and
all findings from the pre-publication independent audit.

## Publication context

- **Local timestamps only:** Commits `7e6b902` (pre-registration), `4132968`
  (tasks and scripts), and `0e09246` (metrics and results) carry GPG signatures
  with local timestamps from 2026-10-13. No third-party server recorded the
  pre-registration time before the run. Starting with Study 02, every
  pre-registration is pushed and tagged as a GitHub release before any
  confirmatory run.
- **Agent generation and Fallow version:** The primary outcome combines 37
  Multi-SWE-bench runs (mostly early 2025 models across 4 frameworks). The
  predictors were computed with Fallow 3.33.1 (`56e499435c03`).
- **Config wording (`PREREGISTRATION.md` vs `RESULTS.md`):** `scripts/measure.py`
  invokes `fallow` without `--config` or `--no-config`, so Fallow uses its
  default config discovery (a repository config if present, otherwise built-in
  defaults). None of the measured historical base commits contained a Fallow
  config file, which is what `RESULTS.md` meant by "without project config".
- **Environment and reproduction notes:**
  - `requirements.txt` pins the Python 3.10 environment that produced
    `results/*.json`.
  - `scripts/clone_check.sh` uses BSD `date -j -v-400d` (macOS syntax) and
    reads an uncommitted `work/check_repos.csv` file.
  - `scripts/analyze.py` loads raw per-instance caches from `work/cache/`,
    which are not committed. The repository verification command
    `python scripts/check_repo.py --reproduce` feeds the committed
    `data/metrics_primary.csv` and `data/metrics_check.csv` tables into
    `analyze.py` and reproduces all primary and check-set model estimates.

## Pre-publication independent audit

Before publishing, an independent audit verified `scripts/analyze.py`,
`scripts/measure.py`, `scripts/prepare_tasks.py`, `PREREGISTRATION.md`,
`RESULTS.md`, and the committed CSV and JSON files.

**Numerical verification:** Independent recomputation from
`data/metrics_primary.csv` and `data/metrics_check.csv` reproduced all GLM
transforms, sample SDs, fixed effects, Pearson dispersion, Wald tests and
intervals, Holm adjustments, M1 block F tests, beta-binomial fits, and reported
tables. **No statistical verdict changed.**

The audit identified the following discrepancies, recorded here rather than
silently patched:

### High

1. **Check-set repository count and unregistered singleton exclusion**
   (`RESULTS.md`, `PREREGISTRATION.md`, `scripts/analyze.py`):
   - `data/tasks_check.csv` contains 110 unique repositories, not 130 as stated
     in `RESULTS.md`.
   - Of the 100 skipped check-set tasks, 55 belong to repositories with all
     zero or all perfect outcomes (`k = 0` or `k = n`), and 45 belong to
     single-task repositories with mixed outcomes (`0 < k < n`).
   - `scripts/analyze.py` excludes repositories with fewer than 2 tasks
     (`c < 2`), which is statistically defensible for within-repository slopes
     under fixed effects but was not listed in `PREREGISTRATION.md`. Because
     those 45 singletons were not measured, their impact on check-set predictor
     SDs, equivalence intervals, descriptive bins, and beta-binomial fits is
     unknown (M0 coefficients and Pearson dispersion are unaffected under fixed
     effects).
2. **Interpretation wording in `RESULTS.md`:**
   - H2 rejection is mathematically sound, but the summary statement that the
     human complexity metrics "add more than the Fallow metrics" does not
     follow from the block tests: in M1, the Fallow block drops 4.4% of M0
     deviance (4 df) versus 3.6% for the human block (2 df), and no direct
     block-versus-block comparison was run.
   - `RESULTS.md` describes the check set as showing "no effect", whereas every
     check-set verdict is formally `inconclusive` (low power, wide intervals).

### Medium

3. **One-sided same-sign replication p-values not computed in `analyze.py`**
   (`PREREGISTRATION.md` vs `scripts/analyze.py`):
   - `PREREGISTRATION.md` defines replication on the check set as same sign and
     one-sided p < 0.05. `analyze.py` reports two-sided p-values only.
   - Recalculated one-sided same-sign p-values on the check set are:
     `clone_siblings` 0.440, `hidden_coupling` 0.650, `dead_code` 0.524,
     `search_gap` 0.308, `cyclomatic` 0.295, `cognitive` 0.426. None
     replicates.
4. **Measurement edge cases in `scripts/measure.py`:**
   - Default-export search term uses `os.path.basename(path).split(".")[0]`, so
     a dotted filename such as `foo.bar.ts` becomes `foo` instead of `foo.bar`.
   - `search_gap` iterates over `referenced_by` entries from Fallow's trace
     output, which have reference-site granularity and can count the same
     consumer file more than once per export; unreadable consumer files default
     to empty text and count as hidden.
   - `dead_code` sums `unused_files`, `unused_exports`, `unused_types`,
     `unused_enum_members`, and `unused_class_members`, omitting
     `unused_store_members`.
   - `cyclomatic` and `cognitive` read `fallow health --complexity` findings
     overlapping changed lines, which can include synthetic `<template>` and
     `<component>` rollup entries in addition to functions.
5. **Diff parsing details in `scripts/prepare_tasks.py`:**
   - `lines_changed` sums added and deleted lines across non-test files only,
     whereas `PREREGISTRATION.md` states the non-test restriction explicitly
     only for `files_changed`.
   - Diff lines starting with `--- ` or `+++ ` inside a hunk are skipped as
     file headers.
   - A zero-context pure insertion hunk (`@@ -10,0 +11,1 @@`) maps to line 9
     (`old_no - 1`) instead of line 10.

### Low

6. **Minor count and implementation notes:**
   - `RESULTS.md` notes 226 tasks solved at least once in the full 580-task
     primary set; 225 of those are in the 578-task analysis sample
     (`iamkun__dayjs-857` had `k = 2` and was excluded as `no_gold_file`).
   - In `verdict_h2`, equivalence support takes precedence if both equivalence
     and Holm-adjusted significance hold; no predictor fell in the overlap.
   - The beta-binomial sensitivity fit runs on the 6 single-predictor models
     only, not on the joint model M1.
