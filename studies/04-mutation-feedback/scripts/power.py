#!/usr/bin/env python3
"""Simulate the full Study 04 verdict (requires numpy and scipy).

Each simulated study has unequal repository sizes, detections that round 2 loses,
treatment runs that fall back to the control prompt, and missing pairs. The rates
and variances are assumptions, not measurements.
"""

import numpy as np
from scipy.stats import t as student_t

SIMULATIONS = 4000
REPLICATES = 3
CONTROL_GAIN = 0.12
LOSS, FALLBACK, MISSING = 0.02, 0.05, 0.02
BOUND = 0.05

rng = np.random.default_rng(20261229)


def logistic(x):
    return 1 / (1 + np.exp(-x))


def logit(p):
    return np.log(p / (1 - p))


def verdicts(sums, sizes):
    """Apply the interval and the decision rules to each simulated study."""
    repos = sizes.shape[1]
    total = sizes.sum(axis=1, keepdims=True)
    estimate = sums.sum(axis=1, keepdims=True) / total
    residuals = sums - estimate * sizes
    error = np.sqrt(repos / (repos - 1) * (residuals**2).sum(axis=1, keepdims=True)) / total
    margin = student_t.ppf(0.975, repos - 1) * error
    low, high = (estimate - margin).ravel(), (estimate + margin).ravel()
    null = (low >= -BOUND) & (high <= BOUND)
    return estimate.ravel(), null, ~null & (low > 0), ~null & (high < 0), (low > 0) | (high < 0)


def simulate(repos, treatment_gain):
    shape = (SIMULATIONS, repos, 10, REPLICATES)
    sizes = rng.integers(5, 11, (SIMULATIONS, repos))
    sizes[:, : repos * 3 // 4] = 10
    repo = rng.normal(0, 0.5, (SIMULATIONS, repos, 1, 1))
    task = rng.normal(0, 1.2, (SIMULATIONS, repos, 10, 1))
    spread = 0.3 if treatment_gain != CONTROL_GAIN else 0
    repo_effect = rng.normal(0, 1, (SIMULATIONS, repos, 1, 1)) * spread
    first = rng.random(shape) < logistic(-0.2 + repo + task)
    difficulty = repo + 0.8 * task
    control_rate = logistic(logit(CONTROL_GAIN) + difficulty)
    treatment_rate = logistic(logit(treatment_gain) + repo_effect + difficulty)
    treatment_rate = np.where(rng.random(shape) < FALLBACK, control_rate, treatment_rate)
    control = np.where(first, rng.random(shape) >= LOSS, rng.random(shape) < control_rate)
    treatment = np.where(first, rng.random(shape) >= LOSS, rng.random(shape) < treatment_rate)
    difference = treatment.astype(float) - control
    difference[rng.random(shape) < MISSING] = np.nan
    seen = ~np.isnan(difference)
    pairs = seen.sum(axis=3)
    task_mean = np.nansum(difference, axis=3) / np.maximum(pairs, 1)
    used = (np.arange(10) < sizes[:, :, None]) & (pairs > 0)
    return (task_mean * used).sum(axis=2), used.sum(axis=2)


def main():
    print("repos  effect  supported  null  contradicted  interval excludes 0")
    for repos in (24, 18):
        for gain in (0.12, 0.17, 0.20, 0.215, 0.23, 0.245, 0.27):
            estimate, null, supported, contradicted, excludes = verdicts(*simulate(repos, gain))
            print(
                f"{repos:5}  {100 * estimate.mean():5.1f}  {supported.mean():9.0%}"
                f"  {null.mean():4.0%}  {contradicted.mean():12.1%}  {excludes.mean():19.1%}"
            )


if __name__ == "__main__":
    main()
