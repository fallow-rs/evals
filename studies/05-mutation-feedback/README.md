# Study 05: Mutation feedback for agent-written tests

This randomized, paired study tests whether the open mutants of
`fallow mutation` help a coding agent to write better tests than a round of
self-review does. A test counts when it detects the behavior change of a
historical bug fix.

Status: draft pre-registration. No agent run has started. Read
[`PREREGISTRATION.md`](PREREGISTRATION.md) first.

- [`prompts/`](prompts): the exact prompts of both arms.
- [`harness.json`](harness.json): model, limits, seed, and resources.
- [`data/corpus_selection.json`](data/corpus_selection.json): the pinned
  repositories.
- [`data/repository_screen.csv`](data/repository_screen.csv): the screened
  repositories and the result for each.
- [`scripts/select_corpus.py`](scripts/select_corpus.py): the selection rule.
- [`scripts/power.py`](scripts/power.py): the sample size simulation.
- [`container/`](container): the image, the Vitest reporter of the judge, and the
  gateway to the model API.
- [`scripts/qualify.py`](scripts/qualify.py): finds the tasks and builds their
  trees.
- [`scripts/manifest.py`](scripts/manifest.py): replaces repositories with too few
  tasks and writes the task list.
- [`scripts/run.py`](scripts/run.py): runs the agent and the mutation tests.
- [`scripts/judge.py`](scripts/judge.py): scores the submissions without the arm.
- [`scripts/analyze.py`](scripts/analyze.py): computes the verdict.

## Run the study

The host needs Docker, Python 3.10 or later, and a Claude credential in
`CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`. `analyze.py` and `power.py` also
need numpy and scipy.

```sh
cd studies/05-mutation-feedback
docker build -t study05:base container
python3 scripts/test_judge.py
python3 scripts/qualify.py --work-dir ../../work/study05 --out data/qualification
python3 scripts/manifest.py --qualification data/qualification --out data/tasks.json
python3 scripts/run.py --tasks data/tasks.json --out ../../work/runs
python3 scripts/judge.py --tasks data/tasks.json --runs ../../work/runs --out ../../work/runs/judged.jsonl
python3 scripts/analyze.py --tasks data/tasks.json --runs ../../work/runs --judged ../../work/runs/judged.jsonl
```

Use a Docker host that nothing else cleans up. `docker system prune` removes the
task images, and the study cannot continue without them.

`run.py --stub <script>` runs a shell script in place of the agent, so a test of
the harness needs no model.
