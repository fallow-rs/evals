### check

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
