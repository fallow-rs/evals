# Pre-registration: mutation survivor base rate on fixed lines versus same-file random lines (Study 04)

Date: 2026-12-30. This document is committed, pushed, and tagged as a GitHub
release (`prereg/04-mutation-base-rate`) before any measurement reads outcome
data from the held-out corpus. Any change after tagging goes to an append-only
`Deviations` section in `RESULTS.md`, numbered and dated, with the reason and
whether outcomes were known.

## Purpose

Fallow's public benchmark (`benchmarks/mutation-signal.json`, measured with
`fallow 3.55.0`) reported Fact (a): on 59 of 78 decided historical bug-fix
commits (75.6%, Wilson 95% CI 65.1% to 83.8%), `fallow mutation` at the parent
commit (`fix^`) flagged at least one surviving or uncovered mutant on the lines
later changed by the fix.

The benchmark documentation names one central limit: **"Fact (a) has no base
rate."** Without a base rate on lines that the fix did not change, a 75.6% hit
rate cannot distinguish two interpretations:

1. Surviving mutants concentrate specifically on defect-bearing lines (lift
   above the same-file base rate).
2. The underlying files already have a high baseline rate of surviving or
   uncovered mutants, so almost any line set of the same size hits a survivor
   at a similar rate.

This study measures that base rate directly in a paired, zero-LLM design.

## Question

At the parent commit (`fix^`) of historical bug-fix commits, does `fallow
mutation` flag a higher share of lines (H1), commits (H2), or mutants (H3) as
unprotected (`survived` or `no_coverage`) on the lines changed by the later fix
than on randomly sampled non-fixed executable mutable lines of the exact same
source files?

## Corpus and frozen selection rule

- **Corpus entry:** `tanstack-oracles-fix-commits-2026-12-09` in
  [`ledger/corpus.json`](../../ledger/corpus.json) (`role: "held_out"`).
  Fixed-line Fact (a) was previously measured in `fallow`'s public
  `benchmarks/mutation-signal.json` (`v3.55.0`), but no same-file control base
  rate was measured and no agent prompt or rule threshold was tuned on these
  commits.
- **Manifests:** `https://github.com/TanStack/oracles.git` pinned at commit
  `b4f7db038f0fd2d20aefe817ed3318c6184d74ec`, directory
  `packages/bug-search/bench/*/manifest.json` (70 public JS/TS repositories).
- **Commit selection rule (identical to `fallow/scripts/mutation-signal.mjs`):**
  1. Walk first-parent commits after each manifest's `cutoff` commit, oldest
     first, excluding merge commits (`parents.length != 1`).
  2. Keep commits with committer timestamp on or before `2026-12-09T00:00:00Z`.
  3. Keep commits whose subject matches `/^fix(?:e[ds]|ing)?\b/iu`
     (`fix`, `fixes`, `fixed`, or `fixing` as the first word, case-insensitive).
  4. Keep commits that touch at least one source file and at least one test
     file, using the exact path filters of `mutation-signal.mjs`
     (`.js/.jsx/.mjs/.cjs/.ts/.tsx/.mts/.cts`; test files match
     `*.test.*`, `*.spec.*`, or `__tests__/`, `test/`, `tests/`, `spec/`,
     `specs/`; non-source excludes `*.d.*ts`, `*.config.*`, and `docs/`,
     `examples/`, `benchmarks/`, `bench/`, `scripts/`, `fixtures/`,
     `__fixtures__/`, `playground/`, `website/`).
  5. Take at most 5 commits per project (`max_per_project = 5`).
- **Package and runner selection at `fix^`:** Identical to
  `mutation-signal.mjs` (`packageDirectory` finds the nearest common directory
  with `package.json`, falling back to repo root; `detectRunner` matches
  `vitest`, `bun-test`, or `node-test`; commits with no detected runner are
  excluded as `unsupported-runner`).

## Tool pin and execution environment

- **Tool:** `fallow` version `4.1.0` (commit
  `0e1d2d52a6a229640e14caa664e6d72b25510006`).
