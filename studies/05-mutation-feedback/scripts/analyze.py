#!/usr/bin/env python3
"""Compute the verdict of Study 05 (requires numpy and scipy).

The task list gives the scheduled pairs. A pair without a result in both arms is
missing. The script stops when a stored submission has no judgement, or when the
records disagree.

Usage: analyze.py --tasks data/tasks.json --runs work/runs --judged work/runs/judged.jsonl [--out results.json]
       analyze.py --self-test
"""

import argparse
import json
import pathlib
import sys

import numpy as np
from scipy.stats import t as student_t

import harness
from manifest import read_tasks

BOUND = 0.05
DESIGN = harness.CONFIG["design"]
MIN_TASKS, MIN_REPOSITORIES = DESIGN["min_tasks"], DESIGN["min_repositories"]
ARMS = ("control", "treatment")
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
    if result["verdict"] == "informative null" and (low > 0 or high < 0):
        result["note"] = "direction shown, below the smallest effect of interest"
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
    partial = {pair["task"] for pair in pairs if not pair["mutation_complete"]}
    complete = [pair for pair in pairs if pair["task"] not in partial]
    complete_groups = clusters(task_means(complete)) if complete else ([], [], [])
    return {
        "bootstrap_interval": np.percentile(bootstrap, [2.5, 97.5]).tolist(),
        "sign_flip_p": p_value(flips, sums.sum()),
        "randomization_p": p_value(swaps, estimate),
        "equal_repository_weight": interval(sums / sizes, np.ones(count)),
        "leave_one_out": {name: values for name, values in zip(names, left_out)},
        "complete_mutation_runs": interval(*complete_groups[:2]) if len(complete_groups[2]) > 1 else None,
    }


def unique(rows, *fields):
    index = {}
    for row in rows:
        key = tuple(row[field] for field in fields)
        if key in index:
            raise SystemExit(f"two records for {key}")
        index[key] = row
    return index


def load_pairs(tasks, runs, judged):
    """One record per scheduled pair. The values of a missing pair are None."""
    results = unique(read_lines(judged), "run_id")
    used = set()
    scheduled = {f"{t['task']}__{n}": (t, n) for t in tasks for n in range(1, DESIGN["replicates"] + 1)}
    unknown = {path.name for path in (runs / "pairs").iterdir()} - set(scheduled)
    if unknown:
        raise SystemExit(f"results of pairs that are not scheduled: {sorted(unknown)[:3]}")
    pairs = []
    for name, (task, replicate) in scheduled.items():
        path = runs / "pairs" / name / "pair.json"
        pair = json.loads(path.read_text()) if path.exists() else {"status": "missing"}
        record = {"repository": task["repository"], "task": task["task"], "replicate": replicate, "difference": None,
                  "mutation_complete": pair.get("mutation", {}).get("completion") == "complete", "record": pair}
        identity = (task["task"], task["repository"], replicate)
        if path.exists() and (pair["task"], pair["repository"], pair["replicate"]) != identity:
            raise SystemExit(f"{name}: the record belongs to another pair")
        if pair["status"] == "complete":
            for stage, part in (("round-1", "round_1"), ("control", "control"), ("treatment", "treatment")):
                run_id = pair[part]["run_id"]
                submission = json.loads((runs / "submissions" / f"{run_id}.json").read_text())
                if run_id in used or submission["task"] != task["task"]:
                    raise SystemExit(f"{name}: {stage} has the submission of another pair")
                used.add(run_id)
                if (run_id,) not in results:
                    raise SystemExit(f"{name}: {stage} has no judgement")
                record[part] = results[(run_id,)]
            record["difference"] = record["treatment"]["detected"] - record["control"]["detected"]
        pairs.append(record)
    return pairs


KILLED = {"killed", "timeout"}
NOT_TESTED = {"runtime_error", "pending", "flaky", "compile_error"}


def kill_counts(runs, pair, arm):
    """What the final tests do to the open mutants of round 1 (replicate 1)."""
    folder = runs / "pairs" / f"{pair['task']}__{pair['replicate']}"
    final = folder / f"mutation-{arm}.json"
    if not final.exists():
        return None
    final = json.loads(final.read_text())
    if final["completion"] == "missing":
        return None
    report = final["report"] or {"mutants": []}
    status = {mutant["mutant_id"]: mutant["status"] for mutant in report["mutants"]}
    states = [status.get(mutant["mutant_id"]) for mutant in json.loads((folder / "mutation.json").read_text())["tasks"]]
    return {"killed": sum(s in KILLED for s in states), "open": sum(s is not None and s not in KILLED | NOT_TESTED for s in states),
            "not_tested": sum(s in NOT_TESTED for s in states), "unmatched": sum(s is None for s in states)}


def kill_share(counts):
    tested = counts["killed"] + counts["open"] if counts else 0
    return counts["killed"] / tested if tested else None


ADDED = {"lines": "", "ts_expect_error": "@ts-expect-error", "as_any": "as any", "module_mocks": "vi.mock("}


def added_lines(runs, row, pattern):
    text = json.loads((runs / "submissions" / f"{row['run_id']}.json").read_text())["patch"]
    return sum(line.startswith("+") and not line.startswith("+++") and pattern in line for line in text.splitlines())


def last_attempt(pair, arm, field):
    value = pair["record"][arm]["attempts"][-1]
    for part in field.split("."):
        value = (value or {}).get(part)
    return value


