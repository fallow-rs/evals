# Pre-registration: mutation feedback for agent-written tests (Study 04)

Date: 2026-12-29. This document takes effect when it is tagged as a GitHub
release (`prereg/04-mutation-feedback`). No agent run on the corpus starts
before that tag. Changes after the tag go to an append-only `Deviations`
section in `RESULTS.md`, with a number, a date, the reason, and whether
outcomes were known.

## Question

A coding agent writes tests for a source file. It then gets one more round to
improve them. Do the tests detect more real, historical bugs when that round
starts from the surviving mutants of `fallow mutation`, compared with an equal
round of self-review?

The study estimates the effect of the feedback. It does not compare Fallow with
other mutation tools, and it does not measure the effect of tests in general.

## Disclosures

- Fallow designs, pays for, and runs this study.
- Fallow ran internal pilots on this topic (see the file-drawer register in
  [`GOVERNANCE.md`](../../GOVERNANCE.md)). The pilots informed the arms. They
  scored tests with Fallow itself, so they are not evidence for this question.
  Their repositories are excluded here.
- The precision ledger has no row for surviving mutants. Some survivors are
  equivalent mutants that no test can kill. Study 04 therefore cannot make
  mutation feedback eligible for default inclusion on its own. See
  "Product consequences".

## Design

Randomized, paired, two arms. The two arms share round 1.

1. **Round 1 (shared).** The agent gets [`prompts/round-1.md`](prompts/round-1.md)
   and writes tests for the target files.
2. **Fork.** The harness copies the workspace and forks the agent session. Both
   arms start round 2 from the same files and the same conversation.
3. **Round 2, control.** The agent gets
   [`prompts/round-2-control.md`](prompts/round-2-control.md): find behavior that
   the tests do not protect, and add tests.
4. **Round 2, treatment.** The harness runs `fallow mutation` on the workspace
   after round 1. The agent gets
   [`prompts/round-2-treatment.md`](prompts/round-2-treatment.md): the same
   request, plus the list of surviving and uncovered mutants.

The round 1 prompt already asks for tests that fail on a wrong operator,
constant, condition, or call. The control is therefore a strong plain baseline,
not a naive prompt.

The agent never runs Fallow and does not know that the study is about Fallow or
about bug detection. Each task has 3 replicates, each with its own round 1. The
order of the two forks is random per replicate (seed `20261229`), and both forks
run in the same hour.

### Equal budget

[`harness.json`](harness.json) fixes the budget. Both arms have the same model,
tools, turn limit, and time limit per round. Tokens, turns, and wall time are
reported per arm. The CPU time of the mutation run is reported as a cost of the
treatment.

## Agent and environment

- The writer is Claude Haiku 5.5 (`claude-haiku-5-5`) in Claude Code. The exact CLI version is recorded per run
  and does not change during the study.
- Claims are limited to this model and harness.
- Each run uses a container with a clean home directory: no user settings, hooks,
  skills, plugins, or MCP servers. Web tools are off. The container reaches only
  the model API.
- The workspace is a new Git repository with one commit. It has no upstream
  history, remote, or commit message.
- Fallow: version `4.1.0`, commit `79cb25b6b597cb95599d61d7afc10c332c29ffbb`.

## Corpus

### Repositories

[`data/corpus_selection.json`](data/corpus_selection.json) pins 24 primary and 12
reserve repositories, each at its default-branch commit of 2026-12-29.
[`scripts/select_corpus.py`](scripts/select_corpus.py) applies this rule:

1. Take the public JavaScript and TypeScript repositories that the GitHub search
   API returned on 2026-12-29 for at least 5,000 stars and a push after
   2026-12-01. The API returns at most 500 per star band in this query.
2. Keep a repository with Vitest 4.1 to 5 in the root `package.json` or
   `pnpm-workspace.yaml`, an open-source license, and a size of at most 200 MB.
3. Remove each repository of an earlier Fallow experiment or precision corpus.
4. Sort by the SHA-256 of `04-mutation-feedback:<owner>/<name>`.
5. Keep a repository with at least 30 candidate commits. The first 24 are
   primary. The next 12 are reserves, in order.

No Fallow result and no agent result was read for any of these repositories
during the selection.

### Tasks

A task is one historical bug fix. A candidate commit meets each condition:

- a first-parent, non-merge commit from 2026-07-01 up to the pinned commit;
- a subject that starts with `fix`, `fixes`, `fixed`, or `fixing`;
- 1 to 3 changed source files, at least one changed test file, and at most 30
  changed files.

For a task, the **fixed version** is the fix commit, and the **buggy version** is
the fix commit with its changed source files restored from the parent. The
harness visits the candidates of a repository in the order of the SHA-256 of
`04-mutation-feedback:<sha>` and keeps the first 10 that qualify:

1. The dependencies install from the lockfile with install scripts off.
2. The source diff is at most 100 changed lines, and it adds or removes no
   exported name.
3. After removal of the test changes of the fix, the test suite of the package
   passes 3 of 3 times on both versions. The existing tests thus miss the bug.
4. The original tests of the fix pass 3 of 3 times on the fixed version and fail
   3 of 3 times on the buggy version. The bug is thus observable.
