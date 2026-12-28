# fallow-rs/evals

Pre-registered studies of what code analysis changes for coding agents and for
engineering teams. Each result goes into the ledger: supported results, nulls,
and contradictions alike.

**Conflict of interest:** Fallow pays for, designs, and runs these studies.
Every pre-registration, analysis script, derived dataset, and frozen result is
public so outsiders can audit, challenge, or replicate every claim.

## Two ledgers

- **Precision ledger** ([`fallow-rs/fallow`](https://github.com/fallow-rs/fallow/blob/main/docs/rule-precision.md)):
  measures whether a rule's findings are real or noise. Governs CLI defaults.
- **Outcome ledger** ([`LEDGER.md`](LEDGER.md), this repository):
  measures whether acting on a finding improves real outcomes. Governs defaults
  in agent surfaces (MCP output, audit gates, review briefs, fix loops) and
  public outcome claims.

See [`GOVERNANCE.md`](GOVERNANCE.md) for pre-registration rules, corpus roles
(`held_out` vs `tuning`), the decision loop, and the internal file-drawer list.

## Outcome ledger summary

Ordered by date, not by verdict. Generated from [`ledger/outcomes.json`](ledger/outcomes.json).
Read [`LEDGER.md`](LEDGER.md) for the full table.

| Date | Study | Target | Design | Effect | 95% CI | Adjusted p | Verdict |
|---|---|---|---|---|---|---|---|
| 2026-10-13 | [01-agent-legibility](studies/01-agent-legibility/RESULTS.md) | `clone_siblings` | observational | OR 0.75 / SD | 0.58 to 0.96 | 0.0761 | **inconclusive** |
| 2026-10-13 | [01-agent-legibility](studies/01-agent-legibility/RESULTS.md) | `hidden_coupling` | observational | OR 0.91 / SD | 0.70 to 1.18 | 0.478 | **inconclusive** |
| 2026-10-13 | [01-agent-legibility](studies/01-agent-legibility/RESULTS.md) | `dead_code` | observational | OR 0.84 / SD | 0.64 to 1.11 | 0.436 | **inconclusive** |
| 2026-10-13 | [01-agent-legibility](studies/01-agent-legibility/RESULTS.md) | `search_gap` | observational | OR 1.31 / SD | 1.10 to 1.56 | 0.0111 | **contradicted** |
| 2026-10-13 | [01-agent-legibility](studies/01-agent-legibility/RESULTS.md) | `cyclomatic` | observational | OR 0.72 / SD | 0.60 to 0.87 | 0.00309 | **rejected** |
| 2026-10-13 | [01-agent-legibility](studies/01-agent-legibility/RESULTS.md) | `cognitive` | observational | OR 0.71 / SD | 0.59 to 0.85 | 0.000886 | **rejected** |

## Studies

- [`studies/01-agent-legibility/`](studies/01-agent-legibility/README.md) (frozen, observational):
  tests whether base-commit Fallow metrics predict agent solve rates on
  Multi-SWE-bench and SWE-bench-Live after controlling for patch size and
  repository. See [`PUBLICATION-NOTES.md`](studies/01-agent-legibility/PUBLICATION-NOTES.md)
  for post-study audit notes and limitations.

## Verify locally

```sh
python3 scripts/check_repo.py
```

To also recompute Study 01's models from the committed `metrics_*.csv` tables:

```sh
python3 -m venv .venv
.venv/bin/pip install -r studies/01-agent-legibility/requirements.txt
.venv/bin/python scripts/check_repo.py --reproduce
```

## License

- Code and scripts: MIT ([`LICENSE`](LICENSE)).
- Pre-registrations, reports, and derived data: CC BY 4.0 ([`LICENSE-DATA`](LICENSE-DATA)).
- Upstream dataset attributions: [`NOTICE`](NOTICE).
