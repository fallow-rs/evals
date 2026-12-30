#!/usr/bin/env python3
"""Compute the verdict of Study 04 (requires numpy and scipy).

Joins the judged submissions with key.jsonl, which holds the arms.

Usage: analyze.py --runs work/runs --judged work/runs/judged.jsonl [--out results.json]
       analyze.py --self-test
"""

import argparse
import json
import pathlib
import sys

import numpy as np
from scipy.stats import t as student_t

BOUND = 0.05
MIN_TASKS, MIN_REPOSITORIES = 180, 18
MISSING_LIMIT = 0.05
SEED, RESAMPLES = 20261229, 10000


def read_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def task_means(pairs, missing=None):
    """Map each task to its repository and its mean difference over the pairs.

    `missing` replaces the difference of a missing pair. By default the pair is
    left out.
    """
    tasks = {}
    for pair in pairs:
        difference = missing if pair["difference"] is None else pair["difference"]
        if difference is not None:
            tasks.setdefault((pair["repository"], pair["task"]), []).append(difference)
    return [(repository, float(np.mean(values))) for (repository, _), values in sorted(tasks.items())]


def clusters(means):
    groups = {}
    for repository, value in means:
        groups.setdefault(repository, []).append(value)
    return (np.array([sum(v) for v in groups.values()]), np.array([len(v) for v in groups.values()]), list(groups))


def interval(sums, sizes):
    count, total = len(sums), sizes.sum()
    estimate = sums.sum() / total
    error = np.sqrt(count / (count - 1) * ((sums - estimate * sizes) ** 2).sum()) / total
    margin = student_t.ppf(0.975, count - 1) * error
    return float(estimate), float(estimate - margin), float(estimate + margin)


def decide(low, high):
    if low >= -BOUND and high <= BOUND:
        return "informative null"
    if low > 0:
        return "supported"
    if high < 0:
        return "contradicted"
    return "inconclusive"


def primary(pairs, min_tasks=MIN_TASKS, min_repositories=MIN_REPOSITORIES):
    means = task_means(pairs)
    sums, sizes, names = clusters(means)
    if len(names) < 2:
        return {"tasks": len(means), "repositories": len(names), "verdict": "inconclusive"}
    estimate, low, high = interval(sums, sizes)
    missing = sum(pair["difference"] is None for pair in pairs) / len(pairs)
    result = {
        "tasks": len(means), "repositories": len(names), "pairs": len(pairs), "missing_share": missing,
        "estimate": estimate, "interval": [low, high], "verdict": decide(low, high),
    }
    if missing > MISSING_LIMIT:
        bounds = {}
        for value in (-1, 1):
            _, *limits = interval(*clusters(task_means(pairs, value))[:2])
            bounds[str(value)] = {"interval": limits, "verdict": decide(*limits)}
        result["missing_bounds"] = bounds
        verdicts = {bound["verdict"] for bound in bounds.values()}
        result["verdict"] = verdicts.pop() if len(verdicts) == 1 else "inconclusive"
    if len(means) < min_tasks or len(names) < min_repositories:
        result["verdict"] = "inconclusive"
    return result


def sensitivity(pairs):
    rng = np.random.default_rng(SEED)
    means = task_means(pairs)
    sums, sizes, names = clusters(means)
    count = len(names)
    estimate = sums.sum() / sizes.sum()
    draws = rng.integers(0, count, (RESAMPLES, count))
    bootstrap = sums[draws].sum(axis=1) / sizes[draws].sum(axis=1)
    flips = rng.choice([-1, 1], (RESAMPLES, count)) @ sums

    known = [pair for pair in pairs if pair["difference"] is not None]
    tasks = sorted({pair["task"] for pair in known})
    position = {task: index for index, task in enumerate(tasks)}
    index = np.array([position[pair["task"]] for pair in known])
    values = np.array([pair["difference"] for pair in known], dtype=float)
    weights = 1 / np.bincount(index)[index] / len(tasks)
    swaps = rng.choice([-1, 1], (RESAMPLES, len(known))) @ (values * weights)

    def p_value(null, observed):
        return float((1 + (np.abs(null) >= abs(observed) - 1e-12).sum()) / (RESAMPLES + 1))

    left_out = [interval(np.delete(sums, i), np.delete(sizes, i)) for i in range(count)] if count > 2 else []
    complete = [pair for pair in pairs if pair["mutation_complete"]]
    complete_groups = clusters(task_means(complete)) if complete else ([], [], [])
    return {
        "bootstrap_interval": np.percentile(bootstrap, [2.5, 97.5]).tolist(),
        "sign_flip_p": p_value(flips, sums.sum()),
        "randomization_p": p_value(swaps, estimate),
        "equal_repository_weight": interval(sums / sizes, np.ones(count)),
        "leave_one_out": {name: values for name, values in zip(names, left_out)},
        "complete_mutation_runs": interval(*complete_groups[:2]) if len(complete_groups[2]) > 1 else None,
    }


