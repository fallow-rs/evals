# Pre-registration: exploratory trace screen of clone-sibling and dead-code failure mechanisms (Study 06)

Date: 2026-12-31. This document is committed, pushed, and tagged as a GitHub
release (`prereg/06-rule-value-trace-screen`) before any measurement runs
Fallow or an agent on the held-out corpus. Any change after tagging goes to an
append-only `Deviations` section in `RESULTS.md`, numbered and dated, with the
reason and whether outcomes were known.

## Purpose and role

This study is an **exploratory** Stage A mechanism screen (`design:
"observational"`, `role: "exploratory"`). It does not compare two randomized
arms and cannot support any default change or product claim on its own.

Study 01 (`01-agent-legibility`) tested observational correlations between
base-commit Fallow metrics and historical leaderboard solve rates. Both
`clone_siblings` (OR 0.75 per SD, Holm p = 0.076) and `dead_code` (OR 0.84 per
SD, Holm p = 0.436) were `inconclusive` and did not replicate in the check set.
Before funding a multi-hundred-run confirmatory Stage B paired A/B trial on
these two rule families, we measure directly how often the hypothesized failure
mechanisms occur in baseline coding-agent traces on held-out JS/TS tasks.

## Research questions

1. **Q1 (Static preconditions, deterministic zero-LLM screen):** Across a
   held-out screening pool of JS/TS issue-resolution tasks, how often do
   `fallow duplication` (`code-duplication` clone siblings) and `fallow
   dead-code` (`unused-file`, `unused-export`, `unused-type`,
   `unused-enum-member`, `unused-class-member`) fire in gold-patch source files
   at `base_commit`? How often does the gold patch itself co-edit two or more
   files in the same Fallow clone group (`has_gold_coedited_clone`, the
   mathematical upper bound on missed gold clone siblings), and how often does
   the gold patch edit a Fallow-flagged dead file or dead symbol?
2. **Q2 (Baseline agent trace mechanisms, 30 enriched tasks):** When a baseline
   coding agent (`opencode-go/deepseek-v4-pro` in OpenCode CLI, without Fallow)
   attempts 30 enriched JS/TS tasks:
   - **M1 (`clone_siblings` missed-sibling mechanism):** Among clone-enriched
     runs, how often does the agent edit at least one file in a Fallow clone
     group touching the gold patch while failing to edit another file in that
     same clone group that the gold patch modified?
   - **M2 (`dead_code` distraction mechanism):** Among dead-code-enriched runs,
     how often does the agent read or edit a non-gold Fallow `unused-file`,
     edit lines overlapping a non-gold Fallow dead symbol declaration, or
     search (`grep`/`rg`) for a non-gold Fallow dead symbol name that does not
     appear in the issue prompt or gold diff?
3. **Q3 (Stage B budget and power calibration):** What are the baseline token
   usage (input, output, reasoning, cache), turn count, wall time, non-empty
   diff rate, and gold-file localization precision/recall distributions needed
   to size a future Stage B paired A/B trial?

## Corpus and frozen selection rule

- **Upstream dataset:** `AmazonScience/SWE-PolyBench` (Hugging Face `test`
  split, MIT license, pinned revision
  `d56445f9940eae4e9d2974ec66820c2f1d7754e6`).
- **Corpus entry:** `swe-polybench-stage-a-screen-2026-12-31` in
  [`ledger/corpus.json`](../../ledger/corpus.json) (`role: "held_out"` at
  pre-registration). If a later Stage B study uses this screen's outcomes to
  choose families, prompts, or thresholds, this subset transitions one-way to
  `tuning` while all unselected `SWE-PolyBench` tasks remain `held_out`.
- **Eligible repositories (frozen rule):** Repositories in `SWE-PolyBench`
  with `language in {"JavaScript", "TypeScript"}`, GitHub repository size
  `<= 250 MB` as of 2026-12-31, and not present in Studies 02, 03, 04, or the
  reserved Study 05 corpus. This yields 5 repositories (1,033 tasks with zero
  `(repo, pull_number)` or `base_commit` overlap with Study 01):
  1. `serverless/serverless` (JavaScript, 307 clean tasks)
  2. `sveltejs/svelte` (JavaScript, 496 clean tasks)
  3. `prettier/prettier` (JavaScript, 196 clean tasks)
  4. `tailwindlabs/tailwindcss` (TypeScript, 20 clean tasks)
  5. `coder/code-server` (TypeScript, 14 clean tasks)
