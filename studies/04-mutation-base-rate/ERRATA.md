# Errata: Study 04 (`04-mutation-base-rate`)

This file is append-only. Frozen study files recorded in [`study.json`](study.json)
are never edited after publication (see [`GOVERNANCE.md`](../../GOVERNANCE.md)).

## 2026-12-30: Yarn 1 ignores `--mode=skip-build` when `.yarnrc.yml` lacks a Yarn 2+ `packageManager` field

- **Severity:** Medium (security hardening for reruns or downstream studies that
  reuse `scripts/measure.py`).
- **Location:** Frozen [`scripts/measure.py`](scripts/measure.py),
  `install_commands()`.
- **Issue (reproduced):** When a repository contains `.yarnrc.yml` without a
  `packageManager: "yarn@2+"` declaration, `install_commands()` invokes the
  resolved `yarn` binary with `--mode=skip-build` and `YARN_ENABLE_SCRIPTS=0`.
  If the resolved host `yarn` binary is Yarn 1 (tested on `yarn 1.22.22`), Yarn
  1 exits `0`, ignores both `--mode=skip-build` and `YARN_ENABLE_SCRIPTS=0`,
  and executes `package.json` `postinstall` lifecycle scripts. Passing
  `--ignore-scripts` to `yarn 1.22.22` prevents `postinstall` execution.
- **Impact on Study 04 results:** None expected on the frozen measurement;
  Study 04 is frozen and was not re-run.
- **Required fix for reruns or later studies:** Before invoking Yarn, inspect
  the major version printed by `<resolved_yarn> --version` in the worktree (or
  use a disposable credential-free container). Pass `--mode=skip-build` only
  when the resolved Yarn major version is `>= 2`; pass `--ignore-scripts` for
  Yarn 1, and fail closed (`install-failed`) if the Yarn version cannot be
  determined.
