#!/usr/bin/env python3
"""Simulate the full Study 04 verdict (requires numpy and scipy).

Each simulated study meets the minimums of the design: at least 180 tasks, from
repositories with 5 to 10 tasks. It has detections that round 2 loses, treatment
runs that fall back to the control prompt, and missing pairs. The verdict includes
the rules for missing pairs. An abandoned study has no verdict, so it is not in the
simulation. The rates and variances are assumptions, not measurements.
"""

import numpy as np
from scipy.stats import t as student_t

MIN_TASKS, MISSING_LIMIT = 180, 0.05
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


def limits(sums, sizes):
    """The estimate and the interval of each simulated study."""
    repos = sizes.shape[1]
    total = sizes.sum(axis=1, keepdims=True)
    estimate = sums.sum(axis=1, keepdims=True) / total
    residuals = sums - estimate * sizes
    error = np.sqrt(repos / (repos - 1) * (residuals**2).sum(axis=1, keepdims=True)) / total
    margin = student_t.ppf(0.975, repos - 1) * error
    return estimate.ravel(), (estimate - margin).ravel(), (estimate + margin).ravel()


def decide(low, high):
    """1 is `informative null`, 2 `supported`, 3 `contradicted`, 0 `inconclusive`."""
    return np.select([(low >= -BOUND) & (high <= BOUND), low > 0, high < 0], [1, 2, 3], 0)


def cluster(difference, used):
    seen = ~np.isnan(difference)
    pairs = seen.sum(axis=3)
    task_mean = np.nansum(difference, axis=3) / np.maximum(pairs, 1)
    used = used & (pairs > 0)
    return (task_mean * used).sum(axis=2), used.sum(axis=2)


def verdicts(difference, used):
    """Apply all decision rules, also those for missing pairs."""
    sums, sizes = cluster(difference, used)
    estimate, low, high = limits(sums, sizes)
    verdict = decide(low, high)
    missing = (np.isnan(difference) & used[..., None]).sum(axis=(1, 2, 3)) / (used.sum(axis=(1, 2)) * REPLICATES)
    bounds = [decide(*limits(*cluster(np.nan_to_num(difference, nan=value), used))[1:]) for value in (-1, 1)]
    bounded = np.where(bounds[0] == bounds[1], bounds[0], 0)
    verdict = np.where(missing > MISSING_LIMIT, bounded, verdict)
    verdict = np.where(sizes.sum(axis=1) < MIN_TASKS, 0, verdict)
    return estimate, verdict, (low > 0) | (high < 0)


def repository_sizes(repos):
    """Draw 5 to 10 tasks for a quarter of the repositories, until 180 in total."""
    sizes = np.full((SIMULATIONS, repos), 10)
    small = repos - repos * 3 // 4
    for row in sizes:
        while True:
            row[-small:] = rng.integers(5, 11, small)
            if row.sum() >= MIN_TASKS:
                break
    return sizes


def simulate(repos, treatment_gain):
    shape = (SIMULATIONS, repos, 10, REPLICATES)
    sizes = repository_sizes(repos)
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
    return difference, np.arange(10) < sizes[:, :, None]


def main():
    print("repos  effect  supported  null  contradicted  inconclusive  interval excludes 0")
    for repos in (24, 20):
        for gain in (0.12, 0.17, 0.20, 0.215, 0.23, 0.245, 0.27):
            estimate, verdict, excludes = verdicts(*simulate(repos, gain))
            shares = [np.mean(verdict == value) for value in (2, 1, 3, 0)]
            print(f"{repos:5}  {100 * estimate.mean():5.1f}  {shares[0]:9.0%}  {shares[1]:4.0%}"
                  f"  {shares[2]:12.1%}  {shares[3]:12.0%}  {excludes.mean():19.1%}")


if __name__ == "__main__":
    main()
