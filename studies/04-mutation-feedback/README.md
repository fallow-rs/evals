# Study 04: Mutation feedback for agent-written tests

This randomized, paired study tests whether surviving mutants from
`fallow mutation` help a coding agent to write tests that detect more real,
historical bugs than an equal round of self-review.

Status: draft pre-registration. No agent run has started. Read
[`PREREGISTRATION.md`](PREREGISTRATION.md) first.

- [`prompts/`](prompts): the exact prompts of both arms.
- [`harness.json`](harness.json): model, limits, seed, and resources.
- [`data/corpus_selection.json`](data/corpus_selection.json): the pinned
  repositories.
- [`scripts/select_corpus.py`](scripts/select_corpus.py): the selection rule.
- [`scripts/power.py`](scripts/power.py): the sample size simulation.