def secondary(runs, pairs):
    """The mean of each arm, and the paired difference with the primary interval."""
    metrics = {
        "detected": lambda pair, arm: pair[arm]["detected"],
        "detected_any": lambda pair, arm: pair[arm]["detected_any"],
        "gained": lambda pair, arm: int(pair[arm]["detected"] > pair["round_1"]["detected"]),
        "lost": lambda pair, arm: int(pair[arm]["detected"] < pair["round_1"]["detected"]),
        "open_mutants_killed": lambda pair, arm: kill_share(kill_counts(runs, pair, arm)),
        "fails_fixed": lambda pair, arm: int(not pair[arm]["passes_fixed"]),
        "unstable_cases": lambda pair, arm: pair[arm]["unstable"] / pair[arm]["cases"] if pair[arm]["cases"] else None,
        "turns": lambda pair, arm: last_attempt(pair, arm, "turns"),
        "seconds": lambda pair, arm: last_attempt(pair, arm, "seconds"),
        "input_tokens": lambda pair, arm: last_attempt(pair, arm, "usage.input_tokens"),
        "cache_read_tokens": lambda pair, arm: last_attempt(pair, arm, "usage.cache_read_input_tokens"),
        "cache_write_tokens": lambda pair, arm: last_attempt(pair, arm, "usage.cache_creation_input_tokens"),
        "output_tokens": lambda pair, arm: last_attempt(pair, arm, "usage.output_tokens"),
        **{f"added_{name}": lambda pair, arm, pattern=pattern: added_lines(runs, pair[arm], pattern)
           for name, pattern in ADDED.items()},
    }
    table = {}
    for name, read in metrics.items():
        rows = []
        for pair in pairs:
            if pair["difference"] is not None:
                control, treatment = read(pair, "control"), read(pair, "treatment")
                if control is not None and treatment is not None:
                    rows.append({**pair, "control": control, "treatment": treatment, "difference": treatment - control})
        sums, sizes, names = clusters(task_means(rows)) if rows else ([], [], [])
        table[name] = {
            "pairs": len(rows),
            **{arm: float(np.mean([value for _, value in task_means([{**row, "difference": row[arm]} for row in rows])]))
               if rows else None for arm in ARMS},
            "difference": interval(sums, sizes) if len(names) > 1 else None,
        }
    return table


def operations(runs, pairs):
    """Missing pairs, repeats, fallbacks, and the cost of the mutation runs."""
    repeats = {}
    for pair in pairs:
        history = [{"round_1": pair["record"].get("round_1", {}).get("attempts", [])}, *pair["record"].get("fork_history", [])]
        for attempt_set in history:
            for part, attempts in attempt_set.items():
                for attempt in attempts:
                    key = f"{part}: {attempt['outcome']}"
                    repeats[key] = repeats.get(key, 0) + 1
    mutations = [pair["record"]["mutation"] for pair in pairs if "mutation" in pair["record"]]
    counts = {arm: [c for pair in pairs if (c := kill_counts(runs, pair, arm))] for arm in ARMS}
    # An interruption of the harness leaves a session that no record has.
    recorded = {attempt["session"] for pair in pairs for attempt in pair["record"].get("round_1", {}).get("attempts", [])}
    recorded |= {attempt["session"] for pair in pairs for entry in pair["record"].get("fork_history", [])
                 for attempts in entry.values() for attempt in attempts}
    sessions = {row["session"] for row in read_lines(runs / "sessions.jsonl")} if (runs / "sessions.jsonl").exists() else set()
    faults = {"round_1": [fault for m in mutations for fault in m["faults"]]}
    for arm in ARMS:
        finals = [runs / "pairs" / f"{pair['task']}__{pair['replicate']}" / f"mutation-{arm}.json" for pair in pairs]
        faults[arm] = [fault for path in finals if path.exists() for fault in json.loads(path.read_text())["faults"]]
    return {
        "interrupted_sessions": len(sessions - recorded), "mutation_faults": faults,
        "missing_reasons": [pair["record"].get("reason", "no record") for pair in pairs if pair["difference"] is None],
        "scheduled_pairs": len(pairs), "missing_pairs": sum(pair["difference"] is None for pair in pairs),
        "round_outcomes": repeats, "fallback_pairs": sum(bool(pair["record"].get("fallback")) for pair in pairs),
        "mutation_seconds": sum(m["seconds"] or 0 for m in mutations), "mutation_cpu_seconds": sum(m["cpu_seconds"] or 0 for m in mutations),
        "open_mutants": {arm: {k: sum(c[k] for c in rows) for k in rows[0]} if rows else None for arm, rows in counts.items()},
    }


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
    assert "note" in primary([pair(f"r{g}", f"r{g}t{i}", int(i == 0 and g % 4 == 0)) for g in range(24) for i in range(10)])
    print("OK: self-test passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=pathlib.Path)
    parser.add_argument("--runs", type=pathlib.Path)
    parser.add_argument("--judged", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--pilot", action="store_true", help="accept a pilot task list")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if not (args.tasks and args.runs and args.judged):
        parser.error("--tasks, --runs and --judged are required")
    pairs = load_pairs(read_tasks(args.tasks, pilot=args.pilot), args.runs, args.judged)
    result = {"primary": primary(pairs), "secondary": secondary(args.runs, pairs), "operations": operations(args.runs, pairs)}
    if result["primary"]["repositories"] > 1:
        result["sensitivity"] = sensitivity(pairs)
    text = json.dumps(result, indent=2, allow_nan=False)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