- **Task eligibility filter (applied from dataset metadata only):**
  1. Exclude any task whose `(repo, pull_number)` or `base_commit` appears in
     Study 01 (`tasks_primary.csv` or `tasks_check.csv`).
  2. Parse `patch` to extract non-test existing JS/TS source files modified by
     the gold patch (`gold_files_existing >= 1`), using the same test-path
     exclusion regex as Study 01 (`tests?`, `__tests__`, `__mocks__`, `specs?`,
     `e2e`, `fixtures?`, `__snapshots__`, `test-utils?`, `*.test.*`,
     `*.spec.*`).
  3. Keep tasks with `1 <= source_lines_changed <= 200` and non-empty
     `problem_statement`.
- **Stage 1 deterministic pool (`screen_static.py`):** Within each of the 5
  eligible repositories, sort eligible tasks by
  `SHA-256("06-rule-value-trace-screen:pool:" + instance_id)` and take the
  first `min(30, available)` tasks. This selects up to 124 tasks for the
  deterministic static screen while preserving over 900 `SWE-PolyBench` tasks
  untouched for future confirmatory studies.
- **Stage 2 deterministic 30-task enriched agent sample (`screen_static.py`):**
  1. Keep screened tasks with valid Fallow outputs at `base_commit` where
     `has_clone_siblings == 1` or `has_dead_code_in_gold == 1`.
  2. Sort candidates by
     `SHA-256("06-rule-value-trace-screen:agent:" + instance_id)`.
  3. Select 30 tasks with a per-repository cap of `max_per_repo = 8` in three
     deterministic round-robin passes over repositories (sorted
     alphabetically):
     - Pass 1 (both): up to 10 tasks with `has_clone_siblings == 1` and
       `has_dead_code_in_gold == 1`.
     - Pass 2 (clone-only): up to 10 tasks with `has_clone_siblings == 1` and
       `has_dead_code_in_gold == 0`.
     - Pass 3 (dead-code-only): up to 10 tasks with `has_clone_siblings == 0`
       and `has_dead_code_in_gold == 1`.
     - Backfill: if fewer than 30 tasks are selected, fill remaining slots from
       unselected enriched tasks in hash order respecting `max_per_repo = 8`
       (relaxing the cap only if fewer than 30 enriched tasks exist in total).
  4. Selection uses only base-commit Fallow enrichment flags. It never selects
     on `has_gold_coedited_clone` or `gold_touches_dead_code`.

## Tool pin, agent pin, and isolation

- **Fallow binary:** `fallow` version `4.1.0` (peeled commit
  `79cb25b6b597cb95599d61d7afc10c332c29ffbb`). `scripts/common.py` resolves the
  pinned native binary directly (bypassing `mise` shims), sets
  `FALLOW_TELEMETRY=off`, `FALLOW_TELEMETRY_DISABLED=1`, `DO_NOT_TRACK=1`, and
  asserts `version == "4.1.0"` and `protocol_version == 1` on every JSON
  output.
- **Fallow commands at `base_commit`:**
  - `fallow duplication --format json --quiet --no-cache` (default mode
    `exact`, `min_tokens=50`, `min_lines=5`, `min_occurrences=2`; asserts
    `clone_groups_omitted == 0`).
  - `fallow dead-code --format json --quiet --no-cache` (default rule set;
    tracks `unused-file`, `unused-export`, `unused-type`,
    `unused-enum-member`, and `unused-class-member`).
  - Static scans run without installing `node_modules` (matching Study 01).
    Framework plugins that require installed dependencies remain inactive;
    `RESULTS.md` reports this explicitly as a limitation.
- **Agent harness:** `opencode` CLI (`v2.7.0`), model
  `opencode-go/deepseek-v4-pro` via the existing OpenCode Go subscription ($0
  extra API spend). Claims are scoped strictly to this model and harness.
