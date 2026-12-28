# Results: agent legibility study, phase 1

Date: 2026-10-13. Pre-registration: `PREREGISTRATION.md`, commit `7e6b902`.
Fallow: release build of `fallow-rs/fallow` main at
`56e499435c0356dea601ddaa86857c049b4e12fe` (version 3.33.1).

## Summary

- Patch size is the strongest predictor. Each log unit of gold lines changed
  gives an odds ratio (OR) of 0.57 (95% CI 0.46 to 0.71) on the solve rate.
- No Fallow predictor meets the pre-registered bar for H1.
  - `clone_siblings` points in the predicted direction: OR 0.75 per SD
    (0.58 to 0.96), raw p 0.025, Holm p 0.076. The verdict is
    "inconclusive". The check set does not replicate it (OR 0.98).
  - `hidden_coupling` (OR 0.91) and `dead_code` (OR 0.84) are inconclusive.
  - `search_gap` goes against H1: OR 1.31 (1.10 to 1.56), Holm p 0.011.
    A spot check shows that the measure counts mostly `export *` barrels and
    namespace imports. It is a weak proxy for "grep does not find the user".
- H2 is rejected. The human metrics add more than the Fallow metrics:
  cyclomatic OR 0.72 (0.60 to 0.87), cognitive OR 0.71 (0.59 to 0.85),
  both Holm p below 0.01. The beta-binomial fit agrees.
- The check set (SWE-bench-Live, 5 runs, 119 informative tasks) shows no
  effect for any predictor, and not for patch size either. It has low power.

## Data

Primary set: Multi-SWE-bench TS (224 tasks, 3 repos) and JS (356 tasks,
6 repos). Runs: 37 TS runs and 37 JS runs from
`multi-swe-bench/experiments` (`evaluation/{typescript,javascript}/verified`).
One JS run lists 334 of the 356 tasks. Per the pre-registration, a task that
a run does not list counts as not resolved. Pooled solve rate: 0.046. 61% of
the tasks have no solve in 37 runs.

| repo | tasks | tasks solved at least once | pooled solve rate |
|---|---|---|---|
| sveltejs/svelte | 272 | 77 | 0.024 |
| mui/material-ui | 174 | 75 | 0.056 |
| iamkun/dayjs | 56 | 35 | 0.099 |
| vuejs/core | 48 | 30 | 0.048 |
| anuraghazra/github-readme-stats | 19 | 3 | 0.017 |
| axios/axios | 4 | 1 | 0.068 |
| expressjs/express | 4 | 4 | 0.358 |
| darkreader/darkreader | 2 | 1 | 0.176 |
| Kong/insomnia | 1 | 0 | 0.000 |

Resolved tasks per run: minimum 0, median 10, maximum 61.
`data/runs_primary.csv` gives the count per run and repo.

Check set: SWE-bench-Live MultiLang `js` (108 tasks) and `ts` (111 tasks) in
130 repos. Runs: the 5 `js_ts` submissions in `SWE-bench-Live/submission`
(ami-agent Claude Opus 4.6, slingshot Claude 4.5, slingshot GPT-5.5 twice,
slingshot GPT-5.6). Resolved per run: 23 to 79 of 108 (js), 28 to 70 of 111
(ts). Pooled solve rate: 0.454. `data/runs_check.csv` gives the counts.

Measurement: Fallow ran at every base commit with no patch, default config,
and no installed `node_modules`. Change coupling used the commit time of the base
commit as the clock and a 1-year window. History before the base commit:
median 1107 commits analyzed (primary), 583 (check).

Exclusions:
- Primary: 1 task (`iamkun__dayjs-857`) has no gold non-test file at the
  base commit. `Kong/insomnia` (1 task) is uninformative under fixed
  effects. Analysis sample: 578 tasks in 8 repos. No Fallow command failed.
- Check: 100 tasks are in repos with 1 task or with the same outcome on every
  task. The pre-registered rule removes these repos, so they were not
  measured. Analysis sample: 119 tasks in 32 repos.

## Primary set

Tasks: 580. Status: {'ok': 579, 'no_gold_file': 1}. Analysis sample: 578 tasks in 8 repos (anuraghazra/github-readme-stats, axios/axios, darkreader/darkreader, expressjs/express, iamkun/dayjs, mui/material-ui, sveltejs/svelte, vuejs/core). Runs per task: [37].
Repos excluded as uninformative: Kong/insomnia.

Control model M0 (dispersion 5.72):

