# Study 07: False-dead curve of `get_proven_dead` and runtime `never_called` (abandoned)

**Status: `abandoned` (confirmatory verdicts withdrawn after independent
cross-family audit).** Read [`RESULTS.md`](RESULTS.md) for the full audit
findings, preserved diagnostic capture, and complete deviation chronology.

This study attempted to measure the false-dead curve of Fallow Cloud's
`get_proven_dead` policy (static `unused` + runtime `never_called` +
completeness gates) and runtime-only `never_called` evidence on three
containerized open-source Node.js server applications (`uptime-kuma`,
`audiobookshelf`, and `node-red`) instrumented with `@fallow-cli/beacon@0.19.0`
and analyzed with `fallow 4.1.0`. An independent audit before freezing found
that `uptime-kuma` never authenticated its admin/cron workloads (Better Auth
API mismatch) and `audiobookshelf` never executed its `SIGINT` shutdown handler
(intercepted `SIGTERM`), leaving only 1 of 3 applications completing all phases
cleanly and failing the pre-registered 2-application stop rule.

## Files

- [`PREREGISTRATION.md`](PREREGISTRATION.md): frozen protocol, pinned corpus,
  containerized capture design, traffic models, hypotheses, and stop rule.
- [`RESULTS.md`](RESULTS.md): abandonment disposition, all high- and
  medium-severity audit findings, preserved diagnostic capture, and complete
  UTC deviation chronology.
- [`study.json`](study.json): pinned `fallow` version (`4.1.0`, commit
  `79cb25b6b597cb95599d61d7afc10c332c29ffbb`), `status: "abandoned"`, corpus
  links, and SHA-256 hashes of preserved files.
- [`scripts/beacon-preload.mjs`](scripts/beacon-preload.mjs): Node.js preload
  wrapper running `@fallow-cli/beacon@0.19.0` in `transport: "fs"` mode with
  main-thread gating and file-based `.flush-req-<seq>` phase flushes.
- [`scripts/proven_dead_eval.py`](scripts/proven_dead_eval.py): stdlib-only
  reference implementation of the `get_proven_dead` completeness policy, traffic
  model curves (`uniform`, `skewed`, `sparse`), and exact statistical tests.
- [`scripts/measure.py`](scripts/measure.py): Docker build, `fallow 4.1.0`
  static analysis, live traffic driver, and `@fallow-cli/beacon` payload parser.
- [`scripts/analyze.py`](scripts/analyze.py): stdlib-only analysis script that
  reads `data/*.csv` and reproduces `results/summary.json`, `results/curve.csv`,
  and `results/summary.md` byte-identically.
- [`scripts/test_pipeline.py`](scripts/test_pipeline.py): end-to-end synthetic
  container smoke test verifying `@fallow-cli/beacon`, `fallow 4.1.0`,
  file-based phase flushes, `SIGTERM` shutdown capture, completeness gating,
  and curve analysis.

## Reproduce preserved diagnostic analysis

```sh
python3 studies/07-proven-dead-curve/scripts/analyze.py \
  --data-dir studies/07-proven-dead-curve/data \
  --results-dir studies/07-proven-dead-curve/results
```