- **No shim drift:** `scripts/measure.py` resolves `fallow`, `node`, `npm`,
  `pnpm`, `yarn`, `bun`, and `corepack` directly (bypassing `mise` shims so
  repository `.nvmrc` or `mise.toml` files cannot switch tool versions), passes
  `--runtime <resolved_node_or_bun>` explicitly to `fallow mutation`, disables
  telemetry (`FALLOW_TELEMETRY=off`, `FALLOW_TELEMETRY_DISABLED=1`,
  `DO_NOT_TRACK=1`), and asserts `version == "4.1.0"` and
  `protocol_version == 1` on every Fallow JSON output.
- **Dependency installation:** At `fix^`, install dependencies with lifecycle
  scripts disabled (`--ignore-scripts` or Yarn Berry `--mode=skip-build`),
  trying the frozen lockfile command first and unlocked fallback second,
  identical to `mutation-signal.mjs`.
- **Mutation flags:** Default operator set, `--format json --quiet --no-cache
  --allow-dirty --concurrency 2 --time-budget 10m`, no `--typecheck`, no
  `--max-mutants`, no `--mutants-per-line`.

## Paired arms and single-run design at `fix^`

Both arms are evaluated inside the exact same `fallow mutation` invocation at
`fix^` so test-suite baselines, dry-run timing, and runner state are identical
for fixed and control lines.

For each selected commit with a supported runner and clean `fix^` install:

1. **Identify fixed lines:** Compute the reverse diff
   `git diff -M -C [--relative=<pkg>] <fix> <parent>` filtered to source files.
   Let $L_{\text{fix}}(f)$ be the `+` line numbers (parent-side lines changed
   or removed by the fix) in each changed source file $f$ (relative to
   `pkgDir`).
2. **Enumerate executable mutable lines via `--plan`:** Run
   `fallow mutation --plan --root <pkgDir> --format json --quiet --no-cache
   --allow-dirty <changed_source_files...>` at `fix^` (runs no project tests).
   For each file $f$, let $\text{MutLines}(f)$ be the sorted distinct line
   numbers of mutants in `plan.mutants` with
   `disposition in {"planned", "no_coverage"}`. Pruned mutants (`dead-code`,
   `generated`, `side-effect-sink`, `framework-config`, `build-tool-only`) are
   excluded symmetrically from both arms.
3. **Partition and sample control lines:** For each file $f$:
   - Fixed mutable lines: $M_{\text{fix}}(f) = \text{MutLines}(f) \cap L_{\text{fix}}(f)$,
     size $k_f = |M_{\text{fix}}(f)|$.
   - Control-eligible non-fixed mutable lines:
     $M_{\text{ctrl}}(f) = \text{MutLines}(f) \setminus L_{\text{fix}}(f)$,
     size $n_f = |M_{\text{ctrl}}(f)|$.
   - A file $f$ is **paired** if and only if $k_f \ge 1$ and $n_f \ge 1$. Files
     with $k_f \ge 1$ and $n_f = 0$ (for example, fully rewritten tiny files)
     are excluded from the paired comparison and counted in
     `unpaired_fixed_files`.
   - For each paired file $f$, draw a deterministic uniform simple random
     sample without replacement $S_{\text{ctrl}}(f) \subseteq M_{\text{ctrl}}(f)$
     of size $m_f = \min(n_f, \max(k_f, 20))$ using Python's `random.Random`
     seeded with the SHA-256 hex digest of
     `"04-mutation-base-rate:{project}:{sha}:{file}"`.
   - Sizing rationale: choosing $m_f = \min(n_f, \max(k_f, 20))$ guarantees
     $m_f \ge k_f$ whenever $n_f \ge k_f$ (enabling exact without-replacement
     size-matched H2 estimation), takes a full census of small files
     ($n_f \le 20$), and keeps small-diff commits low-variance without making
     large files exceed the 10-minute budget.
4. **Execute one paired mutation run:** Write one synthetic unified diff
   containing `@@ -L,1 +L,1 @@` hunks (with verbatim line text from file $f$ at
   `fix^`) for every line $L \in M_{\text{fix}}(f) \cup S_{\text{ctrl}}(f)$
   across all paired files $f$, and run `fallow mutation --diff-file <patch>`
   once at `fix^`.