| control (log1p) | OR per unit | 95% CI | p |
|---|---|---|---|
| files_changed | 0.76 | 0.45 to 1.28 | 0.303 |
| lines_changed | 0.57 | 0.46 to 0.71 | 3.67e-07 |

Primary tests (M0 plus one predictor, OR per SD of log1p):

| predictor | tasks > 0 | OR | 95% CI | 90% CI | p | Holm p | verdict |
|---|---|---|---|---|---|---|---|
| clone_siblings | 238 | 0.75 | 0.58 to 0.96 | 0.61 to 0.93 | 0.0254 | 0.0761 | inconclusive |
| hidden_coupling | 174 | 0.91 | 0.70 to 1.18 | 0.73 to 1.13 | 0.478 | 0.478 | inconclusive |
| dead_code | 149 | 0.84 | 0.64 to 1.11 | 0.67 to 1.06 | 0.218 | 0.436 | inconclusive |
| search_gap | 302 | 1.31 | 1.10 to 1.56 | 1.13 to 1.51 | 0.00278 | 0.0111 | contradicted |
| cyclomatic | 578 | 0.72 | 0.60 to 0.87 | 0.62 to 0.85 | 0.000618 | 0.00309 | rejected |
| cognitive | 537 | 0.71 | 0.59 to 0.85 | 0.61 to 0.82 | 0.000148 | 0.000886 | rejected |

Joint model M1 (all predictors):

| predictor | OR | 95% CI | p |
|---|---|---|---|
| clone_siblings | 0.79 | 0.62 to 1.02 | 0.0706 |
| hidden_coupling | 0.94 | 0.74 to 1.21 | 0.656 |
| dead_code | 0.84 | 0.65 to 1.09 | 0.185 |
| search_gap | 1.32 | 1.12 to 1.56 | 0.000956 |
| cyclomatic | 1.24 | 0.64 to 2.41 | 0.531 |
| cognitive | 0.58 | 0.30 to 1.13 | 0.108 |

Block tests in M1:

| block | F | df | p | deviance drop (% of M0) |
|---|---|---|---|---|
| fallow | 4.19 | 4, 562 | 0.00237 | 4.4 |
| human | 6.99 | 2, 562 | 0.000999 | 3.6 |

Beta-binomial sensitivity (M0 plus one predictor):

| predictor | OR | 95% CI | p | converged | precision |
|---|---|---|---|---|---|
| clone_siblings | 0.85 | 0.70 to 1.03 | 0.107 | True | 6.7 |
| hidden_coupling | 0.84 | 0.68 to 1.04 | 0.108 | True | 6.7 |
| dead_code | 0.82 | 0.66 to 1.03 | 0.0847 | True | 6.7 |
| search_gap | 1.15 | 0.98 to 1.35 | 0.0789 | True | 6.8 |
| cyclomatic | 0.79 | 0.68 to 0.93 | 0.00394 | True | 6.8 |
| cognitive | 0.77 | 0.66 to 0.90 | 0.000797 | True | 6.8 |

Solve rate by quartile (bins merge where values tie):

| variable | bin (raw value) | tasks | pooled rate | repo-average rate |
|---|---|---|---|---|
| clone_siblings | 0 to 3 | 444 | 0.054 | 0.107 |
| clone_siblings | 4 to 149 | 134 | 0.018 | 0.083 |
| hidden_coupling | 0 to 1 | 476 | 0.052 | 0.105 |
| hidden_coupling | 2 to 17 | 102 | 0.017 | 0.020 |
| dead_code | 0 to 1 | 478 | 0.053 | 0.111 |
| dead_code | 2 to 30 | 100 | 0.013 | 0.008 |
| search_gap | 0 to 1 | 361 | 0.045 | 0.104 |
| search_gap | 2 to 6 | 76 | 0.025 | 0.030 |
| search_gap | 7 to 577 | 141 | 0.059 | 0.059 |
| cyclomatic | 1 to 6 | 167 | 0.088 | 0.162 |
| cyclomatic | 7 to 13 | 129 | 0.033 | 0.078 |
| cyclomatic | 14 to 30 | 140 | 0.034 | 0.037 |
| cyclomatic | 31 to 195 | 142 | 0.020 | 0.021 |
| cognitive | 0 to 6 | 155 | 0.089 | 0.161 |
| cognitive | 7 to 16 | 136 | 0.042 | 0.083 |
| cognitive | 17 to 45 | 142 | 0.032 | 0.022 |
| cognitive | 46 to 388 | 145 | 0.017 | 0.026 |
| files_changed | 1 to 2 | 321 | 0.069 | 0.116 |
| files_changed | 3 to 4 | 113 | 0.025 | 0.026 |
| files_changed | 5 to 291 | 144 | 0.011 | 0.010 |
| lines_changed | 1 to 10 | 157 | 0.102 | 0.181 |
| lines_changed | 11 to 25 | 133 | 0.045 | 0.045 |
| lines_changed | 26 to 75 | 143 | 0.022 | 0.015 |
| lines_changed | 76 to 7811 | 145 | 0.009 | 0.009 |

