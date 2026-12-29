# Study 04: Mutation feedback for agent-written tests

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
