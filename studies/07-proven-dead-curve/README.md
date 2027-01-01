# Study 07: False-dead curve of `get_proven_dead` and runtime `never_called`

This study measures the false-dead curve of Fallow Cloud's `get_proven_dead`
policy (static `unused` + runtime `never_called` + completeness gates) and
runtime-only `never_called` evidence on real containerized open-source Node.js
server applications instrumented with `@fallow-cli/beacon@0.19.0` and analyzed
with `fallow 4.1.0`.

Each application runs in a Docker container across a clean time split: normal
user/API traffic builds the observation window, and held-out rare-path traffic
(administrative actions, error paths, scheduled jobs, and graceful `SIGTERM`
shutdown) acts as the external judge.

## Files

- [`PREREGISTRATION.md`](PREREGISTRATION.md): frozen protocol, pinned corpus,
  containerized capture design, traffic models, hypotheses, and product
  consequences.
- [`study.json`](study.json): pinned `fallow` version (`4.1.0`, commit
  `79cb25b6b597cb95599d61d7afc10c332c29ffbb`), corpus links, and frozen SHA-256
  hashes.
- [`scripts/beacon-preload.mjs`](scripts/beacon-preload.mjs): Node.js preload
  wrapper that runs `@fallow-cli/beacon@0.19.0` in `transport: "fs"` mode with
  deterministic `SIGUSR2` phase flushes and `SIGTERM` shutdown capture.
- [`scripts/proven_dead_eval.py`](scripts/proven_dead_eval.py): stdlib-only
  reference implementation of the `get_proven_dead` completeness policy, traffic
  model curves (`uniform`, `skewed`, `sparse`), and exact statistical tests.
- [`scripts/measure.py`](scripts/measure.py): Docker build, `fallow 4.1.0`
  static analysis, live traffic driver, and `@fallow-cli/beacon` payload parser.
- [`scripts/analyze.py`](scripts/analyze.py): stdlib-only analysis script that
  validates committed CSVs and produces `results/summary.json`,
  `results/curve.csv`, and `results/summary.md`.
- [`scripts/test_pipeline.py`](scripts/test_pipeline.py): end-to-end synthetic
  container smoke test verifying `@fallow-cli/beacon`, `fallow 4.1.0`, `SIGUSR2`
  flushes, `SIGTERM` shutdown capture, completeness gating, and curve analysis.

## Reproduce analysis

```sh
python3 studies/07-proven-dead-curve/scripts/analyze.py \
  --data-dir studies/07-proven-dead-curve/data \
  --results-dir studies/07-proven-dead-curve/results
```
