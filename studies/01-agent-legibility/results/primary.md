### primary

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
