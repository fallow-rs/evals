# Pre-registration: agent legibility study, phase 1

Date: 2026-10-13. This file is committed before any metric is computed on
task data. Changes after that commit go to a "Deviations" section in
`RESULTS.md`, with a reason.

## Question

Do structural facts that Fallow measures at a task's base commit predict
lower agent solve rates, after a control for patch size and repository?
Do the human complexity metrics add the same, more, or less?

## Data

Primary set:
- Tasks: Multi-SWE-bench, TypeScript and JavaScript splits
  (Hugging Face `ByteDance-Seed/Multi-SWE-bench`, `ts/` and `js/` JSONL).
- Runs: every run under `evaluation/typescript/verified/` and
  `evaluation/javascript/verified/` in `github.com/multi-swe-bench/experiments`
  that has `results/results.json`.

Check set:
- Tasks: SWE-bench-Live MultiLang, `js` and `ts` splits
  (Hugging Face `SWE-bench-Live/MultiLang`).
- Runs: the JS and TS submissions in the SWE-bench-Live submission
  repository that publish per-instance results.

The study stores derived data only. It links gold patches and does not copy
them.

## Outcome

For task `t`: `k_t` = the number of runs that list `t` as resolved.
`n_t` = the number of runs in the set (a run that does not list `t`
counts as not resolved). Solve rate = `k_t / n_t`.

## Predictors

All predictors come from one pinned Fallow release build (main at the build
commit, recorded in `RESULTS.md`). Fallow runs at the base commit, with no
patch applied, with default config (a repository config is used if present).
"Gold files" = the non-test files that the gold fix patch changes and that
exist at the base commit.

Fallow predictors (H1):
1. `clone_siblings`: from `fallow dupes`, the clone groups that have an
   instance in a gold file. Count the instances of these groups that are
   not in a gold file.
2. `hidden_coupling`: from `fallow health --hotspots`, with the clock set to
   the base commit time and a history window of 1 year. Count the change
   coupling pairs (pairs with co-change and no static edge) that contain a
   gold file.
3. `dead_code`: from `fallow dead-code`, the count of findings located in
   gold files (unused file, exports, types, members).
4. `search_gap`: for each export of a gold file, take the consumer files
   that Fallow resolves. An edge is "hidden" when the consumer file does not
   contain the search term as a whole word. The search term is the export
   name. For a default export it is the file stem (the parent directory name
   for an `index` file). Predictor = the count of hidden edges.

Human predictors (H2):
5. `cyclomatic`: the maximum cyclomatic complexity over gold functions.
6. `cognitive`: the maximum cognitive complexity over gold functions.
"Gold functions" = functions in gold files whose line span overlaps a
pre-image line that the gold patch changes (for a pure insertion, the line
before the insertion). With no gold function, the value is 1 (cyclomatic)
and 0 (cognitive).

Transform: `log1p` on all counts and on both complexity values, then a
z-score over the analysis sample. Effects are odds ratios per standard
deviation.

## Controls

- `log1p(files_changed)`: non-test files in the gold fix patch.
- `log1p(lines_changed)`: added plus deleted lines in the gold fix patch.
- Repository fixed effects.

## Model

Primary: binomial GLM with logit link on `(k_t, n_t - k_t)`, scale from
the Pearson chi-square (quasi-binomial), with repository fixed effects.

- Control model M0: controls only.
- Primary tests: M0 plus one predictor at a time (6 models). The test is
  the Wald test of that coefficient.
- Joint model M1: M0 plus all 6 predictors. A likelihood-ratio style
  F test reports each block (Fallow 1-4, human 5-6) against the model
  without that block.

Sensitivity: a beta-binomial model with the same terms, fit by maximum
likelihood. The report also gives a plain table of solve rate by predictor
quartile (pooled and averaged over repositories).

Repositories where every task has the same outcome (all `k_t = 0` or all
`k_t = n_t`) carry no information under fixed effects. They are excluded from
the model and listed in the report.

## Hypotheses

- H1a: `clone_siblings` has an odds ratio below 1 after the controls.
- H1b: `hidden_coupling` has an odds ratio below 1 after the controls.
- H1c (exploratory direction, same test): `dead_code` and `search_gap`
  have odds ratios below 1.
- H2: `cyclomatic` and `cognitive` add little after the controls.

## Multiple comparisons

Holm correction over the 6 primary tests at family alpha 0.05, two-sided.
The quartile table and the beta-binomial fit are descriptive and get no
correction.

## Decision rules and null results

For each H1 predictor:
- Supported: Holm-adjusted p below 0.05 and odds ratio below 1.
- Contradicted: Holm-adjusted p below 0.05 and odds ratio above 1.
- Informative null: not significant, and the 95% interval of the odds ratio
  per SD is inside [0.80, 1.25].
- Inconclusive: not significant, and the interval goes outside that range.

H2 (each metric):
- Supported ("adds little"): the 90% interval of the odds ratio per SD is
  inside [0.80, 1.25] (equivalence test at 0.05).
- Rejected: Holm-adjusted p below 0.05.
- Inconclusive: otherwise.

Check set: the same models and rules, no new hypotheses. A replication is the
same sign and one-sided p below 0.05 for that predictor.

## Exclusions

A task is excluded when the base commit cannot be checked out, the gold patch
has no non-test file that exists at the base commit, or a Fallow command
fails. The report lists the count and the reason per repository.

## Budget rule

If the full corpus is too slow, the study runs all tasks of 3 repositories
first and reports a partial result with the same model.