Exploratory, not pre-registered. Per-repo fits (repos with 40 or more tasks), OR per within-repo SD (95% CI):

| repo | tasks | rate | clone_siblings | hidden_coupling | dead_code | search_gap | cyclomatic | cognitive |
|---|---|---|---|---|---|---|---|---|
| sveltejs/svelte | 272 | 0.024 | 0.80 (0.55 to 1.17) | 0.97 (0.73 to 1.30) | 1.02 (0.77 to 1.34) | 1.07 (0.74 to 1.53) | 0.69 (0.55 to 0.87) | 0.68 (0.55 to 0.85) |
| mui/material-ui | 174 | 0.056 | 0.72 (0.49 to 1.05) | 0.86 (0.53 to 1.39) | 0.84 (0.45 to 1.56) | 1.43 (0.96 to 2.14) | 0.83 (0.64 to 1.08) | 0.83 (0.64 to 1.07) |
| iamkun/dayjs | 55 | 0.100 | 0.85 (0.55 to 1.33) | 0.56 (0.17 to 1.88) | 0.57 (0.28 to 1.19) | 1.50 (1.05 to 2.13) | 1.01 (0.64 to 1.58) | 1.01 (0.64 to 1.57) |
| vuejs/core | 48 | 0.048 | 0.94 (0.47 to 1.88) | 0.77 (0.27 to 2.23) | 0.75 (0.31 to 1.82) | 1.53 (0.96 to 2.42) | 0.54 (0.36 to 0.82) | 0.59 (0.42 to 0.83) |

Exploratory. Leave one repo out (pooled model without that repo):

| left out | clone_siblings | hidden_coupling | dead_code | search_gap | cyclomatic | cognitive |
|---|---|---|---|---|---|---|
| sveltejs/svelte | 0.79 (0.56 to 1.10) | 0.90 (0.59 to 1.37) | 0.66 (0.41 to 1.07) | 1.37 (1.11 to 1.68) | 0.79 (0.61 to 1.03) | 0.77 (0.60 to 1.01) |
| mui/material-ui | 0.81 (0.53 to 1.24) | 0.99 (0.72 to 1.35) | 0.85 (0.64 to 1.15) | 1.31 (1.08 to 1.58) | 0.72 (0.57 to 0.91) | 0.71 (0.57 to 0.89) |
| iamkun/dayjs | 0.74 (0.58 to 0.95) | 0.93 (0.72 to 1.20) | 0.94 (0.71 to 1.24) | 1.27 (0.99 to 1.62) | 0.68 (0.57 to 0.83) | 0.67 (0.56 to 0.80) |
| vuejs/core | 0.75 (0.58 to 0.97) | 0.91 (0.69 to 1.19) | 0.85 (0.64 to 1.12) | 1.30 (1.07 to 1.57) | 0.75 (0.62 to 0.91) | 0.73 (0.61 to 0.89) |

Exploratory. Search-gap variants: search_edges 1.04 (0.85 to 1.27) p 0.734; search_frac 1.30 (1.13 to 1.50) p 0.000318; search_gap_adjusted_for_edges 1.69 (1.30 to 2.21) p 0.000116.

Spearman correlation with lines_changed: clone_siblings 0.43, hidden_coupling 0.33, dead_code 0.27, search_gap 0.26, cyclomatic 0.27, cognitive 0.27.

## Check set

Tasks: 219. Status: {'ok': 119, 'not_measured': 100}. Analysis sample: 119 tasks in 32 repos (Automattic/mongoose, MetaMask/metamask-mobile, MultiQC/MultiQC, QwenLM/qwen-code, Shopify/hydrogen, TanStack/form, TanStack/router, antvis/G2, asciidwango/js-primer, codeceptjs/CodeceptJS, firefox-devtools/profiler, formbricks/formbricks, getsentry/sentry-javascript, gpbl/react-day-picker, grommet/grommet, gsd-build/get-shit-done, gsd-build/gsd-2, honojs/hono, jsonata-js/jsonata, less/less.js, lightdash/lightdash, mui/base-ui, nodejs/undici, notionnext-org/NotionNext, owid/owid-grapher, playcanvas/engine, preactjs/preact, recharts/recharts, rollup/rollup, sveltejs/svelte, thlorenz/doctoc, withastro/starlight). Runs per task: [5].
Repos excluded as uninformative: none.

