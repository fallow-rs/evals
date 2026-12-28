# Study 02: Dead-code lifecycle and dependency hygiene

This deterministic, zero-LLM study follows Fallow 4.0.1 dead-code findings
forward across 180 days of real repository history on the eight pinned
`held_out` repositories from [`ledger/corpus.json`](../../ledger/corpus.json),
and measures the mechanical footprint and OSV advisory exposure of unused
dependencies at `T1`.

Read [`PREREGISTRATION.md`](PREREGISTRATION.md) first. It was committed,
pushed, and tagged as a GitHub release (`prereg/02-dead-code-lifecycle`) before
any measurement ran on the held-out corpus.

## Reproduce

1. Ensure `fallow` 4.0.1 (`e36b983adf074a1382fb1041fa1a40068986a69d`) is on
   `PATH` (or pass `--fallow-bin`).
2. Run measurement and analysis:

```sh
python3 studies/02-dead-code-lifecycle/scripts/measure.py --work-dir work/study02
python3 studies/02-dead-code-lifecycle/scripts/analyze.py
```

`work/` is ignored by git. Derived per-finding and per-repository tables live
in `data/`, and model outputs live in `results/`.