5. **External Fact (c) `fail-to-pass` verification:** Independently of Fallow,
   run the commit's changed test files on `fix`, on `fix^` with the fix's test
   files (`revert`), and on `fix^^` with the fix's test files (`placebo`),
   classifying Fact (c) identically to `mutation-signal.mjs`.

## External judge and outcome definitions

- **External judge:** Which lines required a real bug fix comes from the
  historical commit diff, independent of Fallow. Test outcomes come from each
  repository's own test suite (and Fact (c) confirms that the fix's tests flip
  from fail to pass).
- **Mutant classification (matching `mutation-signal.json`):**
  - `flagged` (unprotected): `status in {"survived", "no_coverage"}`.
  - `killed` (protected): `status in {"killed", "timeout"}`.
  - `other` (excluded from decided denominators): `runtime_error`, `flaky`,
    `pruned`, `pending`, `equivalent`, `compile_error`.
  - Every mutant in `report.mutants` is assigned to `fixed` if
    `(file, line) in M_fix`, to `control` if `(file, line) in S_ctrl`, and
    ignored otherwise (for example, a multi-line span starting outside the
    selected lines).
- **Line classification:** A selected line $L$ is `flagged` if at least one
  mutant with `line == L` is `flagged`; `killed` if it has at least one mutant
  and all mutants with `line == L` are `killed`; and `undecided` otherwise
  (excluded from decided line counts).

## Exclusions (fixed before seeing outcomes)

A selected commit is excluded from primary analysis (and logged with its exact
reason in `data/commits.csv`) if any of the following hold:

1. `unsupported-runner`: no `vitest`, `bun-test`, or `node-test` runner detected.
2. `install-failed`: dependency installation fails at `fix^`.
3. `plan-error` or `plan-unsupported-runner`: `fallow mutation --plan` fails or
   reports `runner.supported == false`.
4. `no-fixed-mutants`: no changed source file has $k_f \ge 1$ fixed mutable
   lines (includes insertion-only fixes and comment/type-only changes).
5. `no-control-lines`: no file with $k_f \ge 1$ has any non-fixed mutable line
   ($n_f = 0$ for all changed files).
6. `mutation-error`: `fallow mutation` fails (`runner-version`, `config-load`,
   `baseline-failure`, `runner-not-found`, or other runtime failure).
7. `incomplete-run`: `completion.status != "complete"` or any mutant on
   $M_{\text{fix}} \cup S_{\text{ctrl}}$ has status `pending`. Excluding
   budget-truncated runs prevents Fallow's mutant ranking order from biasing
   fixed versus control lines.
8. `no-decided-paired-files`: no paired file retains at least 1 decided fixed
   line and at least 1 decided control line after excluding `undecided` lines.

For **H2** (exact without-replacement size-matched commit hit rate), a commit
must additionally satisfy $m_{i,f} \ge k_{i,f}$ (decided control lines at least
equal to decided fixed lines) for every paired file $f$ in the commit. Commits
where a file has $m_{i,f} < k_{i,f}$ are excluded from primary H2 and included
in a with-replacement H2 sensitivity analysis.

## Confirmatory hypotheses and estimands

For each eligible commit $i$ with paired files $f \in F_i$ (each having
$k_{i,f} \ge 1$ decided fixed lines, $h_{i,f}^{\text{fix}}$ flagged fixed
lines, $m_{i,f} \ge 1$ decided control lines, and $h_{i,f}^{\text{ctrl}}$
flagged control lines):

