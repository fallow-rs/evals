# Governance

This document defines the rules for studies in `fallow-rs/evals`. The goal is
simple: every public claim about what Fallow changes for coding agents or
engineering teams must trace to a pre-registered measurement that an outsider
can audit and reproduce.

## Two ledgers, two questions

Fallow maintains two independent ledgers:

1. **Precision ledger** (in [`fallow-rs/fallow`](https://github.com/fallow-rs/fallow/blob/main/docs/rule-precision.md)):
   answers **"is this finding true?"**. It governs default severity in the CLI
   report for human developers.
2. **Outcome ledger** (in this repository, [`LEDGER.md`](LEDGER.md)):
   answers **"does an outcome change when an agent or team has this finding?"**.
   It governs default inclusion in agent surfaces (MCP output, commit gates,
   review briefs, skill prompts, automatic fix loops) and product outcome claims.

A rule with 100% precision can still have zero outcome value for an agent.
Context and agent turns are a finite budget, so findings must earn their place
in agent surfaces.

## Pre-registration rules

1. Each new study starts with `studies/<id>/PREREGISTRATION.md`. The author
   commits, pushes, and tags `prereg/<id>` with a GitHub release before any
   confirmatory run reads outcome data. The release provides a server-recorded
   timestamp.
2. Each pre-registration specifies: the question, the frozen corpus selection
   rule, the arms, the external judge, the sample size and minimum detectable
   effect, the statistical model, the multiple-comparison rule, the decision
   rules (including equivalence bounds for an informative null), the exclusions,
   the stop rule, and the product consequence of each verdict.
3. Prompts, agent briefs, and harness configurations are committed with the
   pre-registration, and their SHA-256 hashes are recorded in `study.json`.
4. Pilots are allowed when declared in advance. A pilot corpus moves to
   `tuning` and never joins the confirmatory analysis sample.
5. Any change after tagging goes to an append-only `Deviations` section in
   `RESULTS.md`, numbered and dated, with the reason and whether outcomes were
   known when the deviation occurred.
6. Once published, a study is marked `status: "frozen"` in `study.json`. CI
   checks the SHA-256 hashes of `PREREGISTRATION.md`, `RESULTS.md`, `data/`,
   `results/`, and `scripts/`. Post-publication clarifications go to
   `PUBLICATION-NOTES.md` or an append-only `ERRATA.md`.
7. Registered means published. Every tagged pre-registration publishes a ledger
   row regardless of verdict (`supported`, `contradicted`, `informative null`,
   `inconclusive`, or `abandoned` with the reason).

## Judges, harnesses, and subscription runs

- **External judge:** Every confirmatory study measures an outcome that Fallow
  does not compute itself (hidden test suites, held-out runtime replay, or
  blind cross-family review).
- **Clean environment:** Agents run in isolated environments without user-level
  hooks or personal config.
- **Model judges:** Any model judge comes from a different model family than
  the writer model, stays blind to the arm, and is calibrated across two judge
  families plus a human calibration subset.
- **Paired interleaved execution:** When runs use subscription-backed harnesses
  (such as OpenCode Go) rather than per-call API billing, paired arms run
  interleaved in randomized order per task on the same day so backend routing
  or context changes affect both arms equally. Reports log the exact CLI
  version, model ID, provider, UTC timestamps, tokens, turns, and wall time,
  and scope claims strictly to the tested model families.

## Corpus roles (`held_out` and `tuning`)

[`ledger/corpus.json`](ledger/corpus.json) tracks every repository and task set
using the same one-way role contract as `fallow`'s precision ledger:

- `held_out`: no design decision (prompt, threshold, rule, or predictor) used
  its outcomes. Confirmatory studies read only `held_out` entries.
- `tuning`: outcomes were used during design or iteration. The transition from
  `held_out` to `tuning` is one-way and checked in CI.
- `spent_by`: lists the confirmatory studies that have already read a corpus's
  outcomes.

## Decision loop

Entry gate: a rule enters an outcome study only after meeting Fallow's
precision floor (at least 80% held-out precision with at least 30 judged
findings). Fix noisy rules before testing outcome value.

Feedback interventions: a study can test feedback that has no precision row, for
example a list of mutants, when its pre-registration discloses this. Its result
goes to the ledger only. A default inclusion or a documented outcome claim also
needs the precision floor and a replication.

Smallest effect of interest on binary solve rates: **5 percentage points**
(an `informative null` requires the 95% confidence interval to lie within
`-5` to `+5` percentage points, or the pre-registered equivalence interval for
odds-ratio studies).

| Precision | Outcome verdict | Action |
|---|---|---|
| Above floor | `supported` plus replication (same sign, one-sided p < 0.05) | Eligible for default inclusion in agent surfaces and documented outcome claims, linking to the ledger row. |
| Above floor | `informative null` (1 study) | Keep opt-in in agent surfaces. Do not make an outcome claim in docs. CLI defaults do not change. |
| Above floor | `informative null` (2 studies on distinct corpora, cost > 0) | Remove from default agent surfaces and automatic loops. Keep available by CLI flag. |
| Above floor | `contradicted` | Remove from automatic fix loops immediately. Report-only. Document the result in rule docs. |
| Above floor | `inconclusive` | No default change. Record as not shown; either fund a larger study or park the rule. |
| Below floor | Not tested | Ineligible until precision is fixed. |

Each action links to a public PR or issue in `decision_ref` inside
[`ledger/outcomes.json`](ledger/outcomes.json).

## File-drawer register

Fallow runs internal exploratory pilots during product development. To avoid a
hidden file drawer while keeping private production data and commercial plans
confidential, this table lists internal experiments by topic and public status:

| Topic | Public status |
|---|---|
| Mutation feedback loop on test gaps | Planned for fresh public replication on held-out corpus |
| Historical fix-line lift against random baseline | Published as [Study 04](studies/04-mutation-base-rate/RESULTS.md) (`04-mutation-base-rate`, `inconclusive`: -4.7 pp line diff, -6.9 pp commit hit diff) |
| Blame-based fix-origin detection | Not scheduled (low priority) |
| Combined multi-check automatic fix loop | Not public: internal product design |
| Application-code loop validation | Not public: internal product design (corpus marked `tuning`) |
| Production traffic ranking of test gaps | Not public: uses private production telemetry |
| Witness search prototype | Not public: internal product design |
| Call-evidence rule candidates | Precision results live in `fallow`'s precision ledger |

Internal pilots never count as confirmatory public evidence. Every public claim
requires a fresh pre-registered study in this repository.
