"""Build the task tables (derived data only) from the downloaded datasets.

Inputs (not committed, under work/):
  work/data/msb/*.jsonl            Multi-SWE-bench ts/ and js/ splits
  work/experiments/evaluation/...  per-run results.json
  work/data/live/{js,ts}.parquet   SWE-bench-Live MultiLang splits
  work/data/live_runs/js_ts__*     SWE-bench-Live js_ts submission results

Outputs (committed):
  data/tasks_primary.csv, data/tasks_check.csv
  data/runs_primary.csv, data/runs_check.csv
  work/gold/<instance_id>.json     gold file list and changed pre-image lines
                                   (derived, not committed)
"""

import csv
import glob
import json
import os
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
DATA = os.path.join(ROOT, "data")

TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|__mocks__|spec|specs|e2e|fixtures?|__snapshots__|test-utils?)(/|$)"
    r"|\.(test|spec|tests|e2e)\.[cm]?[jt]sx?$"
    r"|(^|/)test[-_][^/]*$"
)
DIFF_FILE = re.compile(r"^diff --git a/(.*?) b/(.*)$")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def is_test(path):
    return bool(TEST_PATH.search(path))


def parse_patch(patch):
    """Return per-file records: path, is_new, is_deleted, added, deleted, old lines."""
    files = []
    cur = None
    old_no = 0
    for line in patch.splitlines():
        m = DIFF_FILE.match(line)
        if m:
            cur = {"path": m.group(1), "new": False, "deleted": False,
                   "added": 0, "removed": 0, "old_lines": set()}
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("new file mode") or line == "--- /dev/null":
            cur["new"] = True
            continue
        if line.startswith("deleted file mode") or line == "+++ /dev/null":
            cur["deleted"] = True
            continue
        if line.startswith("--- ") or line.startswith("+++ "):
            continue
        h = HUNK.match(line)
        if h:
            old_no = int(h.group(1))
            continue
        if line.startswith("-"):
            cur["removed"] += 1
            cur["old_lines"].add(old_no)
            old_no += 1
        elif line.startswith("+"):
            cur["added"] += 1
            # pure insertion: mark the line before the insertion point
            cur["old_lines"].add(max(old_no - 1, 1))
        elif line.startswith(" ") or line == "":
            old_no += 1
    return files


def ranges(lines):
    out = []
    for n in sorted(lines):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def gold_record(instance_id, patch):
    files = parse_patch(patch)
    src = [f for f in files if not is_test(f["path"])]
    gold = [f for f in src if not f["new"]]
    rec = {
        "instance_id": instance_id,
        "files_changed": len(src),
        "lines_changed": sum(f["added"] + f["removed"] for f in src),
        "gold_files": [f["path"] for f in gold],
        "old_lines": {f["path"]: ranges(f["old_lines"]) for f in gold},
    }
    os.makedirs(os.path.join(WORK, "gold"), exist_ok=True)
    with open(os.path.join(WORK, "gold", instance_id + ".json"), "w") as fh:
        json.dump(rec, fh)
    return rec


def primary():
    runs = []
    for lang_dir, split in (("typescript", "ts"), ("javascript", "js")):
        for f in sorted(glob.glob(os.path.join(
                WORK, "experiments/evaluation", lang_dir, "verified/*/results/results.json"))):
            d = json.load(open(f))
            name = f.split("/verified/")[1].split("/")[0]
            runs.append({"split": split, "run": name, "total": d["total_instances"],
                         "resolved": set(d["resolved"]), "submitted": set(d["submitted_ids"])})
    tasks = []
    for f in sorted(glob.glob(os.path.join(WORK, "data/msb/*.jsonl"))):
        split = None
        with open(f) as fh:
            for line in fh:
                d = json.loads(line)
                iid = d["instance_id"]
                repo = f"{d['org']}/{d['repo']}"
                g = gold_record(iid, d["fix_patch"])
                tasks.append({"instance_id": iid, "repo": repo, "number": d["number"],
                              "base_sha": d["base"]["sha"], "g": g})
    ts_repos = {"darkreader/darkreader", "mui/material-ui", "vuejs/core"}
    rows = []
    run_rows = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for t in tasks:
        split = "ts" if t["repo"] in ts_repos else "js"
        rs = [r for r in runs if r["split"] == split]
        k = sum(t["instance_id"] in r["resolved"] for r in rs)
        for r in rs:
            run_rows[(split, r["run"])][t["repo"]][0] += t["instance_id"] in r["resolved"]
            run_rows[(split, r["run"])][t["repo"]][1] += 1
        rows.append({
            "instance_id": t["instance_id"], "repo": t["repo"], "split": split,
            "base_sha": t["base_sha"],
            "pr_url": f"https://github.com/{t['repo']}/pull/{t['number']}",
            "k": k, "n": len(rs),
            "files_changed": t["g"]["files_changed"], "lines_changed": t["g"]["lines_changed"],
            "gold_files_existing": len(t["g"]["gold_files"]),
        })
    write_csv(os.path.join(DATA, "tasks_primary.csv"), rows)
    write_runs(os.path.join(DATA, "runs_primary.csv"), run_rows)


def check():
    import pandas as pd
    runs = []
    for f in sorted(glob.glob(os.path.join(WORK, "data/live_runs/js_ts__*"))):
        d = json.load(open(f))
        split = "js" if "__js__" in f else "ts"
        name = os.path.basename(f).replace("js_ts__", "").rsplit("__", 2)[0]
        resolved = set(d.get("resolved_ids") or d.get("success_ids") or [])
        runs.append({"split": split, "run": name, "resolved": resolved})
    rows = []
    run_rows = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for split in ("js", "ts"):
        df = pd.read_parquet(os.path.join(WORK, "data/live", split + ".parquet"))
        rs = [r for r in runs if r["split"] == split]
        for _, d in df.iterrows():
            iid = d["instance_id"]
            g = gold_record(iid, d["patch"])
            k = sum(iid in r["resolved"] for r in rs)
            for r in rs:
                run_rows[(split, r["run"])][d["repo"]][0] += iid in r["resolved"]
                run_rows[(split, r["run"])][d["repo"]][1] += 1
            rows.append({
                "instance_id": iid, "repo": d["repo"], "split": split,
                "base_sha": d["base_commit"],
                "pr_url": f"https://github.com/{d['repo']}/pull/{d['pull_number']}",
                "k": k, "n": len(rs),
                "files_changed": g["files_changed"], "lines_changed": g["lines_changed"],
                "gold_files_existing": len(g["gold_files"]),
            })
    write_csv(os.path.join(DATA, "tasks_check.csv"), rows)
    write_runs(os.path.join(DATA, "runs_check.csv"), run_rows)


def write_csv(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(path, len(rows), file=sys.stderr)


def write_runs(path, run_rows):
    out = []
    for (split, run), per_repo in sorted(run_rows.items()):
        for repo, (res, tot) in sorted(per_repo.items()):
            out.append({"split": split, "run": run, "repo": repo, "resolved": res, "tasks": tot})
    write_csv(path, out)


if __name__ == "__main__":
    primary()
    check()