1. **H1 (Primary: line-level survivor rate difference, fixed minus control):**
   - $p_{i,\text{fix}} = \frac{\sum_f h_{i,f}^{\text{fix}}}{\sum_f k_{i,f}}$,
   - $p_{i,\text{ctrl}} = \frac{\sum_f k_{i,f} \cdot (h_{i,f}^{\text{ctrl}} / m_{i,f})}{\sum_f k_{i,f}}$
     (exact file-composition weighting),
   - $\Delta_i^{\text{line}} = p_{i,\text{fix}} - p_{i,\text{ctrl}}$,
   - Estimand: $\bar{\Delta}^{\text{line}} = \frac{1}{N} \sum_{i=1}^N \Delta_i^{\text{line}}$
     (also reporting line-level lift $\bar{p}_{\text{fix}} / \bar{p}_{\text{ctrl}}$).
2. **H2 (Co-primary: commit-level Fact (a) hit rate vs size-matched random hit rate):**
   - Directly supplies the missing base rate for `mutation-signal.json` Fact (a).
   - For each H2-eligible commit ($m_{i,f} \ge k_{i,f}$ for all $f \in F_i$):
     - $Y_{i,\text{fix}} = \mathbf{1}[\sum_f h_{i,f}^{\text{fix}} \ge 1] \in \{0, 1\}$,
     - $Y_{i,\text{ctrl}} = 1 - \prod_{f \in F_i} \frac{\binom{m_{i,f} - h_{i,f}^{\text{ctrl}}}{k_{i,f}}}{\binom{m_{i,f}}{k_{i,f}}} \in [0, 1]$
       (exact unbiased Rao-Blackwellized estimator of the population
       without-replacement hit probability of drawing $(k_{i,f})$ random
       non-fixed mutable lines from $(M_{\text{ctrl}}(f))$),
     - $\Delta_i^{\text{hit}} = Y_{i,\text{fix}} - Y_{i,\text{ctrl}}$,
   - Estimand: $\bar{\Delta}^{\text{hit}} = \frac{1}{N_{\text{H2}}} \sum_{i=1}^{N_{\text{H2}}} \Delta_i^{\text{hit}}$
     (also reporting hit-rate lift $\bar{Y}_{\text{fix}} / \bar{Y}_{\text{ctrl}}$).
3. **H3 (Secondary confirmatory: mutant-level survivor rate difference, fixed minus control):**
   - Controls for mutant density per line (for example, complex expressions
     having more mutants per line than average lines).
   - With $t_{i,f}^{\text{fix}}, u_{i,f}^{\text{fix}}$ decided and flagged
     mutants on fixed lines and $t_{i,f}^{\text{ctrl}}, u_{i,f}^{\text{ctrl}}$
     on control lines:
     - $q_{i,\text{fix}} = \frac{\sum_f u_{i,f}^{\text{fix}}}{\sum_f t_{i,f}^{\text{fix}}}$,
     - $q_{i,\text{ctrl}} = \frac{\sum_f t_{i,f}^{\text{fix}} \cdot (u_{i,f}^{\text{ctrl}} / t_{i,f}^{\text{ctrl}})}{\sum_f t_{i,f}^{\text{fix}}}$,
     - $\Delta_i^{\text{mut}} = q_{i,\text{fix}} - q_{i,\text{ctrl}}$,
   - Estimand: $\bar{\Delta}^{\text{mut}} = \frac{1}{N} \sum_{i=1}^N \Delta_i^{\text{mut}}$.

## Statistical model, multiple comparisons, and power

- **Cluster bootstrap 95% CI:** Resample projects with replacement
  ($B = 10,000$, fixed seed `20261230`), pooling all commits of the sampled
  projects in each draw and taking the 2.5th and 97.5th percentiles (linear
  interpolation). Clustering by project accounts for correlation among up to 5
  commits from the same repository.
