# Study 04: Mutation survivor base rate on fixed lines versus same-file random lines

This study supplies a paired same-file base rate for `fallow`'s public
`benchmarks/mutation-signal.json` ledger ("Fact (a) has no base rate"). At the
parent commit (`fix^`) of historical bug-fix commits from the pinned
`TanStack/oracles` corpus, it compares `fallow 4.1.0 mutation` survivor rates
on lines later modified by the fix against randomly sampled non-fixed
executable mutable lines of the exact same source files in one paired mutation
run.

## Files

- [`PREREGISTRATION.md`](PREREGISTRATION.md): frozen protocol, selection rule,
  paired estimands, statistical tests, and product consequences.
- [`RESULTS.md`](RESULTS.md): measured results, selective attrition analysis,
  diagnostics, limits, and deviations.
- [`study.json`](study.json): pinned `fallow` version (`4.1.0`, peeled commit
  `79cb25b6b597cb95599d61d7afc10c332c29ffbb`), corpus link, and frozen SHA-256
  hashes.
- [`scripts/measure.py`](scripts/measure.py): deterministic zero-LLM runner
  that selects commits, builds paired synthetic diffs, executes `fallow 4.1.0
  mutation`, runs external Fact (c) `fail-to-pass` checks, and writes CSVs.
- [`scripts/analyze.py`](scripts/analyze.py): Python 3.10+ stdlib-only analysis
  script that validates data invariants and computes H1, H2, H3,
  project-cluster bootstrap intervals, cluster sign-flip p-values,
  Holm-Bonferroni adjustments, and diagnostics.
- `data/`: `projects.csv`, `commits.csv`, `files.csv`, `mutants.csv`, and
  `mutation_signal_v355_ref.csv`.
- `results/`: `summary.json` and `summary.md`.

## Reproduce analysis

```sh
python3 studies/04-mutation-base-rate/scripts/analyze.py \
  --data-dir studies/04-mutation-base-rate/data \
  --results-dir studies/04-mutation-base-rate/results
```
