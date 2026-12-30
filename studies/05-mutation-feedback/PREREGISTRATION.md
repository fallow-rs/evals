# Pre-registration: mutation feedback for agent-written tests (Study 05)

Date: 2026-12-29. Status: draft. This document takes effect when it is tagged as
a GitHub release (`prereg/05-mutation-feedback`). No agent run on the corpus
starts before that tag. Changes after the tag go to an append-only `Deviations`
section in `RESULTS.md`, with a number, a date, the reason, and whether outcomes
were known.

The scripts in [`scripts/`](scripts) implement the rules below: `qualify.py`,
`manifest.py`, `run.py`, `judge.py`, and `analyze.py`. The image in
[`container/`](container) runs all project code. `study.json` records the SHA-256
of each prompt, script, data file, container file, and of `harness.json` before
the tag.

## Question

A coding agent writes tests for a source file. It then gets one more round to
improve them. Do the tests detect the behavior change of a historical bug fix
more often when that round starts from the open mutants of `fallow mutation`,
compared with a round of self-review?

The study estimates the effect of the feedback as a whole. It does not compare
Fallow with other mutation tools. It does not measure all bugs in a file.

## Disclosures

- Fallow designs, pays for, and runs this study.
- Fallow ran internal pilots on this topic (see the file-drawer register in
  [`GOVERNANCE.md`](../../GOVERNANCE.md)). The pilots informed the arms. They
  scored tests with Fallow itself, so they are not evidence for this question.
- The precision ledger has no row for open mutants. Some of them are equivalent
  mutants that no test can kill. This study runs under the rule for feedback
  interventions in `GOVERNANCE.md`, which limits its consequences.
- The result of [Study 04](../04-mutation-base-rate/RESULTS.md) was known before
  the tag of this study, but after this design was written. On other repositories,
  lines that a fix changed did not have more open mutants than other lines of the
  same file (-4.7 percentage points, 95% interval -13.6 to 4.8). An open mutant
  thus does not show where a bug is. The design did not change after that result.

## Design

Randomized, paired, two arms. The two arms share round 1.

1. **Round 1 (shared).** The agent gets [`prompts/round-1.md`](prompts/round-1.md)
   and writes tests for the target files.
2. **Snapshot.** The harness stops the agent and stores the workspace and the
   session. It records a hash of both.
3. **Mutation run.** `fallow mutation` runs on the task tree plus the test files
   of round 1, in a separate container that is then deleted. No report or cache
   enters an agent workspace.
   Fallow starts in the directory of the test command.
4. **Round 2, two forks.** Each fork starts from the snapshot with `claude
   --resume <session> --fork-session`. The harness checks the hashes.
   - Control: [`prompts/round-2-control.md`](prompts/round-2-control.md).
   - Treatment: [`prompts/round-2-treatment.md`](prompts/round-2-treatment.md),
     the same request plus the list of open mutants.

The round 1 prompt already asks for tests that fail on a wrong operator,
constant, condition, or call. The control is therefore a strong plain baseline.

Each task has 3 replicates, each with its own round 1. The treatment fork runs
first when the first byte of SHA-256(`20261229:<task>:<replicate>`) is even. Both
forks of a pair start within one hour and on the same UTC day. If they do not, the
harness repeats both forks from the snapshot, up to 2 times, and discards the
earlier forks unjudged. After that, the pair is missing.

Both arms have the same model, tools, turn limit, and time limit per round
([`harness.json`](harness.json)). The treatment also gets more context and the
compute time of the mutation run. Both are reported as costs of the treatment.

## Agent and environment

- The writer is Claude Haiku 5.5 (`claude-haiku-5-5`) in Claude Code. The CLI
  version is recorded per run and does not change during the study. Claims are
  limited to this model and harness.
- Each fork runs in its own container with a clean home directory. There are no
  user settings, hooks, skills, plugins, MCP servers, or session memory. Agent
  instruction files and agent settings of the repository are removed in both arms.