- **Two-sided p-value (project-cluster sign-flip permutation test):** Randomly
  flip the sign $\epsilon_g \in \{-1, +1\}$ of each project's commit sum
  $S_g = \sum_{i \in g} \Delta_i$ ($B = 10,000$, fixed seed `20261230`; exact
  enumeration of all $2^G$ sign vectors if $G \le 14$, otherwise
  $(1 + \#\{|\bar{\Delta}^*| \ge |\bar{\Delta}_{\text{obs}}|\}) / (B + 1)$).
- **Multiple comparisons:** Holm-Bonferroni step-down adjustment across the
  three confirmatory hypotheses (`H1`, `H2`, `H3`) at family-wise $\alpha = 0.05$.
- **Smallest effect of interest (equivalence bounds):** $\pm 5.0$ percentage
  points ($\pm 0.05$), matching [`GOVERNANCE.md`](../../GOVERNANCE.md).
- **Sample size and minimum detectable effect (MDE):** Based on the public
  `mutation-signal.json` selection, approximately 65 to 80 commits across 22 to
  25 projects are expected to be eligible. Assuming paired commit difference SD
  $\sigma_\Delta \approx 0.25$ to $0.35$ and within-project design effect
  $1.2$ to $1.5$, the standard error of $\bar{\Delta}$ is roughly 3.5 to 4.5
  percentage points, giving 80% power to detect approximately **11 to 14
  percentage points** at Holm $\alpha = 0.0167$ (10 to 12 pp at $\alpha = 0.05$).
  An `informative null` inside $\pm 5.0$ pp is reachable only if observed
  within-commit variance is tighter ($\sigma_\Delta \le 0.18$); otherwise a
  small near-zero effect classifies honestly as `inconclusive`.

## Decision rules and stop rule

For each confirmatory hypothesis (`H1`, `H2`, `H3`):

- **`supported`**: $\bar{\Delta} > 0$, cluster bootstrap 95% CI lower bound
  $> 0$, and $p_{\text{Holm}} < 0.05$.
- **`contradicted`**: $\bar{\Delta} < 0$, cluster bootstrap 95% CI upper bound
  $< 0$, and $p_{\text{Holm}} < 0.05$.
- **`informative null`**: cluster bootstrap 95% CI lies strictly within
  $[-5.0, +5.0]$ percentage points ($[-0.05, +0.05]$).
- **`inconclusive`**: all other cases.

**Stop rule:** Run the frozen selection once across all 70 TanStack/oracles
manifests with `fallow 4.1.0` and publish every eligible commit, exclusion, and
verdict regardless of outcome. Do not add, drop, or replace projects or commits
after measurement starts.

## Pre-registered diagnostic and sensitivity analyses (non-confirmatory)

Reported in `RESULTS.md` and `results/summary.json`, never overriding primary
verdicts:

1. Restricted to confirmed external Fact (c) `fail-to-pass` commits.
2. Decomposition of flagged mutants into covered survivors (`survived /
   (survived + killed + timeout)`) versus uncovered code
   (`no_coverage / decided`).
3. Mutant density check: mean decided mutants per decided line on fixed versus
   control lines.
4. Breakdown by test runner (`vitest`, `node-test`, `bun-test`).
5. With-replacement H2 sensitivity across all H1-eligible commits:
   $Y_{i,\text{ctrl}}^{\text{wr}} = 1 - \prod_f (1 - h_{i,f}^{\text{ctrl}} / m_{i,f})^{k_{i,f}}$.
6. Equal-project-weight sensitivity (mean of per-project mean $\Delta_g$).
7. Comparison of `fallow 4.1.0` fixed-line Fact (a) verdicts against the public
   `fallow 3.55.0` `benchmarks/mutation-signal.json` ledger on overlapping commits.

## Product consequences fixed in advance

- If **H1 and H2 are `supported`**: `fallow/docs/mutation-testing.md` may state
  that surviving mutants occur at a higher rate on historically bug-fixed lines
  than on same-file random mutable lines in small JS/TS libraries (noting that
  application-scale replication is still required).
- If **H1 or H2 is `informative null` or `contradicted`**: `fallow` docs must
  state explicitly that `fallow mutation` survivors do not concentrate above
  the same-file base rate on future bug-fix lines; mutation testing measures
  test-gap exposure across changed code, not defect-line localization. No
  defect-localization claim may appear in Fallow documentation or marketing.
- If **H1 and H2 are `inconclusive`**: update `fallow/docs/mutation-testing.md`
  Limits with the measured base rate and 95% CI, stating that no lift over
  same-file random lines was demonstrated; no defect-localization claim is
  permitted.
