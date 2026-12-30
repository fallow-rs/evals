#!/usr/bin/env python3
"""Judge each submission against the historical fix.

Reads only the submissions and the tasks. It does not read the pair records, so it
does not know the arm. A submission without test files gets 0. The folder `evidence` next
to the result file gets the report of each run.

Usage: judge.py --tasks data/tasks.json --runs work/runs --out work/runs/judged.jsonl [--jobs 2]
"""

import argparse
import concurrent.futures
import json
import pathlib
import sys

import harness
from manifest import read_tasks


def run_tree(image, task, overlay, tests):
    where = (task["test_directory"], task["test_command"], task["test_scope"])
    reports = []
    for _ in range(harness.REPEATS):
        with harness.container(image) as box:
            box.write(overlay)
            reports.append(harness.run_vitest(box, where, files=tests))
    return reports


def unstable(reports):
    """Count the cases with different results, and all cases."""
    states = {}
    for report in reports:
        for case in report["cases"]:
            states.setdefault(harness.case_key(case), []).append(case["state"])
    return sum(len(set(seen)) > 1 or len(seen) < len(reports) for seen in states.values()), len(states)


def judge(folder, tasks, evidence):
    task = tasks[json.loads((folder / "submission.json").read_text())["task"]]
    files = folder / "files"
    overlay = {str(p.relative_to(files)): p.read_bytes() for p in sorted(files.rglob("*")) if p.is_file()}
    tests = [path for path in overlay if harness.is_test(path)]
    row = {"run_id": folder.name, "test_files": len(tests)}
    if not tests:
        return {**row, "passes_fixed": False, "detected": 0, "detected_any": 0, "unstable": 0, "cases": 0,
                "detections": [], "problems": ["no test files"]}
    fixed = run_tree(task["fixed_image"], task, overlay, tests)
    buggy = run_tree(task["buggy_image"], task, overlay, tests)
    (evidence / f"{folder.name}.json").write_text(json.dumps({"fixed": fixed, "buggy": buggy}))
    detections = harness.detections(fixed, buggy)
    failures = [harness.failure(report, tests) for report in fixed]
    flaky, cases = unstable(fixed)
    return {
        **row, "passes_fixed": not any(failures), "detected": int(not any(failures) and bool(detections)),
        "detected_any": int(bool(detections)), "unstable": flaky, "cases": cases, "detections": sorted(detections),
        "problems": sorted({reason for reason in failures + [harness.problem(r) for r in buggy] if reason}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=pathlib.Path, required=True)
    parser.add_argument("--runs", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--pilot", action="store_true", help="accept a pilot task list")
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    tasks = {task["task"]: task for task in read_tasks(args.tasks, pilot=args.pilot)}
    done = {json.loads(line)["run_id"] for line in args.out.read_text().splitlines()} if args.out.exists() else set()
    folders = [f for f in sorted((args.runs / "submissions").iterdir()) if f.name not in done]
    evidence = args.out.parent / "evidence"
    evidence.mkdir(exist_ok=True)
    failures = 0
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool, args.out.open("a") as stream:
        jobs = {pool.submit(judge, folder, tasks, evidence): folder.name for folder in folders}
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