def load_pairs(runs, judged):
    results = {row["run_id"]: row for row in read_lines(judged)}
    keys = {row["run_id"]: row for row in read_lines(runs / "key.jsonl")}
    unjudged = sorted(set(keys) - set(results))
    if unjudged:
        raise SystemExit(f"{len(unjudged)} submissions have no judgement")
    pairs = []
    for path in sorted((runs / "pairs").glob("*/pair.json")):
        pair = json.loads(path.read_text())
        arms = {arm: results.get(pair.get(arm, {}).get("run_id")) for arm in ("control", "treatment")}
        first = results.get(pair["round_1"].get("run_id"))
        for arm, row in arms.items():
            if row and keys[row["run_id"]]["stage"] != arm:
                raise SystemExit(f"{path}: the arm of {row['run_id']} differs from key.jsonl")
        both = all(arms.values())
        pairs.append({
            "repository": pair["repository"], "task": pair["task"], "replicate": pair["replicate"],
            "difference": arms["treatment"]["detected"] - arms["control"]["detected"] if both else None,
            "mutation_complete": pair.get("mutation", {}).get("completion") == "complete",
            "fallback": pair.get("fallback"), "round_1": first, **arms,
        })
    return pairs


def arm_summary(pairs, arm):
    rows = [(pair["round_1"], pair[arm]) for pair in pairs if pair["difference"] is not None]
    return {
        "detected": float(np.mean([row["detected"] for _, row in rows])),
        "detected_any": float(np.mean([row["detected_any"] for _, row in rows])),
        "gains": sum(row["detected"] > first["detected"] for first, row in rows),
        "losses": sum(row["detected"] < first["detected"] for first, row in rows),
        "fails_fixed_share": float(np.mean([not row["passes_fixed"] for _, row in rows])),
        "unstable_cases": sum(row["unstable"] for _, row in rows),
        "cases": sum(row["cases"] for _, row in rows),
    }


KILLED = {"killed", "timeout", "runtime_error"}


def kill_share(runs, pairs, arm):
    """Share of the open mutants of round 1 that the final tests kill (replicate 1)."""
    killed = found = unmatched = 0
    for pair in pairs:
        folder = runs / "pairs" / f"{pair['task']}__{pair['replicate']}"
        final = folder / f"mutation-{arm}.json"
        if not final.exists():
            continue
        report = json.loads(final.read_text())["report"] or {"mutants": []}
        status = {mutant["mutant_id"]: mutant["status"] for mutant in report["mutants"]}
        for mutant in json.loads((folder / "mutation.json").read_text())["tasks"]:
            state = status.get(mutant["mutant_id"])
            unmatched += state is None
            found += state is not None
            killed += state in KILLED
    return {"killed": killed, "matched": found, "unmatched": unmatched, "share": killed / found if found else None}


def patch_counts(runs, pairs, arm):
    patterns = {"lines": "", "ts_expect_error": "@ts-expect-error", "as_any": "as any", "module_mocks": "vi.mock("}
    counts = dict.fromkeys(patterns, 0)
    for pair in pairs:
        if pair[arm]:
            text = (runs / "patches" / f"{pair[arm]['run_id']}.patch").read_text()
            added = [line for line in text.splitlines() if line.startswith("+") and not line.startswith("+++")]
            for name, pattern in patterns.items():
                counts[name] += sum(pattern in line for line in added)
    return counts


def self_test():
    """Check the interval against a direct cluster-robust regression."""
    rng = np.random.default_rng(1)
    means = [(f"r{g}", float(rng.normal(0.05, 0.3))) for g in range(24) for _ in range(rng.integers(5, 11))]
    sums, sizes, _ = clusters(means)
    estimate, low, high = interval(sums, sizes)
    y = np.array([value for _, value in means])
    group = np.array([name for name, _ in means])
    residual = y - y.mean()
    meat = sum(residual[group == g].sum() ** 2 for g in np.unique(group))
    error = np.sqrt(24 / 23 * meat) / len(y)
    assert np.isclose(estimate, y.mean()) and np.isclose((high - low) / 2, student_t.ppf(0.975, 23) * error)
    assert [decide(*x) for x in ((-0.05, 0.05), (0.01, 0.05), (0.01, 0.06), (-0.06, -0.01), (0, 0.06), (-0.1, 0.1))] == [
        "informative null", "informative null", "supported", "contradicted", "inconclusive", "inconclusive"]

    def pair(repository, task, difference):
        return {"repository": repository, "task": task, "difference": difference, "mutation_complete": True}

    pairs = [pair(f"r{g}", f"r{g}t{i}", 1 if i < 3 else 0) for g in range(20) for i in range(10)]
    assert primary(pairs)["verdict"] == "supported"
    assert primary(pairs[:170])["verdict"] == "inconclusive"
    lost = [{**p, "difference": None} if i % 2 else p for i, p in enumerate(pairs)]
    assert primary(lost, 0, 0)["verdict"] == "inconclusive"
    sensitivity(pairs)
    print("OK: self-test passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=pathlib.Path)
    parser.add_argument("--judged", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not (args.runs and args.judged):
        parser.error("--runs and --judged are required")
    pairs = load_pairs(args.runs, args.judged)
    result = {
        "primary": primary(pairs),
        "arms": {arm: {
            **arm_summary(pairs, arm), "round_1_mutants": kill_share(args.runs, pairs, arm),
            "added": patch_counts(args.runs, pairs, arm),
        } for arm in ("control", "treatment")},
        "fallback_pairs": sum(bool(pair["fallback"]) for pair in pairs),
    }
    if result["primary"]["repositories"] > 1:
        result["sensitivity"] = sensitivity(pairs)
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
