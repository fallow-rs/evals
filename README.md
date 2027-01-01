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
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-export (resurrection)` | deterministic | 2.8% (N=1136) | 1.4% to 4.0% | n/a | **supported** |
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-type (resurrection)` | deterministic | 1.0% (14/1363) | 0.0% to 1.4% | n/a | **supported** |
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-file (resurrection)` | deterministic | 1.0% (9/912) | 0.1% to 2.2% | n/a | **supported** |
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-dependency (resurrection)` | deterministic | 1.9% (2/103) | 0.0% to 3.4% | n/a | **supported** |
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-export (persistence)` | deterministic | 71.2% (784/1101) | 51.5% to 85.4% | n/a | **supported** |
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-type (persistence)` | deterministic | 84.1% (1134/1349) | 36.2% to 96.7% | n/a | **inconclusive** |
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-file (persistence)` | deterministic | 53.2% (479/900) | 21.4% to 94.4% | n/a | **inconclusive** |
| 2026-12-28 | [02-dead-code-lifecycle](studies/02-dead-code-lifecycle/RESULTS.md) | `unused-dependency (persistence)` | deterministic | 81.2% (82/101) | 64.2% to 95.5% | n/a | **supported** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-export (resurrection)` | deterministic | 7.7% (N=3899) | 5.8% to 12.3% | n/a | **contradicted** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-type (resurrection)` | deterministic | 7.3% (N=4512) | 5.8% to 11.8% | n/a | **contradicted** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-file (resurrection)` | deterministic | 9.0% (N=485) | 2.5% to 17.4% | n/a | **inconclusive** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-dependency (resurrection)` | deterministic | 6.3% (13/207) | 2.9% to 12.2% | n/a | **inconclusive** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-export (persistence)` | deterministic | 30.3% (1069/3523) | 19.0% to 84.1% | n/a | **inconclusive** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-type (persistence)` | deterministic | 43.2% (1791/4147) | 39.2% to 85.5% | n/a | **inconclusive** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-file (persistence)` | deterministic | 48.3% (197/408) | 17.2% to 80.7% | n/a | **inconclusive** |
| 2026-12-29 | [03-dead-code-lifecycle-replication](studies/03-dead-code-lifecycle-replication/RESULTS.md) | `unused-dependency (persistence)` | deterministic | 42.2% (76/180) | 14.3% to 70.7% | n/a | **inconclusive** |
| 2026-12-30 | [04-mutation-base-rate](studies/04-mutation-base-rate/RESULTS.md) | `mutation-survivor (line base rate)` | deterministic | -4.7 pp (40.2% vs 44.8%, 0.90x; N=53) | -13.6 pp to +4.8 pp | 0.674 | **inconclusive** |
| 2026-12-30 | [04-mutation-base-rate](studies/04-mutation-base-rate/RESULTS.md) | `mutation-survivor (commit hit base rate)` | deterministic | -6.9 pp (64.6% vs 71.5%, 0.90x; N=48) | -17.5 pp to +3.5 pp | 0.672 | **inconclusive** |
| 2026-12-30 | [04-mutation-base-rate](studies/04-mutation-base-rate/RESULTS.md) | `mutation-survivor (mutant base rate)` | deterministic | -4.0 pp (29.8% vs 33.8%, 0.88x; N=53) | -11.6 pp to +3.9 pp | 0.674 | **inconclusive** |
| 2027-01-01 | [07-proven-dead-curve](studies/07-proven-dead-curve/RESULTS.md) | `get_proven_dead (false-dead rate)` | deterministic | abandoned (stop rule) | n/a | n/a | **abandoned** |
| 2027-01-01 | [07-proven-dead-curve](studies/07-proven-dead-curve/RESULTS.md) | `runtime never_called (false-cold rate)` | deterministic | abandoned (stop rule) | n/a | n/a | **abandoned** |
| 2027-01-01 | [07-proven-dead-curve](studies/07-proven-dead-curve/RESULTS.md) | `get_proven_dead vs runtime never_called` | deterministic | abandoned (stop rule) | n/a | n/a | **abandoned** |

## Studies

- [`studies/01-agent-legibility/`](studies/01-agent-legibility/README.md) (frozen, observational):
  tests whether base-commit Fallow metrics predict agent solve rates on
  Multi-SWE-bench and SWE-bench-Live after controlling for patch size and
  repository. See [`PUBLICATION-NOTES.md`](studies/01-agent-legibility/PUBLICATION-NOTES.md)
  for post-study audit notes and limitations.
- [`studies/02-dead-code-lifecycle/`](studies/02-dead-code-lifecycle/README.md) (frozen, deterministic):
  tracks Fallow 4.0.1 dead-code findings across 180 days of git history on
  the eight pinned held-out repositories (`prereg/02-dead-code-lifecycle`),
  measuring verified resurrection rates, persistence rates, and deduplicated
  dependency disk and OSV advisory footprints at `T1`.
- [`studies/03-dead-code-lifecycle-replication/`](studies/03-dead-code-lifecycle-replication/README.md) (frozen, deterministic):
  independent replication of Study 02 on eight fresh held-out JS/TS
  repositories (`prereg/03-dead-code-lifecycle-replication`). None of Study
  02's supported verdicts replicated; H1 (< 5% verified resurrection) was
  contradicted for `unused-export` and `unused-type` under the pre-registered
  estimator, and H2 was inconclusive across all four rules.
- [`studies/04-mutation-base-rate/`](studies/04-mutation-base-rate/README.md) (frozen, deterministic):
  supplies a paired same-file base rate for `fallow`'s public
  `benchmarks/mutation-signal.json` ledger on held-out `TanStack/oracles` fix
  commits (`prereg/04-mutation-base-rate`, `fallow 4.1.0`). Across 53 eligible
  commits in 19 repositories, fixed lines had a lower point-estimate survivor
  rate than same-file random mutable lines on all three estimands (-4.7 pp
  line, -6.9 pp commit hit, -4.0 pp mutant); all three hypotheses classify as
  `inconclusive` with no demonstrated positive lift.
- [`studies/07-proven-dead-curve/`](studies/07-proven-dead-curve/README.md) (abandoned, deterministic):
  attempted to measure the false-dead curve of `get_proven_dead` and runtime
  `never_called` across three containerized Node.js applications
  (`prereg/07-proven-dead-curve`, `fallow 4.1.0`, `@fallow-cli/beacon@0.19.0`).
  Abandoned before freezing after an independent cross-family audit confirmed
  unexecuted Better Auth workloads in `uptime-kuma` and an unmatched `SIGINT`
  shutdown handler in `audiobookshelf`, leaving fewer than 2 clean apps under
  the pre-registered stop rule. Preserved diagnostic data and all audit
  findings are published in [`RESULTS.md`](studies/07-proven-dead-curve/RESULTS.md).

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
