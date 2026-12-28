# Contributing and challenging results

External scrutiny is the main reason this repository exists. You can help in
three ways.

## 1. Challenge a pre-registration

Before a confirmatory study runs, its `PREREGISTRATION.md` opens as a pull
request. Open a review comment if you spot:

- Construct flaws (a predictor or metric that measures something other than the
  stated claim).
- Leakage between `tuning` and `held_out` corpora.
- Missing controls, weak baselines, or unfair turn/token budgets between arms.
- Statistical model or multiple-comparison errors.

## 2. Audit or reproduce a published study

Every frozen study includes its derived data, analysis scripts, and pinned
dependencies. Run the CI checks locally:

```sh
python3 scripts/check_repo.py
```

If you find an error in a frozen study's code, data, or interpretation, open an
issue with:

1. Study ID and file path.
2. Exact reproduction steps or statistical discrepancy.
3. Expected behavior against `PREREGISTRATION.md`.

Confirmed issues are recorded in the study's append-only `ERRATA.md` without
altering the frozen files.

## 3. Submit an independent replication

Open an issue or pull request linking your replication repository, Fallow
commit, harness version, model IDs, and raw result tables. Independent
replications are linked directly from the corresponding study's notes.