- Web tools are off. The container reaches only a gateway that forwards requests
  to the model API. Only the gateway holds the credential. It refuses other models and the
  server features of the API that read the internet, such as web search. The fix, its tests, and
  the study files are never in the container.
- The workspace is a new Git repository with one commit and no upstream history.
- The agent has no Fallow binary. No prompt names Fallow, a bug, or a study.
- Fallow: version `4.1.0`, commit `79cb25b6b597cb95599d61d7afc10c332c29ffbb`.
- Each run logs the CLI version, model ID, provider, UTC start and end, fork
  order, turns, and input, output, and cache tokens.

## Corpus

### Repositories

[`data/corpus_selection.json`](data/corpus_selection.json) pins 24 primary and 12
reserve repositories, each at its default-branch commit of 2026-12-29.

1. The screen took the public JavaScript and TypeScript repositories that the
   GitHub search API returned on 2026-12-29 for these queries:
   `language:<JavaScript|TypeScript> stars:<5000..9000|9001..20000|>20000>
   pushed:>2026-12-01 archived:false`, sorted by stars, at most 500 per query.
2. A repository is eligible with Vitest 4.1 to 5 in the root `package.json` or
   `pnpm-workspace.yaml`, an open-source license, and at most 200 MB (GitHub
   size). [`data/repository_screen.csv`](data/repository_screen.csv) has the
   values and the result for each repository.
3. 9 eligible repositories of earlier Fallow work were removed. They are not in
   the file.
4. The others are sorted by the SHA-256 of `04-mutation-feedback:<owner>/<name>`.
   The study had number 04 when it selected the corpus. The string stays, so that
   the selection stays.
5. A repository with at least 30 candidate commits is kept. The first 24 are
   primary. The next 12 are reserves, in order.

[`scripts/select_corpus.py`](scripts/select_corpus.py) checks steps 4 and 5
against the pinned commits. Steps 1 and 2 are a dated snapshot and cannot be
repeated exactly. No Fallow result and no agent result was read for any of these
repositories during the selection.

### Candidate commits

A candidate is a first-parent, non-merge commit that meets each condition:

- its committer date is `2026-07-01T00:00:00Z` or later;
- its subject starts with `fix`, `fixes`, `fixed`, or `fixing`;
- it changes 1 to 3 source files, at least one `*.test.*` or `*.spec.*` file, and
  at most 30 files in total.

### Tasks

A task is one candidate that qualifies. The harness builds two trees, and uses
only these two trees for qualification, agent runs, and judging:

- the **buggy tree** is the parent of the fix;
- the **fixed tree** is the parent plus only the source files of the fix.

Agent instruction files and agent settings are removed from both trees.

The harness visits the candidates of a repository in the order of the SHA-256 of
`04-mutation-feedback:<sha>`. It keeps the first 10 that meet each condition:

1. All changed source and test files have the same nearest directory with a
   `package.json`. This directory is the package.
2. The dependencies of the parent install from its lockfile with install scripts
   off. This is the only step in which project files have internet access.
3. The source change is at most 100 added plus removed lines. The changed files
   are ES modules, and they export the same names in both trees, as Oxc parses
   them.
4. The Vitest suite of the package passes 3 of 3 times on both trees, and each run
   takes at most 5 minutes with 4 CPU cores. The existing tests thus miss the
   change.
5. With the test files of the fix added, at least one test case passes 3 of 3
   times on the fixed tree and has a valid failure (see "Judge") 3 of 3 times on
   the buggy tree. A fix that needs other changed files for this is rejected.

The suite is `vitest run` in the directory of the package. When only the
repository root has a Vitest or Vite configuration, the command starts there with
the package as the filter. The harness turns off
retries, repeats, coverage, and snapshot updates for each project of the workspace. A project with its own Vitest test
runner fails condition 4.

Qualification runs on a host without other load, because some suites depend on
time. It runs no agent and no Fallow command. The study publishes both tree
hashes per task, and each rejected candidate with its first failed condition.

