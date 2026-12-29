# Study 03: Dead-code lifecycle and dependency hygiene (independent replication)

This deterministic, zero-LLM study replicates
[Study 02](../02-dead-code-lifecycle/README.md) on eight fresh, non-overlapping
`held_out` JS/TS repositories from [`ledger/corpus.json`](../../ledger/corpus.json)
using the same pinned `fallow` 4.0.1 binary. It tests whether the 180-day
resurrection (H1) and persistence (H2) findings from Study 02 replicate on an
independent corpus, and measures deduplicated mechanical dependency footprints
and OSV advisory exposure at `T1` (Q3).

Read [`PREREGISTRATION.md`](PREREGISTRATION.md) first. It was committed,
pushed, and tagged as a GitHub release (`prereg/03-dead-code-lifecycle-replication`)
before any measurement ran on the held-out corpus.

## Reproduce

1. Ensure `fallow` 4.0.1 (`e36b983adf074a1382fb1041fa1a40068986a69d`) is on
   `PATH` (or pass `--fallow-bin`).
2. Run measurement and analysis:

```sh
python3 studies/03-dead-code-lifecycle-replication/scripts/measure.py --work-dir work/study03
python3 studies/03-dead-code-lifecycle-replication/scripts/analyze.py
```

`work/` is ignored by git. Derived per-finding and per-repository tables live
in `data/`, and model outputs live in `results/`.