5. The test suite of the package takes at most 5 minutes with 4 CPU cores.

Qualification runs no agent and no Fallow command. Each rejected candidate is
published with its reason.

A repository with fewer than 5 qualified tasks is replaced by the next reserve.
Replacement ends before the first agent run. The target is 240 tasks. When fewer
than 180 tasks or 18 repositories qualify after all reserves, the study is
`abandoned`, and the ledger records the reason.

### What the agent sees

The workspace is the fixed version without the test changes of the fix. Changed
files that are not source files (for example a changelog) are restored from the
parent, because they can describe the bug. The prompt names the changed source
files. It does not say that they had a bug or which lines changed.

## Mutation feedback

After round 1, the harness runs this command on the target files:

```sh
fallow mutation <target files> --allow-dirty --format json --quiet \
  --no-cache --max-mutants 150 --time-budget 10m --concurrency 4
```

The treatment prompt lists at most 40 mutants with status `survived` or
`no_coverage`, in the rank order of the report: file, line, original text,
changed text, and status. When the run fails or lists no mutant, the treatment
fork gets the control prompt. That replicate stays in the treatment arm.

## Outcome and judge

**Primary outcome:** `detected`, 1 or 0 per replicate and arm.

The judge is the historical bug, not Fallow. The harness copies the test files
that the agent added or changed, and their snapshots, into clean checkouts of
both versions. All other agent changes are dropped. `detected` is 1 when at least
one test case passes 3 of 3 times on the fixed version and fails 3 of 3 times on
the buggy version. A test file that does not load on the buggy version is not a
detection.

The judge script gets a random run ID and no arm label.

**Secondary outcomes** (estimates with intervals, no verdict):

1. `detected` for the replicates where round 1 did not detect the bug.
2. Share of the round 1 survivors that the final tests kill, on replicate 1 only.
   Fallow computes this value, so it is only a manipulation check.
3. Test cases that fail on the fixed version, and test cases that give different
   results in 3 runs.
4. Added test lines, and added `@ts-expect-error`, `as any`, and module mocks.
5. Tokens, turns, and wall time per round, and CPU time of the mutation run.

## Statistical analysis

- **Estimand:** the mean over tasks of the difference in detection rate
  (treatment minus control) over the 3 replicates, in percentage points.
- **Interval:** 95% percentile bootstrap that resamples repositories
  (`B = 10,000`, seed `20261229`).
- **Test:** two-sided sign-flip permutation test on the repository totals
  (100,000 draws, same seed).
- **Multiple comparisons:** one primary test, so no correction.
- **Sensitivity:** equal weight per repository, tasks with a complete mutation
  run only, and tasks where round 1 did not detect the bug in any replicate.

### Sample size

[`scripts/power.py`](scripts/power.py) simulates 24 repositories with 10 tasks and
3 replicates. It assumes that the control detects about half of the bugs.

| True effect | Chance that the interval excludes 0 |
|---|---|
| 3.6 points | 78% |
| 4.8 points | 95% |
| 6.5 points | over 99% |

With no true effect, the interval stays within -5 to +5 points and includes 0 in
92% of the simulations. It excludes 0 in 7%, more than the nominal 5%, so a
`supported` or `contradicted` verdict also needs the permutation test. The assumptions about the variance are not measured, so
these values are a guide. The sample size does not change after the first run.

## Decision rules

Apply the first rule that matches:

1. `supported`: the interval is above 0 and p < 0.05.
2. `contradicted`: the interval is below 0 and p < 0.05.
3. `informative null`: the interval is within -5 to +5 points.
4. `inconclusive`: all other results.

A `supported` result with an estimate below 5 points is published with the note
"below the smallest effect of interest".

## Exclusions, failures, and stop rule

- **Agent failure:** a run that reaches a limit is scored on the files that it
  left. A run with no test files scores 0.
- **Infrastructure failure:** an API error, a rate limit, or a host failure
  repeats the round from its start, up to 3 times. After that, the replicate is
  dropped in both arms and reported.
- **Other exclusions:** none after the first agent run.
- **Stop rule:** run all qualified tasks one time and publish the result for each
  verdict. The analysis starts after the last run. There is no interim analysis.
- **Pilot:** a harness test can use at most 2 repositories outside this corpus.
  They enter `ledger/corpus.json` as `tuning`.

## Product consequences fixed in advance

| Verdict | Consequence |
|---|---|
| `supported` | Fallow docs can state the measured effect for this model, with a link to the ledger row. A replication on a separate corpus and a precision row for surviving mutants come before any default inclusion. |
| `informative null` | Mutation feedback stays opt-in in agent surfaces. The docs make no claim that it helps agents to find more bugs. |
| `contradicted` | The mutation skill no longer recommends the loop for new tests. The rule docs state the result. |
| `inconclusive` | No default change and no outcome claim. |

## Limits known in advance

- The bugs come from popular open-source projects that use Vitest and wrote a test
  for the fix. Other projects can differ.
- The model can know some of the repositories from its training data. Both arms
  share this effect.
- A historical bug is one of many possible bugs in a file. Tests that miss it can
  still be useful.
- The treatment prompt is longer than the control prompt. The study measures the
  feedback as a whole, not the reason for its effect.
