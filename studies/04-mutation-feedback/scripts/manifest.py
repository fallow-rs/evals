#!/usr/bin/env python3
"""Write the frozen task list of the study from the qualification results.

Takes the primary repositories, and replaces each one that has too few tasks with
the next reserve that has enough. run.py starts only from this list. It stops with
exit 1 when the study is abandoned.

Usage: manifest.py --qualification data/qualification --out data/tasks.json [--pilot]
"""

import argparse
import json
import pathlib
import sys

import harness

DESIGN = harness.CONFIG["design"]


def read_rows(folder, repository):
    path = folder / f"{repository.replace('/', '__')}.jsonl"
    if not path.exists():
        return None
    return [json.loads(line) for line in path.read_text().splitlines()]


def select(folder, primary, reserve):
    """Return the used repositories with their tasks, and the counts of all."""
    waiting, used, counts = list(reserve), {}, {}
    for name in primary:
        while name:
            rows = read_rows(folder, name)
            if rows is None:
                raise SystemExit(f"{name} has no qualification result")
            tasks = [row for row in rows if row["qualified"]][: DESIGN["tasks_per_repository"]]
            counts[name] = {"candidates_visited": len(rows), "tasks": len(tasks)}
            if len(tasks) >= DESIGN["min_tasks_per_repository"]:
                used[name] = tasks
                break
            name = waiting.pop(0) if waiting else None
    return used, counts


def read_tasks(path):
    manifest = json.loads(path.read_text())
    if manifest["status"] == "abandoned":
        raise SystemExit("the study is abandoned: too few tasks qualify")
    return manifest["tasks"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qualification", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--pilot", action="store_true", help="take all results, without the minimums")
    args = parser.parse_args()
    if args.pilot:
        rows = [json.loads(line) for f in sorted(args.qualification.glob("*.jsonl")) for line in f.read_text().splitlines()]
        tasks, counts = [row for row in rows if row["qualified"]], {}
        status = "pilot"
    else:
        data = json.loads((harness.STUDY / "data" / "corpus_selection.json").read_text())
        used, counts = select(args.qualification, data["primary"], data["reserve"])
        tasks = [task for rows in used.values() for task in rows]
        enough = len(tasks) >= DESIGN["min_tasks"] and len(used) >= DESIGN["min_repositories"]
        status = "ready" if enough else "abandoned"
    args.out.write_text(json.dumps({"status": status, "repositories": counts, "tasks": tasks}, indent=1) + "\n")
    print(f"{status}: {len(tasks)} tasks from {len({task['repository'] for task in tasks})} repositories")
    return 1 if status == "abandoned" else 0


if __name__ == "__main__":
    sys.exit(main())