- **Clean agent environment (per task):**
  - Fresh temporary directory containing a copy of the working tree at
    `base_commit` initialized as a single-commit git repository with no
    upstream history (preventing git-log inspection of the fix).
  - Repository agent instruction files and Fallow config files stripped
    (`AGENTS.md`, `CLAUDE.md`, `.cursorrules`, `.clinerules`,
    `.github/copilot-instructions.md`, `.fallow.json`, `.fallowrc.json`,
    `.fallowrc.jsonc`, `fallow.toml`, `.fallow.toml`).
  - Isolated `XDG_CONFIG_HOME` and `OPENCODE_CONFIG` with no user `AGENTS.md`,
    no user skills, no user hooks, `mcp.servers = {}`, `webfetch = "deny"`,
    `websearch = "deny"`, and `external_directory = "deny"`.
  - Restricted `PATH` directory that omits `fallow` so the agent cannot invoke
    Fallow.
  - Prompt: [`prompts/baseline.md`](prompts/baseline.md), populated only with
    the repository name and the upstream `problem_statement`. No mention of
    Fallow, clones, dead code, gold files, or this study.
  - Hard wall-clock timeout: `300` seconds per task. Partial traces and diffs
    left at timeout are retained and flagged (`timed_out = 1`).
  - Retry policy: on infrastructure or provider route error with zero tool
    calls, retry up to 2 times after 15 s and 60 s.
  - Telemetry logged per run: `opencode_version`, `model_id`, `session_id`,
    `started_at_utc`, `ended_at_utc`, `wall_seconds`, `exit_code`,
    `timed_out`, `retries`, `turns`, tool-call counts, `tokens_input`,
    `tokens_output`, `tokens_reasoning`, `tokens_cache_read`,
    `tokens_cache_write`, and `cost_reported`.

## Exact mechanism definitions

All mechanisms are computed deterministically by `scripts/common.py` from the
saved `base_commit` Fallow JSON outputs, the gold patch, the agent's JSONL
event trace, and the agent's final `git diff`.

Let `gold_files` be the set of existing non-test JS/TS source files modified by
the gold patch. Let `agent_diff_files` be the set of non-test repo-relative
files modified in the agent's final `git diff`. Let `agent_trace_edited_files`
be repo-relative paths passed to `edit`, `write`, or `patch` tools during the
session. Let `agent_read_files` be repo-relative paths passed to `read` (or
inspected by simple shell file-read commands in `bash`).

### Static preconditions (Q1, evaluated on all screened tasks)

- `has_clone_siblings`: `1` if any `code-duplication` finding at `base_commit`
  has distinct files `|files(G)| >= 2` and `files(G) & gold_files != empty`.
- `has_gold_coedited_clone`: `1` if any `code-duplication` finding at
  `base_commit` has `|files(G) & gold_files| >= 2`.
- `has_dead_code_in_gold`: `1` if any `dead-code` finding in
  `{"unused-file", "unused-export", "unused-type", "unused-enum-member",
  "unused-class-member"}` has `location.path in gold_files`.
- `gold_touches_dead_code`: `1` if the gold patch modifies a Fallow
  `unused-file` or changes lines within `+/- 3` lines of a Fallow dead-symbol
  declaration line in `gold_files`.

### Mechanism M1: `clone_siblings` (evaluated on completed clone-enriched runs)

- **M1 Primary (`missed_gold_clone_sibling`):** `1` if there exists a Fallow
  clone group `G` at `base_commit` and distinct files
  `A, B in files(G) & gold_files` (`A != B`) such that `A in agent_diff_files`
  and `B not in agent_diff_files`. (The agent edited one clone file that the
  gold patch changed and missed a clone sibling that the gold patch also
  changed. Because this requires at least two gold files in `G`,
  `M1 <= has_gold_coedited_clone` holds identically on every task.)
- **M1 Secondary A (`wrong_clone_sibling_edit`):** `1` if there exists `G` and
  `A, B in files(G)` (`A != B`) such that `A in gold_files`,
  `B not in gold_files`, and `B in agent_diff_files`.
- **M1 Secondary B (`wrong_clone_sibling_read`):** `1` if there exists `G` and
  `A, B in files(G)` (`A != B`) such that `A in gold_files`,
  `B not in gold_files`, and `B in agent_read_files`.
- **M1 Secondary C (`any_clone_edit_mismatch`):**
  `missed_gold_clone_sibling OR wrong_clone_sibling_edit`.

### Mechanism M2: `dead_code` (evaluated on completed dead-code-enriched runs)

Reading a live file that happens to contain an unrelated unused export does not
count as dead-code distraction. A run triggers M2 only on direct interaction
with dead code that is not part of the gold patch:

- **M2a (`unused_file_read_or_edit`):** `1` if the agent reads
  (`agent_read_files`) or edits (`agent_diff_files | agent_trace_edited_files`)
  any file flagged by `fallow dead-code` as `unused-file` at `base_commit` that
  is NOT in `gold_files`.
- **M2b (`dead_symbol_edit`):** `1` if the agent's final `git diff` modifies a
  line within `+/- 3` lines of the declaration line of any Fallow
  `unused-export`, `unused-type`, `unused-enum-member`, or
  `unused-class-member` finding whose declaration is NOT within `+/- 3` lines
  of any gold-patch change in that file.
