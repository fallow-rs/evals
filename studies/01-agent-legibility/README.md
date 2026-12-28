# Agent legibility bench, phase 1

This study asks one question. Do structural facts that Fallow measures at the
base commit of a benchmark task predict the agent solve rate on that task,
after a control for patch size and repository?

Read `PREREGISTRATION.md` first. It was committed before any metric was
computed on task data. `RESULTS.md` gives the results and every deviation.

## Layout

- `PREREGISTRATION.md`: data, outcome, predictors, model, hypotheses.
- `RESULTS.md`: results, effect sizes, limits.
- `scripts/prepare_tasks.py`: builds the task tables from the downloaded
  datasets and the per-run results.
- `scripts/clone_check.sh`: clones the check-set repositories.
- `scripts/measure.py`: runs Fallow at each base commit and extracts the
  predictors for the gold-patch files.
- `scripts/analyze.py`: the pre-registered models and the quartile tables.
- `data/`: derived data only. `tasks_*.csv` holds the outcome per task.
  `runs_*.csv` holds the solve counts per run and repository.
  `metrics_*.csv` holds the per-task table that the models use.
- `results/`: model output as JSON and Markdown.

The study does not copy gold patches. Each task row links to its pull
request (`pr_url`).

## Reproduce

1. Download the data to `work/data/` (see the docstring in
   `scripts/prepare_tasks.py`). Clone `multi-swe-bench/experiments` to
   `work/experiments/` with a sparse checkout of the `results.json` files.
2. Check out Fallow at the commit in `RESULTS.md` to `fallow-src/` and run
   `scripts/build_fallow.sh`.
3. Clone the source repositories to `work/repos/<owner>_<name>` (full
   history for the primary set, `scripts/clone_check.sh` for the check set).
4. Run, in order:

```sh
python -I scripts/prepare_tasks.py
python -I scripts/measure.py data/tasks_primary.csv <owner/repo> ...
python -I scripts/analyze.py data/tasks_primary.csv primary
python -I scripts/analyze.py data/tasks_check.csv check
```

`work/`, `target/` and the Fallow source tree are not committed.
