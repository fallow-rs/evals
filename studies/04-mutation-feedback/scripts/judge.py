#!/usr/bin/env python3
"""Judge each submission against the historical fix.

Reads only the submissions and the tasks. It does not read key.jsonl, so it does
not know the arm. A submission without test files gets 0.

Usage: judge.py --tasks data/tasks --runs work/runs --out work/runs/judged.jsonl [--jobs 2]
"""

import argparse
import concurrent.futures
import json
import pathlib
import sys

import harness
from run import load_tasks


def run_tree(image, task, overlay, tests):
    where = (task["test_directory"], task["test_command"], task["test_scope"])
    reports = []
    for _ in range(harness.REPEATS):
        with harness.container(image) as box:
            box.write(overlay)
            report = harness.run_vitest(box, where, files=tests)
        # A path filter of Vitest matches substrings, so drop the other files.
        report["cases"] = [case for case in report["cases"] if case["file"] in tests]
        reports.append(report)
    return reports


def unstable(reports):
    states = {}
    for report in reports:
        for case in report["cases"]:
            states.setdefault(harness.case_key(case), []).append(case["state"])
    return sum(len(set(seen)) > 1 or len(seen) < len(reports) for seen in states.values()), len(states)


def judge(folder, tasks):
    task = tasks[json.loads((folder / "submission.json").read_text())["task"]]
    files = folder / "files"
    overlay = {str(p.relative_to(files)): p.read_bytes() for p in sorted(files.rglob("*")) if p.is_file()}
    tests = [path for path in overlay if harness.is_test(path)]
    row = {"run_id": folder.name, "test_files": len(tests)}
    if not tests:
        return {**row, "passes_fixed": False, "detected": 0, "detected_any": 0, "unstable": 0, "cases": 0, "detections": []}
    images = {tree: task[f"{tree}_image"] for tree in ("fixed", "buggy")}
    fixed = run_tree(images["fixed"], task, overlay, tests)
    buggy = run_tree(images["buggy"], task, overlay, tests)
    detections = harness.stable(fixed, harness.is_pass) & harness.stable(buggy, harness.is_valid_failure)
    passes = all(harness.all_pass(r) and set(tests) <= {c["file"] for c in r["cases"]} for r in fixed)
    flaky, cases = unstable(fixed)
    messages = {harness.case_key(c): c["errors"] for c in buggy[0]["cases"] if c["state"] == "failed"}
    return {
        **row, "passes_fixed": passes, "detected": int(passes and bool(detections)),
        "detected_any": int(bool(detections)), "unstable": flaky, "cases": cases,
        "detections": [{"case": key, "errors": messages[key]} for key in sorted(detections)],
        "fixed_errors": [e["message"][:500] for r in fixed for e in r["module_errors"] + r["unhandled_errors"]][:3],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=pathlib.Path, required=True)
    parser.add_argument("--runs", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    tasks = {task["task"]: task for task in load_tasks(args.tasks)}
    done = {json.loads(line)["run_id"] for line in args.out.read_text().splitlines()} if args.out.exists() else set()
    folders = [f for f in sorted((args.runs / "submissions").iterdir()) if f.name not in done]
    failures = 0
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool, args.out.open("a") as stream:
        jobs = {pool.submit(judge, folder, tasks): folder.name for folder in folders}
        for job in concurrent.futures.as_completed(jobs):
            try:
                stream.write(json.dumps(job.result()) + "\n")
                stream.flush()
            except Exception as error:  # report each broken submission, then continue
                failures += 1
                print(f"{jobs[job]} ERROR {error}", flush=True)
    print(f"{len(folders) - failures} judged, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
