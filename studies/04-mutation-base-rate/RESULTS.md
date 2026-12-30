# Results: mutation survivor base rate on fixed lines versus same-file random lines (Study 04)

Date: 2026-12-30. Pre-registration: [`PREREGISTRATION.md`](PREREGISTRATION.md),
commit `0bdc05adb604814bc785f7f2584f737b9e6c0747`, server-timestamped release
[`prereg/04-mutation-base-rate`](https://github.com/fallow-rs/evals/releases/tag/prereg/04-mutation-base-rate).
Tool: `fallow` version `4.1.0` (annotated tag
`0e1d2d52a6a229640e14caa664e6d72b25510006`, peeled commit
`79cb25b6b597cb95599d61d7afc10c332c29ffbb`).

## Summary

- **No positive lift over the same-file base rate was demonstrated on any of
  the three confirmatory estimands.** Across 53 eligible historical bug-fix
  commits in 19 public JS/TS repositories from `TanStack/oracles`, lines later
  modified by a bug fix had a **lower** (not higher) point-estimate survivor
  rate at `fix^` than randomly sampled non-fixed executable mutable lines of
  the exact same files. All three hypotheses classify as **`inconclusive`**
  under the pre-registered two-sided $\pm 5.0$ percentage point equivalence
  rule because confidence intervals cross zero and extend past `-5.0` pp.
  Under the amended eligibility rule (`N = 53`), individual unadjusted 95% CI
  upper bounds are `+4.8` pp (H1), `+3.5` pp (H2), and `+3.9` pp (H3); under
  the strictly pre-registered complete-only rule (`N = 48`), H1 reaches `+5.4`
  pp, and in the confirmed Fact (c) `fail-to-pass` subset (`N = 48`), H1
  reaches `+6.1` pp. Accordingly, the study establishes no positive lift, but
  does not formally rule out small positive effects across all specifications.
- **H1 (Primary: paired line-level survivor rate difference, N = 53 commits,
  19 projects):**
  - Fixed lines: **40.2%** flagged (`survived` or `no_coverage`) vs
    file-composition-matched random control lines: **44.8%**.
  - Paired difference: **-4.7 pp** (project-cluster bootstrap 95% CI **-13.6 pp
    to +4.8 pp**, lift **0.90x**, 95% CI 0.72x to 1.12x; two-sided cluster
    sign-flip p = 0.3477, Holm-adjusted p = 0.6735; equal-project-weight diff
    **-5.4 pp**; verdict: **`inconclusive`**).
- **H2 (Co-primary: commit-level Fact (a) hit rate vs size-matched random
  control hit rate, N = 48 commits, 18 projects):**
  - Supplies a conditional same-file base rate for `fallow`'s public
    `benchmarks/mutation-signal.json` on the retained cohort.
  - Fixed lines hit rate: **64.6%** (31 of 48; across all 53 H1-eligible
    commits, 36 of 53 = **67.9%**, Wilson 95% CI 54.5% to 78.9%).
  - Size-matched random non-fixed lines in the exact same files
    (Rao-Blackwellized without-replacement hypergeometric estimate on retained
    decided lines): **71.5%** (**73.0%** with-replacement across all 53
    commits).
  - Paired difference: **-6.9 pp** (95% CI **-17.5 pp to +3.5 pp**, lift
    **0.90x**, 95% CI 0.76x to 1.05x; raw p = 0.2239, Holm p = 0.6716;
    equal-project-weight diff **-7.9 pp**; verdict: **`inconclusive`**).
- **H3 (Secondary confirmatory: paired mutant-level survivor rate difference,
  N = 53 commits, 19 projects):**
  - Fixed lines: **29.8%** flagged mutants vs file-mutant-weighted random
    control lines: **33.8%**.
  - Paired difference: **-4.0 pp** (95% CI **-11.6 pp to +3.9 pp**, lift
    **0.88x**, 95% CI 0.68x to 1.12x; raw p = 0.3368, Holm p = 0.6735;
    equal-project-weight diff **-0.3 pp**; verdict: **`inconclusive`**).
- **Governance and product consequence:** Under the pre-registered decision
  rules, `fallow/docs/mutation-testing.md` should update its Limits section
  with this measured conditional same-file base rate (64.6% fixed hit rate vs
  71.5% same-file size-matched random hit rate; diff -6.9 pp, 95% CI -17.5 pp
  to +3.5 pp) and state plainly that no lift over same-file random lines was
  demonstrated. No defect-localization or "survivors point to future bug lines"
  claim is permitted on Fallow docs or marketing surfaces; mutation testing
  measures test-gap exposure across changed code. A public docs PR in `fallow`
  is tracked as a follow-up (`decision_ref: null` until filed).

## Corpus accounting, selective attrition, and exclusions

All 70 manifests from `TanStack/oracles` (`b4f7db038f0fd2d20aefe817ed3318c6184d74ec`)
were processed through the frozen selection rule (`until = 2026-12-09T00:00:00Z`,
`max_per_project = 5`).

- Manifests processed cleanly: 69 of 70. One repository (`n8n-workflow`)
  timed out during `git log --first-parent --name-only` after 300 seconds on
  the blobless clone (yielding 281 selected commits instead of 286; in
  `mutation-signal.json`, all 5 `n8n-workflow` commits used `vitest` and were
  ineligible: 3 errors and 2 `no-mutants`).
- Selected commits: **281**.
- Eligible paired commits (H1 and H3): **53** across **19** projects (42
  `vitest`, 11 `node-test`; 48 with `completion_status == "complete"` and 5
  with `partial:runtime-error` and zero pending mutants).
- H2-eligible commits (`ctrl_decided_lines >= fixed_decided_lines` for every
  paired file): **48** across **18** projects. Five commits (`await-for-it`
  `9d626bdafb`, `hotkeys` `c2ee2e428e`, `intent` `126a286d8b`, `postal-mime`
  `7b0ca9d5bc`, `rou3` `7c531ddefa`) had at least one paired file where the
  fix modified more than half of the file's mutable lines (`ctrl_pool_lines <
  fixed_decided_lines`) and enter the with-replacement H2 sensitivity instead.

### Selective attrition relative to `benchmarks/mutation-signal.json` (`v3.55.0`)

Joining `data/commits.csv` against `data/mutation_signal_v355_ref.csv` (the 78
historically decided commits in `fallow/benchmarks/mutation-signal.json`,
`v3.55.0`) shows selective attrition:

| Historical `v3.55.0` verdict | Retained in Study 04 | Excluded in Study 04 |
|---|---:|---:|
| `hit` | 36 | 23 |
| `miss` | 15 | 4 |
| **Historical hit rate** | **70.6%** (36/51) | **85.2%** (23/27) |

Because historically `hit` commits were excluded at a higher rate than `miss`
commits, the 53-commit paired sample provides a **conditional same-file base
rate** on the retained cohort rather than an unbiased estimate of the full
78-commit `v3.55.0` benchmark population.

| Exclusion reason | Commits | Notes |
|---|---|---|
| `unsupported-runner` | 121 | Jest, Mocha, AVA, or no supported runner signal at `fix^` |
| `plan-unsupported-runner` | 44 | `fallow 4.1.0 mutation --plan` reported `runner.supported == false`, including 13 commits in `nanostores`, `mdast-util-to-markdown`, and `doska` (10 previously decided hits; 9 `node-test` selections fell back to uninstalled Vitest in `--plan`) |
| `no-fixed-mutants` | 24 | Insertion-only diffs or changes with zero non-pruned mutable lines (includes `unstorage` `257d54db56`, previously a `v3.55.0` hit) |
| `incomplete-run` | 18 | 7 `time-budget` (1 also with `baseline-failure`), 1 `partial:runtime-error` with `any_pending=True` (`mutative` `4414da1044`), and 10 `partial:baseline-failure` with `any_pending=False` |
| `mutation-error:baseline-failure` | 11 | Test suite failed at `fix^` before any mutant ran |
| `install-failed` | 5 | Lockfile/package installation failed with `--ignore-scripts` (`marked`) |
| `mutation-error:config-load` | 4 | `kaneo-importers` Vitest configs defining workspace projects in separate config files (`config-load-failed`) |
| `no-control-lines` | 1 | Changed file had zero non-fixed mutable lines |

## Primary confirmatory results

Inference uses project-cluster bootstrap (`B = 10,000`, `bootstrap_seed =
20261230`) for 95% CIs and two-sided project-cluster sign-flip permutation
tests (`B = 10,000`, `perm_seed = 20261231`; see Deviation #3) with
Holm-Bonferroni correction across H1, H2, and H3.

| Hypothesis | N commits (projects) | Fixed mean | Control mean | Diff (95% CI) | Lift (95% CI) | Raw p | Holm p | Verdict |
|---|---|---|---|---|---|---|---|---|
| `H1_line_survivor_diff` | 53 (19) | 40.2% | 44.8% | -4.7 pp (-13.6 pp to +4.8 pp) | 0.90x (0.72x to 1.12x) | 0.3477 | 0.6735 | **inconclusive** |
| `H2_commit_hit_diff` | 48 (18) | 64.6% | 71.5% | -6.9 pp (-17.5 pp to +3.5 pp) | 0.90x (0.76x to 1.05x) | 0.2239 | 0.6716 | **inconclusive** |
| `H3_mutant_survivor_diff` | 53 (19) | 29.8% | 33.8% | -4.0 pp (-11.6 pp to +3.9 pp) | 0.88x (0.68x to 1.12x) | 0.3368 | 0.6735 | **inconclusive** |

## Pre-registered diagnostics and sensitivities (non-confirmatory)

1. **External Fact (c) `fail-to-pass` subset (48 of 53 eligible commits; 44 for H2):**
   - Fact (c) breakdown across the 53 eligible commits: 48 `fail-to-pass`, 2
     `fails-on-fix`, 2 `error`, 1 `no-flip`.
   - H1 (`N = 48`, 18 projects): fixed **37.0%** vs control **41.2%**, diff
     **-4.2 pp** (95% CI -14.7 pp to +6.1 pp), lift **0.90x**.
   - H2 (`N = 44`, 17 projects): fixed **61.4%** vs control **68.9%**, diff
     **-7.5 pp** (95% CI -19.3 pp to +3.7 pp), lift **0.89x**.
   - H3 (`N = 48`, 18 projects): fixed **25.7%** vs control **29.7%**, diff
     **-4.0 pp** (95% CI -12.7 pp to +4.4 pp), lift **0.87x**.
2. **Covered-only survivors versus uncovered code:**
   - Covered-only survivor rate (`survived / (survived + killed + timeout)`,
     `N = 47`, 17 projects with covered mutants on both arms): fixed **18.8%**
     vs control **24.1%**, diff **-5.2 pp** (95% CI -14.3 pp to +3.3 pp), lift
     **0.78x**. Conditioning on line coverage does not create positive lift.
   - Uncovered rate (`no_coverage / decided`, `N = 53`, 19 projects): fixed
     **13.3%** vs control **12.3%**, diff **+1.0 pp** (95% CI -1.5 pp to
     +4.8 pp), lift **1.08x**.
3. **Mutant density check:**
   - All decided mutants divided by decided lines: **3.08** on fixed lines vs
     **2.71** on control lines (paired diff **+0.38** mutants/line; numerator
     includes 6 fixed and 27 control decided mutants sitting on otherwise
     `undecided` lines in the 5 `partial:runtime-error` commits).
   - Restricted strictly to decided mutants on decided lines: **3.08** on fixed
     lines vs **2.68** on control lines (paired diff **+0.40** mutants/line).
   - Fixed lines had slightly higher mutant density per line, yet still showed
     lower line-level and commit-level survivor rates.
4. **With-replacement H2 sensitivity (all 53 H1-eligible commits, 19 projects):**
   - Fixed hit rate **67.9%** vs control **73.0%**, diff **-5.1 pp** (95% CI
     -15.0 pp to +4.6 pp), lift **0.93x** (raw p = 0.3261).
5. **Strict `completion_status == "complete"` sensitivity (exact registered
   exclusion rule, excluding the 5 `partial:runtime-error` commits, `N = 48` /
   `43`):**
   - Zero selected lines dropped (`decided_lines == planned_lines` on every
     fixed and sampled control file), so H2 is exactly unbiased for the
     mutable-line population of these 43 commits.
   - H1: fixed **42.0%** vs control **46.8%**, diff **-4.9 pp** (95% CI
     -14.7 pp to +5.4 pp, raw p = 0.3733).
   - H2: fixed **65.1%** vs control **73.1%**, diff **-8.0 pp** (95% CI
     -19.9 pp to +3.6 pp, raw p = 0.2101).
   - H3: fixed **30.9%** vs control **36.0%**, diff **-5.1 pp** (95% CI
     -13.3 pp to +3.5 pp, raw p = 0.2660).
6. **Equal-project-weight sensitivity (mean of per-project means):**
   - H1 diff **-5.4 pp**, H2 diff **-7.9 pp**, H3 diff **-0.3 pp**.
7. **Runner breakdown:**
   - `vitest` (`N = 42`, H2 `N = 39`): H1 fixed 42.3% vs control 47.2% (diff
     -4.9 pp, CI -15.5 to +6.3); H2 fixed 64.1% vs control 73.6% (diff -9.5 pp,
     CI -21.4 to +2.5); H3 fixed 31.9% vs control 36.9% (diff -5.0 pp, CI -14.2
     to +4.6).
   - `node-test` (`N = 11`, H2 `N = 9`): H1 fixed 32.1% vs control 35.6% (diff
     -3.6 pp, CI -13.9 to +7.5); H2 fixed 66.7% vs control 62.3% (diff +4.3 pp,
     CI -9.5 to +20.1); H3 fixed 21.6% vs control 21.9% (diff -0.3 pp, CI -2.4
     to +1.2).
8. **Comparison with `fallow/benchmarks/mutation-signal.json` (`v3.55.0`,
   reproduced in `results/summary.json` from `data/mutation_signal_v355_ref.csv`):**
   - Across the 51 commits decided in both `mutation-signal.json` (`v3.55.0`)
     and Study 04 (`v4.1.0`), 50 of 51 (**98.0%**) produced the identical Fact
     (a) verdict (35 `hit` -> `hit`, 15 `miss` -> `miss`). One commit
     (`unstorage` `c9361afa58`) moved from `hit` (20 mutants in `v3.55.0`) to
     `miss` (0 flagged of 2 decided mutants in `v4.1.0`) because `v4.1.0`
     pruned 18 side-effect-sink mutants.
   - Two commits that errored or were undecided in `v3.55.0` became eligible in
     `v4.1.0`: `devtools` `f1584c7db4` (completed mutation measurement cleanly,
     though its external Fact (c) fix test failed with `fails-on-fix`) and
     `seroval` `737afa10e5` (`fail-to-pass`).

## Per-project results

| Project | Runner | Commits (H2) | Fixed line | Control line | Line diff | Fixed hit (H2) | Control hit (H2) | Fixed mutant | Control mutant |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `aif-handoff` | `vitest` | 1 (1) | 100.0% | 75.0% | +25.0 pp | 100.0% | 99.9% | 100.0% | 64.6% |
| `await-for-it` | `node-test` | 3 (2) | 22.2% | 36.1% | -13.9 pp | 50.0% | 59.5% | 17.5% | 18.1% |
| `charts` | `vitest` | 2 (2) | 100.0% | 100.0% | +0.0 pp | 100.0% | 100.0% | 100.0% | 100.0% |
| `devtools` | `vitest` | 2 (2) | 50.0% | 82.5% | -32.5 pp | 50.0% | 94.5% | 50.0% | 80.6% |
| `filesize` | `node-test` | 3 (3) | 16.7% | 28.3% | -11.7 pp | 33.3% | 40.8% | 19.0% | 21.5% |
| `highlight` | `vitest` | 4 (4) | 26.9% | 56.4% | -29.5 pp | 50.0% | 79.6% | 18.6% | 49.3% |
| `hotkeys` | `vitest` | 1 (0) | 54.3% | 47.1% | +7.1 pp | n/a | n/a | 38.3% | 27.4% |
| `htmlparser2` | `vitest` | 4 (4) | 62.5% | 25.0% | +37.5 pp | 75.0% | 45.9% | 40.6% | 22.0% |
| `hyparquet` | `vitest` | 4 (4) | 35.0% | 36.2% | -1.2 pp | 50.0% | 64.1% | 6.6% | 24.9% |
| `intent` | `vitest` | 3 (2) | 39.5% | 41.2% | -1.7 pp | 50.0% | 58.2% | 13.4% | 21.5% |
| `mutative` | `vitest` | 1 (1) | 50.0% | 65.0% | -15.0 pp | 100.0% | 88.9% | 75.0% | 31.2% |
| `node-cron` | `vitest` | 2 (2) | 0.0% | 40.0% | -40.0 pp | 0.0% | 52.0% | 0.0% | 37.8% |
| `ocache` | `vitest` | 4 (4) | 32.0% | 31.2% | +0.8 pp | 100.0% | 97.6% | 20.0% | 19.5% |
| `postal-mime` | `node-test` | 5 (4) | 47.2% | 39.7% | +7.5 pp | 100.0% | 79.9% | 25.6% | 24.4% |
| `rou3` | `vitest` | 4 (3) | 40.7% | 41.7% | -1.0 pp | 100.0% | 97.6% | 23.6% | 26.1% |
| `seroval` | `vitest` | 1 (1) | 0.0% | 40.0% | -40.0 pp | 0.0% | 40.0% | 0.0% | 30.8% |
| `tldraw-state` | `vitest` | 5 (5) | 12.9% | 17.2% | -4.3 pp | 40.0% | 46.2% | 9.7% | 9.3% |
| `unstorage` | `vitest` | 3 (3) | 66.7% | 91.2% | -24.6 pp | 66.7% | 98.1% | 66.7% | 80.0% |
| `virtual` | `vitest` | 1 (1) | 100.0% | 65.0% | +35.0 pp | 100.0% | 65.0% | 100.0% | 41.0% |

## Deviations from the pre-registration

1. **2026-12-30 (`measure.py` completion-status refinement, `--workers`
   parallelism, and restart #1 after 2 of 70 projects, outcomes unknown):**
   `fallow 4.1.0` marks `completion.status = "partial"` with
   `reasons: ["runtime-error"]` whenever even one mutant throws `runtime_error`,
   even when `pending == 0` and every mutant executed. Interrupted the initial
   serial run during project 3 (`await-for-it`), updated `measure.py` to retain
   `partial:runtime-error` runs when `pending == 0` (excluding `pending > 0`
   and all other partial reasons, including `time-budget` and
   `baseline-failure`), and added `--workers 3` project-level parallelism.
   Added a reproducible `strict_complete_only` sensitivity to `analyze.py`
   (`N = 48` / `43`); verdicts are unchanged (`inconclusive`).
2. **2026-12-30 (`measure.py` security hardening and restart #2 after 15 of 70
   projects, outcomes unknown):**
   Stopped the active run following an automated security review and hardened
   `measure.py` before processing the remaining 55 repositories: replaced
   `os.environ` copying with a strict environment allowlist and isolated `0700`
   empty `HOME`; removed execution of repository-vendored `.yarn/releases/*.cjs`
   scripts in favor of `corepack yarn` or host `yarn` with `YARN_IGNORE_PATH=1`;
   added `--ignore-pnpmfile` to `pnpm install`; and replaced the fixed
   `/tmp/fallow-study04` default with a private `0700` `tempfile.mkdtemp`
   directory plus owner/symlink checks on explicit `--work-dir` and cache reads.
   - **Execution history and repeated commits from restarts #1 and #2 (material
     deviation from the single-run rule):** Per-project JSON caches for the 15
     projects completed prior to restart #2 (`agent-monitor`, `aif-handoff`,
     `cborg`, `charts`, `chrono`, `colord`, `cronstrue`, `csv-stringify`,
     `devalue`, `devtools`, `doska`, `em`, `emittery`, `fast-uri`, `filesize`)
     were retained across the restart; 8 eligible commits come from that
     pre-hardening environment (`aif-handoff` `966f5a4b3f`; `charts`
     `f8f8ed7a32`, `778f2cc6ca`; `devtools` `2df2e04080`, `f1584c7db4`;
     `filesize` `f3fe8709f9`, `93d3a82d13`, `3e941c9d4e`). Three projects that
     were in flight when restarts #1 or #2 interrupted execution (`await-for-it`,
     `highlight`, `hotkeys`) had no completed project cache and re-ran from
     commit 1 on resume, overwriting 8 earlier mutation logs (`await-for-it`
     `45b6a22e90`, `3396a9e2cb`, `4f1af7d0eb`; `highlight` `7c58f13b64`,
     `48c3f233ff`, `08125a1439`; `hotkeys` `c2ee2e428e`, `3b7c92f1ed`). The
     retention rule always kept the completed project run's output. For
     `await-for-it` `45b6a22e90`, the interrupted earlier run passed mutation
     eligibility (`partial:runtime-error`, reaching Fact (c)), whereas the
     retained post-hardening run reported `partial:baseline-failure` and was
     excluded; overwritten raw logs from the interrupted runs were not
     preserved.
3. **2026-12-30 (Pre-existing protocol discrepancy and post-audit fixes after
   independent GPT-6.3 Astra review, outcomes known):**
   - **Sign-flip seed discrepancy:** `PREREGISTRATION.md` wrote seed `20261230`
     for both bootstrap and sign-flip permutation, while the tagged `analyze.py`
     used `seed + 1` (`20261231`) for the sign-flip RNG. Kept `20261231` to
     match the tagged script and exposed both `bootstrap_seed` (`20261230`) and
     `perm_seed` (`20261231`) in `results/summary.json`. Re-running sign-flip
     with `20261230` gives raw p = 0.3344 (H1), 0.2265 (H2), 0.3405 (H3) and
     Holm p = 0.6794 for all three (verdicts unchanged).
   - **Tool pin clarification:** `PREREGISTRATION.md` and initial `study.json`
     recorded `fallow` `v4.1.0`'s annotated tag object SHA
     (`0e1d2d52a6a229640e14caa664e6d72b25510006`). Updated `study.json`
     `fallow_commit` to the peeled commit SHA
     (`79cb25b6b597cb95599d61d7afc10c332c29ffbb`) while preserving the tagged
     `PREREGISTRATION.md`.
   - **Validator, completion allowlist, and reproducible historical reference:**
     Hardened `analyze.py`'s `validate_consistency()` to enforce non-empty
     `mutants.csv`, zero `pending` mutants, unique `mutant_id` per commit,
     disjoint fixed/control start lines, exact `h2_eligible` flags, and exact
     line-level and status-level reconstruction from `mutants.csv`; tightened
     `measure.py` to an explicit `ALLOWED_PARTIAL_REASONS = {"runtime-error"}`
     allowlist; added `data/mutation_signal_v355_ref.csv` so `analyze.py`
     reproduces the `v3.55.0` comparison and selective attrition table inside
     `results/summary.json`; and added decided-lines-only mutant density.

## Limits

- **Sample size and confidence width (`N = 53` commits across 19 projects):**
  Wide cluster bootstrap intervals prevent declaring a two-sided `informative
  null` inside `[-5.0, +5.0]` pp, and under the registered strict-complete rule
  H1's upper bound reaches `+5.4` pp (`+6.1` pp on `fail-to-pass`).
- **Selective attrition relative to `mutation-signal.json`:** Sampling at least
  20 control lines per file (capped by pool size, or matching `k_f` when
  `k_f > 20`) increased mutant volume per commit, contributing to 7
  `time-budget` exclusions and 1 `partial:runtime-error` run with pending
  mutants (`mutative` `4414da1044`); 10 runs hit `partial:baseline-failure`;
  and 13 commits in `nanostores`, `mdast-util-to-markdown`, and `doska` failed
  `fallow 4.1.0 mutation --plan` runner checks (10 historically decided hits).
  Retained commits had a lower historical `v3.55.0` hit rate (70.6%) than
  excluded commits (85.2%).
- **H2 target population under runtime errors:** On the 5 `partial:runtime-error`
  commits, 7 fixed lines and 18 sampled control lines became `undecided` (e.g.,
  `tldraw-state` `2cc0592768`: 31 to 24 fixed lines, 31 to 27 control lines).
  H2's hypergeometric formula is exact for the retained decided sample;
  extrapolating unbiasedness to all originally planned mutable lines requires a
  missing-at-random assumption (which is unnecessary on the 48 strict
  `complete` commits, where zero lines dropped and H2 diff is `-8.0` pp).
- **Start-line classification and multi-line mutant spans:** Following the
  pre-registered start-line rule, 11 control mutants across the dataset had
  multi-line byte spans overlapping fixed lines (for example, `aif-handoff`
  `966f5a4b3f` control mutant starting at line 508 spanning across fixed lines
  820 to 853).
- **Small-library corpus and line-level defect proxy:** `TanStack/oracles`
  consists primarily of small JS/TS libraries, fix diffs include surrounding
  guard or refactor lines, and insertion-only fixes have no parent lines to
  mutate.

## Files

- `data/projects.csv`: manifest accounting for all 70 `TanStack/oracles`
  repositories.
- `data/commits.csv`: commit-level eligibility, exclusion reasons, Fact (c)
  verdicts, and paired line and mutant counts for all 281 selected commits.
- `data/files.csv`: per-file paired counts (`fixed` and `control`) for all 53
  eligible commits.
- `data/mutants.csv`: mutant-level metadata (no source code) for all 5,095
  retained mutants after start-line filtering (out of 5,195 raw report mutants)
  across the 53 eligible commits.
- `data/mutation_signal_v355_ref.csv`: public snapshot of commit statuses and
  verdicts from `fallow/benchmarks/mutation-signal.json` (`v3.55.0`) used to
  reproduce the historical agreement and attrition comparison.
- `results/summary.json`, `results/summary.md`: computed H1, H2, H3 estimates,
  bootstrap CIs, sign-flip p-values, Holm adjustments, and diagnostics.