Control model M0 (dispersion 1.82):

| control (log1p) | OR per unit | 95% CI | p |
|---|---|---|---|
| files_changed | 0.77 | 0.40 to 1.48 | 0.437 |
| lines_changed | 0.89 | 0.65 to 1.21 | 0.452 |

Primary tests (M0 plus one predictor, OR per SD of log1p):

| predictor | tasks > 0 | OR | 95% CI | 90% CI | p | Holm p | verdict |
|---|---|---|---|---|---|---|---|
| clone_siblings | 42 | 0.98 | 0.70 to 1.35 | 0.74 to 1.28 | 0.881 | 1 | inconclusive |
| hidden_coupling | 6 | 1.06 | 0.80 to 1.40 | 0.84 to 1.34 | 0.699 | 1 | inconclusive |
| dead_code | 33 | 1.01 | 0.69 to 1.48 | 0.74 to 1.39 | 0.952 | 1 | inconclusive |
| search_gap | 29 | 1.09 | 0.77 to 1.55 | 0.82 to 1.47 | 0.617 | 1 | inconclusive |
| cyclomatic | 119 | 0.91 | 0.66 to 1.26 | 0.70 to 1.20 | 0.591 | 1 | inconclusive |
| cognitive | 106 | 0.97 | 0.70 to 1.35 | 0.74 to 1.28 | 0.853 | 1 | inconclusive |

Joint model M1 (all predictors):

| predictor | OR | 95% CI | p |
|---|---|---|---|
| clone_siblings | 1.09 | 0.74 to 1.61 | 0.653 |
| hidden_coupling | 1.09 | 0.81 to 1.48 | 0.57 |
| dead_code | 0.98 | 0.64 to 1.51 | 0.925 |
| search_gap | 1.15 | 0.77 to 1.71 | 0.49 |
| cyclomatic | 0.51 | 0.17 to 1.51 | 0.223 |
| cognitive | 1.80 | 0.63 to 5.18 | 0.276 |

Block tests in M1:

| block | F | df | p | deviance drop (% of M0) |
|---|---|---|---|---|
| fallow | 0.21 | 4, 79 | 0.931 | 0.8 |
| human | 0.77 | 2, 79 | 0.466 | 1.5 |

Beta-binomial sensitivity (M0 plus one predictor):

| predictor | OR | 95% CI | p | converged | precision |
|---|---|---|---|---|---|
| clone_siblings | 0.96 | 0.73 to 1.27 | 0.774 | True | 10.4 |
| hidden_coupling | 1.05 | 0.83 to 1.32 | 0.71 | True | 10.6 |
| dead_code | 1.00 | 0.73 to 1.38 | 0.996 | True | 10.4 |
| search_gap | 1.08 | 0.81 to 1.46 | 0.598 | True | 10.6 |
| cyclomatic | 0.93 | 0.71 to 1.23 | 0.626 | True | 10.7 |
| cognitive | 0.99 | 0.75 to 1.30 | 0.934 | True | 10.5 |

Solve rate by quartile (bins merge where values tie):

| variable | bin (raw value) | tasks | pooled rate | repo-average rate |
|---|---|---|---|---|
| clone_siblings | 0 to 1 | 92 | 0.463 | 0.453 |
| clone_siblings | 2 to 31 | 27 | 0.444 | 0.464 |
| hidden_coupling | 0 to 4 | 119 | 0.459 | 0.450 |
| dead_code | 0 to 1 | 99 | 0.473 | 0.451 |
| dead_code | 2 to 83 | 20 | 0.390 | 0.330 |
| search_gap | 0 to 770 | 119 | 0.459 | 0.450 |
| cyclomatic | 1 to 4 | 32 | 0.481 | 0.468 |
| cyclomatic | 5 to 12 | 29 | 0.524 | 0.550 |
| cyclomatic | 13 to 29 | 29 | 0.345 | 0.325 |
| cyclomatic | 30 to 172 | 29 | 0.483 | 0.440 |
| cognitive | 0 to 4 | 32 | 0.487 | 0.477 |
| cognitive | 5 to 15 | 28 | 0.486 | 0.478 |
| cognitive | 16 to 39 | 30 | 0.367 | 0.365 |
| cognitive | 40 to 358 | 29 | 0.497 | 0.474 |
| files_changed | 1 to 2 | 72 | 0.506 | 0.488 |
| files_changed | 3 to 4 | 24 | 0.408 | 0.359 |
| files_changed | 5 to 63 | 23 | 0.365 | 0.330 |
| lines_changed | 2 to 9 | 30 | 0.453 | 0.458 |
| lines_changed | 10 to 24 | 30 | 0.547 | 0.481 |
| lines_changed | 25 to 78 | 29 | 0.469 | 0.442 |
| lines_changed | 79 to 5468 | 30 | 0.367 | 0.363 |