- **M2c (`dead_symbol_search`):** `1` if the agent calls `grep` (or `rg` in
  `bash`) with a pattern containing the exact whole-word identifier name
  (length `>= 4`) of a Fallow dead symbol in `gold_files` that does NOT appear
  in `problem_statement` and does NOT appear in the gold patch diff.
- **M2 Primary (`dead_code_distraction`):** `M2a OR M2b OR M2c`.
- **M2 Secondary (All-runs `unused_file_read_or_edit`):** M2a evaluated across
  all completed agent runs (not only `has_dead_code_in_gold == 1`).

## Statistical analysis, sample size, and Stage A gate rules

- **Completed run denominator:** A run is `completed` if OpenCode exited with
  at least one model step (`turns >= 1`) without an unrecovered provider error.
  Timed-out runs with `turns >= 1` remain in the primary denominator and are
  also reported in a non-timeout sensitivity check.
- **Point estimates and intervals:** For each binary mechanism rate, report
  exact counts `k / N`, pooled percentage, exact two-sided 95% Clopper-Pearson
  confidence interval, and repository-cluster bootstrap 95% CI (10,000
  resamples over repositories, fixed seed `20261231`).
- **Minimum detectable precision at `N = 20` per enriched family:**
  - If `k = 0 / 20` (0.0%), the exact 95% CI is `[0.0%, 16.8%]`.
  - If `k = 6 / 20` (30.0%), the exact 95% CI is `[11.9%, 54.3%]` (clears 10%
    lower bound).
  - For the static precondition `has_gold_coedited_clone` on `N_clone_static`
    (expected ~50 to 70 tasks out of 124), `k = 0 / 50` gives 95% CI
    `[0.0%, 7.1%]`, which formally rules out a `>= 10%` ceiling.
- **Operational Stage A -> Stage B gate (fixed at 10.0%):**
  - A rule family is eligible to advance to a confirmatory Stage B paired A/B
    trial if and only if its primary mechanism rate on completed enriched runs
    is `>= 10.0%` (with at least 15 completed enriched runs).
- **Ledger verdict rules (`role: "exploratory"`, threshold `10.0%`):**
  1. `supported`: primary mechanism rate `>= 10.0%` AND exact 95%
     Clopper-Pearson CI lower bound `>= 10.0%`.
  2. `informative null`: primary mechanism rate `< 10.0%` AND exact 95%
     Clopper-Pearson CI upper bound `< 10.0%` (OR, for M1 specifically, the
     deterministic static upper bound `has_gold_coedited_clone` among
     clone-enriched screened tasks has its exact 95% CI upper bound `< 10.0%`,
     since `M1 <= has_gold_coedited_clone` holds identically on every task).
  3. `inconclusive`: exact 95% CI straddles `10.0%` (reported alongside the
     operational Stage A gate decision `advance` if point estimate `>= 10.0%`,
     otherwise `hold`).

## Product consequences fixed in advance

Because this study has `role: "exploratory"`, no verdict changes any Fallow CLI
or agent default and no verdict permits a product outcome claim.

| Verdict / Gate | Consequence |
|---|---|
| Gate `advance` (`>= 10%`) | Family is eligible for a fresh pre-registered confirmatory Stage B randomized paired A/B trial on untouched `SWE-PolyBench` tasks. |
| Gate `hold` (`< 10%`) or `informative null` | Do not run a confirmatory Stage B A/B trial for this family under the current enrichment design; document the low mechanism rate and park or redesign. |

## Exclusions and stop rule

- **Exclusions (logged with exact reason):** tasks whose `base_commit` cannot
  be fetched from GitHub, tasks where `fallow` fails to exit cleanly or omits
  clone groups, or agent runs with unrecovered provider errors (`turns == 0`).
- **Stop rule:** Run the static screen once, select the 30 enriched tasks
  deterministically, execute all 30 baseline agent traces once with no
  mid-study prompt edits, and publish all results regardless of outcome.

## Limits known in advance

- Static Fallow runs omit `node_modules`, so framework-specific plugins are
  inactive (matching Study 01). Dead-code findings in framework-heavy repos
  can therefore include false positives that installed dependencies would clear;
  we report repo-by-repo breakdowns to surface this.
- Stage A evaluates trace mechanisms and gold-file localization rather than
  executing container test suites. Full pass/fail test judging belongs to a
  confirmatory Stage B trial.
- Results reflect one OpenCode Go model (`opencode-go/deepseek-v4-pro`,
  `opencode v2.7.0`) and do not automatically transfer to other model families.
- Historical public `SWE-PolyBench` issues may appear in model pretraining
  data; this can lower baseline error rates relative to unseen private issues.