A repository with fewer than 5 tasks is replaced by the next reserve.
`manifest.py` then writes the task list, and `run.py` accepts no other tasks.
Replacement ends before the first agent run. The target is 240 tasks. When fewer
than 180 tasks or 18 repositories qualify after all reserves, the study is
`abandoned`, and the ledger records the reason.

### What the agent sees

The agent gets the fixed tree. The prompt names the changed source files and the
Vitest command of the package. It does not say that they had a bug or which lines
changed.

## Mutation feedback

```sh
fallow mutation <target files> --allow-dirty --format json --quiet \
  --no-cache --max-mutants 150 --time-budget 10m --concurrency 4 -o <report>
fallow mutation tasks --report <report> --format json --quiet
```

The treatment prompt lists the first 40 entries of `tasks`, in the order of the
command. Each entry has the file, the line, the status, `original_lines`, and
`mutated_lines`. A `partial` report is used as it is. When the run fails or the
list is empty, the treatment fork gets the control prompt and stays in the
treatment arm. The study reports how often this occurs.

## Judge

**Primary outcome:** `detected`, 1 or 0 per replicate and arm.

The judge is the historical fix, not Fallow. The harness copies the files that the
agent added or changed into clean copies of both trees. It copies only test files,
their snapshots, and files in test directories (`test`, `tests`, `__tests__`,
`__mocks__`, `fixtures`, `e2e`). It drops all other agent changes, also the
removal of a file. Vitest runs only the copied test files, with retries,
repeats, and snapshot updates off. `detected` is 1 when both conditions are true:

1. All copied test files pass 3 of 3 times on the fixed tree, and each has at
   least one test case that passes.
2. At least one test case in these files has a valid failure 3 of 3 times on the
   buggy tree.

The original suite passes on both trees, so a case that fails on the buggy tree
is a case that the agent added or changed, directly or through a support file.

A test case is identified by its Vitest project, its file, its full title, and its
index among equal titles. A **valid failure** is an assertion failure, or an error
that the test body throws. A load, collection, hook, or worker failure and a
timeout are not valid failures. A test runner of the harness records the result of
the test body apart from hooks and cleanup. `test_judge.py` checks this on Vitest
4.0, 4.1, and 5.1. An error in a fixture that the test requests counts as an error
of the body.

A run is not valid evidence when it stops early, has an unhandled error, has a
test file that does not load, or has a repeated test case. When one of the 6 runs
is not valid evidence, `detected` is 0.

The judge script gets a random run ID and no arm label. It stores the failure
message of each case.

This outcome shows that a test sees the behavior change of the fix. A fix can
contain more than one change, so the study does not claim that the test describes
the bug.

**Secondary outcomes** (estimates with the primary interval method, no verdict):

1. `detected` without condition 1 for the other test cases of the submission.
2. Gains and losses of `detected` compared with the round 1 snapshot.
3. Share of the round 1 open mutants, matched by `mutant_id`, that the final tests
   kill. A timeout counts as a kill. It uses replicate 1 only. Mutants that have
   no match or no test result are reported apart. Fallow computes this value, so
   it is only a manipulation check.
4. Share of submissions that fail condition 1, and of test cases with different
   results in 3 runs on the fixed tree.
5. Added test lines, and added `@ts-expect-error`, `as any`, and module mocks.
6. Tokens, turns, and wall time per round, and CPU time of the mutation run.

The scripts keep the report of each judge run and the transcript of each agent
round, also of repeated rounds, for an audit.

## Statistical analysis

**Estimand.** For each task, take the mean difference (treatment minus control)
over its complete pairs. The estimate is the mean over tasks, with equal weight
per task, in percentage points. It applies to fixes that qualify: small,
reproducible fixes with a regression test in popular Vitest projects.

**Interval.** The 95% interval is cluster-robust by repository. For repository
`g`, `S_g` is the sum of its task means and `m_g` its number of tasks. With
`M = sum(m_g)`, `G` repositories, and estimate `d = sum(S_g) / M`:

`SE = sqrt(G / (G - 1) * sum((S_g - d * m_g)^2)) / M`

