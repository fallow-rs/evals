#!/usr/bin/env python3
"""Write the frozen task list of the study from the qualification results.

Takes the primary repositories, and replaces each one that has too few tasks with
the next reserve that has enough. run.py starts only from this list. It stops with
exit 1 when the study is abandoned.

Usage: manifest.py --qualification data/qualification --out data/tasks.json [--pilot]
"""

import argparse
import json
import os
import pathlib
import sys

import harness

DESIGN = harness.CONFIG["design"]


def read_rows(folder, repository):
    path = folder / f"{repository.replace('/', '__')}.jsonl"
    if not path.exists():
        return None
    return [json.loads(line) for line in path.read_text().splitlines()]


def select(folder, primary, reserve, candidates):
    """Return the used repositories with their tasks, and the counts of all."""
    waiting, used, counts = list(reserve), {}, {}
    for name in primary:
        while name:
            rows = read_rows(folder, name)
            if rows is None:
                raise SystemExit(f"{name} has no qualification result")
            tasks = [row for row in rows if row["qualified"]][: DESIGN["tasks_per_repository"]]
            if len(tasks) < DESIGN["tasks_per_repository"] and len({row["fix"] for row in rows}) != candidates[name]:
                raise SystemExit(f"the qualification of {name} is not complete")
            counts[name] = {"candidates_visited": len(rows), "tasks": len(tasks)}
            if len(tasks) >= DESIGN["min_tasks_per_repository"]:
                used[name] = tasks
                break
            name = waiting.pop(0) if waiting else None
    return used, counts


def build(qualification, pilot):
    if pilot:
        rows = [json.loads(line) for f in sorted(qualification.glob("*.jsonl")) for line in f.read_text().splitlines()]
        tasks, counts, status = [row for row in rows if row["qualified"]], {}, "pilot"
    else:
        data = json.loads((harness.STUDY / "data" / "corpus_selection.json").read_text())
        candidates = {repo["name"]: repo["candidates"] for repo in data["repositories"]}
        used, counts = select(qualification, data["primary"], data["reserve"], candidates)
        tasks = [task for rows in used.values() for task in rows]
        enough = len(tasks) >= DESIGN["min_tasks"] and len(used) >= DESIGN["min_repositories"]
        status = "ready" if enough else "abandoned"
    if len({task["task"] for task in tasks}) != len(tasks):
        raise SystemExit("a task occurs twice")
    return {"status": status, "repositories": counts, "tasks": tasks}


def read_tasks(path, *, pilot=False):
    """Read the task list. Stop when it differs from the qualification results."""
    manifest = json.loads(path.read_text())
    source = path.parent / manifest.pop("qualification")
    if manifest != build(source, pilot):
        raise SystemExit(f"{path} differs from the qualification results in {source}")
    if manifest["status"] == "abandoned":
        raise SystemExit("the study is abandoned: too few tasks qualify")
    return manifest["tasks"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qualification", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--pilot", action="store_true", help="take all results, without the minimums")
    args = parser.parse_args()
    manifest = build(args.qualification, args.pilot)
    source = os.path.relpath(args.qualification, args.out.parent)
    args.out.write_text(json.dumps({"qualification": source, **manifest}, indent=1) + "\n")
    tasks = manifest["tasks"]
    print(f"{manifest['status']}: {len(tasks)} tasks from {len({task['repository'] for task in tasks})} repositories")
    return 1 if manifest["status"] == "abandoned" else 0


if __name__ == "__main__":
    sys.exit(main())