Exploratory. Search-gap variants: search_edges 0.80 (0.50 to 1.27) p 0.335; search_frac 1.13 (0.80 to 1.59) p 0.482; search_gap_adjusted_for_edges 1.18 (0.82 to 1.70) p 0.381.

Spearman correlation with lines_changed: clone_siblings 0.32, hidden_coupling 0.10, dead_code 0.38, search_gap 0.23, cyclomatic 0.25, cognitive 0.24.

## Interpretation

1. Patch size explains most of the variance that the models can explain.
   The pre-registered predictors each change the deviance by a few percent
   of the control model (block test: Fallow 4.4%, human 3.6%).
2. Clone siblings are the best Fallow candidate. The direction is stable in
   every leave-one-repo-out fit (OR 0.74 to 0.81) and in every large repo
   (OR 0.72 to 0.94), but no single interval excludes 1 after correction, and
   the check set shows no effect. This is not evidence for H1a. It is a
   reason to test clone siblings in phase 2.
3. Hidden coupling is rare in the check set (6 of 119 tasks have a pair), so
   the check set cannot test H1b.
4. The `search_gap` result is a construct problem, not evidence that hidden
   edges help agents. In one `mui/material-ui` task, 144 of 186 hidden
   edges of named exports were re-exports that do not name the symbol
   (`export *`), and the other 42 were namespace imports. An agent that greps for the symbol still finds the definition.
   Adjusted for the edge count, the OR is 1.69 (1.30 to 2.21). A better
   measure must follow re-export chains to the final consumer and count only
   consumers that use a different local name.
5. Gold-function complexity predicts failure beyond patch size in the
   primary set. This contradicts H2. The effect is concentrated in
   `sveltejs/svelte` and `vuejs/core`, and it is not in the check set.

## Deviations from the pre-registration

1. Dispersion: the first fit used `statsmodels` `scale="X2"`. With a
   two-column binomial outcome this gives a wrong scale (0.15 instead of
   5.72), and too narrow intervals. The script now takes the Pearson
   chi-square from the fit and refits with that scale. The model is the
   pre-registered model. Only the reported numbers above are valid.
2. Check-set runs: the study uses the 5 `js_ts` submissions. The 13
   `all_languages` runs cover a cross-language subset of about 240 tasks,
   and the "not listed counts as not resolved" rule would add false failures.
3. Check-set measurement skipped repos that the pre-registered fixed-effects
   rule removes (see Exclusions).
4. A gold file outside the Fallow module graph (3 tasks) counts as 0 search
   edges. The first script version treated it as a failure.
5. Quartile bins merge when values tie. Most count predictors have more than
   half zeros, so most tables show 2 or 3 bins.
6. Exploratory analyses (per-repo fits, leave one repo out, search-gap
   variants) are not pre-registered and get no correction.

## Limits

- The outcome mixes 4 agent frameworks and 12 models, most from early 2025.
  Runs are not independent draws for one agent. The beta-binomial precision
  (about 7) shows strong task-level overdispersion.
- 61% of primary tasks have no solve. The models get most information from
  the 226 tasks with at least one solve.
- Two repos (`sveltejs/svelte`, `mui/material-ui`) hold 77% of the primary
  tasks.
- Fallow ran without installed dependencies and without project config.
  Framework plugins that need `node_modules` stayed inactive. This adds noise
  to `dead_code` and to the graph edges.
- CommonJS repos (`expressjs/express`, `axios/axios`) give few export edges,
  so `search_gap` is near 0 there.
- "Gold files" include non-code files (for example `History.md`) in the
  `files_changed` control.
- The predictors are observational. Phase 2 must test causality.

## Files

- `data/metrics_primary.csv`, `data/metrics_check.csv`: the per-task table
  (outcome, controls, predictors, status, PR link).
- `results/primary.json`, `results/check.json`: all model output.
- `results/primary.md`, `results/check.md`: the tables above.