The interval is `d ± t(0.975, G - 1) * SE`. There is one primary comparison, so
there is no correction for multiple comparisons.

**Sensitivity analyses** (no verdict): a bootstrap over repositories, a sign-flip
test on `S_g`, a randomization test that swaps the arms within pairs, equal weight
per repository, each repository left out once, and tasks with a complete
mutation run in each replicate only.

**Missing pairs.** The task list gives the scheduled pairs. A pair is missing when
either arm has no result after the retries below, or when the session of a round
cannot be resumed. A task without a complete pair is excluded. The minimum of 180
tasks and 18 repositories applies again after the runs. Below it, the verdict is
`inconclusive`. When more than 5% of the pairs are missing, the analysis runs
again with each missing difference set to -1 and to +1. The verdict is
`inconclusive` unless both runs give the same verdict.

### Sample size

[`scripts/power.py`](scripts/power.py) simulates the full verdict with unequal
repository sizes, lost detections, failed mutation runs, and missing pairs. Each
simulated study has at least 180 tasks. The table gives the share of the studies
with the verdict `supported`.

| True effect | 24 repositories, 210 to 240 tasks | 20 repositories, 180 to 200 tasks |
|---|---|---|
| 0 points | 1% | 2% |
| 3.4 points | 57% | 50% |
| 4.5 points | 81% | 73% |
| 5.1 points | 89% | 83% |
| 6.2 points | 97% | 93% |

With no true effect, the verdict is `informative null` in 92% of the simulations
with 24 repositories and in 83% with 20. An abandoned study is not in the table.
The variances are assumptions, so these values are a guide.
The sample size does not change after the first run.

## Decision rules

The bounds are inclusive. Exactly one rule applies:

1. `informative null`: the interval is within -5 to +5 points.
2. `supported`: rule 1 does not apply, and the interval is above 0.
3. `contradicted`: rule 1 does not apply, and the interval is below 0.
4. `inconclusive`: all other results.

An `informative null` with an interval that excludes 0 is published with the note
"direction shown, below the smallest effect of interest".

## Failures and stop rule

- **Agent failure:** a run that reaches a limit is scored on the files that it
  left. A run without test changes scores 0.
- **Infrastructure failure:** an API error, a rate limit, or a host failure
  repeats that round from its snapshot, up to 3 times, after 1, 10, and 60
  minutes. A mutation run repeats in the same way, and the study reports its
  repeats. When the mutation run after round 1 has no result after the last
  repeat, the pair is missing. When a final mutation run has none, only the
  secondary outcome 3 is missing for that arm.
- **Interruption:** the harness stores each finished round at once. After an
  interruption it repeats only the round that did not finish. It never repeats a
  stored round. The study reports the number of interrupted sessions. The study reports each repeat by arm and reason.
- **Stop rule:** run all tasks one time and publish the result for each verdict.
  There is no interim analysis. The judge starts after the last agent run.
- **Pilot:** a harness test can use at most 2 repositories outside this corpus.
  They enter `ledger/corpus.json` as `tuning`.

## Product consequences fixed in advance

Each verdict gets a ledger row with a `decision_ref`.

| Verdict | Consequence |
|---|---|
| `supported` | No product claim and no default change yet. The result makes a replication on a separate corpus and a precision row for open mutants the next steps. |
| `informative null` | Mutation feedback stays opt-in in agent surfaces, with no outcome claim. |
| `contradicted` | The mutation skill stops the recommendation of the loop for new tests. The docs state the result. |
| `inconclusive` | No default change and no outcome claim. |
| `abandoned` | No default change. The ledger records the reason and the qualification counts. |

## Limits known in advance

- The tasks favor small and fast projects and fixes that came with a test.
- The model can know some of the repositories from its training data. Both arms
  share this effect.
- A historical fix is one of many possible changes to a file. Tests that miss it
  can still be useful.
- The treatment prompt is longer than the control prompt. The study does not
  separate the effect of the mutants from the effect of more context.
