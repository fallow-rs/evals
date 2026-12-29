#!/usr/bin/env python3
"""Simulate the power of the Study 04 design (requires numpy).

Both arms share round 1. A round 2 fork can add a detection when round 1 missed
the bug. The detection rates and variances are assumptions, not measurements.
"""

import numpy as np

REPOS, TASKS, REPLICATES = 24, 10, 3
SIMULATIONS, BOOTSTRAPS = 1000, 1000
CONTROL_GAIN = 0.12
TREATMENT_GAINS = (0.12, 0.20, 0.23, 0.27)

rng = np.random.default_rng(20261229)


def logistic(x):
    return 1 / (1 + np.exp(-x))


def logit(p):
    return np.log(p / (1 - p))


def simulate(treatment_gain):
    """Return the mean paired difference of each repository."""
    shape = (REPOS, TASKS, REPLICATES)
    repo = rng.normal(0, 0.5, (REPOS, 1, 1))
    task = rng.normal(0, 1.2, (REPOS, TASKS, 1))
    has_effect = treatment_gain != CONTROL_GAIN
    repo_effect = rng.normal(0, 0.3, (REPOS, 1, 1)) if has_effect else 0
    missed = rng.random(shape) >= logistic(-0.2 + repo + task)
    difficulty = repo + 0.8 * task
    control = missed & (rng.random(shape) < logistic(logit(CONTROL_GAIN) + difficulty))
    treatment = missed & (
        rng.random(shape) < logistic(logit(treatment_gain) + repo_effect + difficulty)
    )
    return (treatment.astype(float) - control).mean(axis=(1, 2))


def main():
    for gain in TREATMENT_GAINS:
        effects, excludes_zero, within_bounds = [], 0, 0
        for _ in range(SIMULATIONS):
            diffs = simulate(gain)
            draws = diffs[rng.integers(0, REPOS, (BOOTSTRAPS, REPOS))].mean(axis=1)
            low, high = np.quantile(draws, [0.025, 0.975])
            effects.append(diffs.mean())
            excludes_zero += low > 0 or high < 0
            within_bounds += low <= 0 <= high and low > -0.05 and high < 0.05
        print(
            f"effect {100 * np.mean(effects):4.1f} points: "
            f"interval excludes 0 in {excludes_zero / SIMULATIONS:.0%}, "
            f"includes 0 and stays within 5 points in {within_bounds / SIMULATIONS:.0%}"
        )


if __name__ == "__main__":
    main()
