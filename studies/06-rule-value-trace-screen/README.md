# Study 06: Rule-value trace screen (Stage A)

Exploratory Stage A screen measuring how often a baseline coding agent
(`opencode-go/deepseek-v4-pro` in OpenCode CLI, without Fallow) exhibits
`clone_siblings` missed-sibling errors or `dead_code` distraction on held-out
JS/TS tasks from `AmazonScience/SWE-PolyBench`.

## Files

- [`PREREGISTRATION.md`](PREREGISTRATION.md): frozen protocol, corpus rule,
  mechanism definitions, and 10% Stage A -> Stage B gate.
- [`study.json`](study.json): study metadata, tool pins, and SHA-256 hashes.
- [`prompts/baseline.md`](prompts/baseline.md): neutral baseline agent prompt.
- [`scripts/common.py`](scripts/common.py): shared patch parser, Fallow 4.1.0
  runner, trace parser, and deterministic M1/M2 mechanism evaluator.
- [`scripts/screen_static.py`](scripts/screen_static.py): deterministic static
  screen over the 5-repository `SWE-PolyBench` pool and stratified 30-task
  selection.
- [`scripts/run_traces.py`](scripts/run_traces.py): isolated OpenCode Go runner
  and deterministic trace scorer.
- [`scripts/analyze.py`](scripts/analyze.py): computes exact Clopper-Pearson
  and cluster-bootstrap summaries from committed CSVs.
- [`scripts/test_pipeline.py`](scripts/test_pipeline.py): synthetic fixture
  verification suite run before touching held-out data.

## Reproduce

Run the synthetic pipeline check:

```sh
python3 studies/06-rule-value-trace-screen/scripts/test_pipeline.py
```

Recompute `results/summary.json` and `results/summary.md` from committed data:

```sh
python3 studies/06-rule-value-trace-screen/scripts/analyze.py
```
