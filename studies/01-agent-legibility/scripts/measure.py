"""Run Fallow at each task's base commit and extract the gold-file predictors.

Usage: python -I scripts/measure.py <tasks.csv> <repo> [<repo> ...]

Set SHARD=i/n to measure every n-th task from offset i, in its own worktree.

One git worktree per repository under work/wt/. Results are cached per
instance in work/cache/<instance_id>.json, so a rerun skips finished tasks.
"""

import csv
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "work")
FALLOW = os.path.join(ROOT, "target", "release", "fallow")
TIMEOUT = 900
SHARD = os.environ.get("SHARD", "0/1")
WT_SUFFIX = "" if SHARD == "0/1" else "_s" + SHARD.replace("/", "of")
SOURCE_EXT = re.compile(r"\.(m|c)?(j|t)sx?$|\.(vue|svelte|astro)$")
DEAD_KEYS = ("unused_exports", "unused_types", "unused_enum_members", "unused_class_members")


def sh(args, cwd, env=None, ok=(0,)):
    r = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    if r.returncode not in ok:
        raise RuntimeError(f"{args[:3]} exit {r.returncode}: {r.stderr[-400:]}")
    return r.stdout


def fallow(args, cwd, clock=None, ok=(0, 1)):
    env = dict(os.environ)
    env["FALLOW_TELEMETRY_DISABLED"] = "1"
    env["DO_NOT_TRACK"] = "1"
    if clock is not None:
        env["FALLOW_CLOCK_EPOCH"] = str(clock)
    out = sh([FALLOW, *args, "--format", "json", "--quiet"], cwd, env, ok=ok)
    return json.loads(out)


def checkout(repo, sha):
    src = os.path.join(WORK, "repos", repo.replace("/", "_"))
    wt = os.path.join(WORK, "wt", repo.replace("/", "_") + WT_SUFFIX)
    if not os.path.isdir(wt):
        sh(["git", "worktree", "add", "-q", "--detach", wt, sha], src)
    else:
        sh(["git", "checkout", "-q", "-f", "--detach", sha], wt)
        sh(["git", "clean", "-q", "-fdx", "-e", ".fallow"], wt)
    clock = int(sh(["git", "log", "-1", "--format=%ct", "HEAD"], wt).strip())
    return wt, clock


def word_re(term):
    return re.compile(r"(?<![A-Za-z0-9_$])" + re.escape(term) + r"(?![A-Za-z0-9_$])")


def search_term(path, name):
    if name != "default":
        return name
    stem = os.path.basename(path).split(".")[0]
    if stem == "index":
        stem = os.path.basename(os.path.dirname(path)) or stem
    return stem


def overlaps(start, end, ranges):
    return any(a <= end and start <= b for a, b in ranges)


def measure(task, gold):
    wt, clock = checkout(task["repo"], task["base_sha"])
    files = [f for f in gold["gold_files"] if os.path.isfile(os.path.join(wt, f))]
    gset = set(files)
    rec = {"instance_id": task["instance_id"], "gold_files_present": len(files), "clock": clock}

    t0 = time.time()
    d = fallow(["dupes"], wt)
    groups = [g for g in d["clone_groups"] if any(i["file"] in gset for i in g["instances"])]
    rec["clone_groups"] = len(groups)
    rec["clone_siblings"] = sum(1 for g in groups for i in g["instances"] if i["file"] not in gset)
    rec["clone_groups_omitted"] = d.get("clone_groups_omitted", 0)

    h = fallow(["health", "--hotspots", "--since", "1y"], wt, clock=clock)
    cc = h.get("change_coupling") or {}
    pairs = [p for p in cc.get("pairs", []) if p["path_a"] in gset or p["path_b"] in gset]
    rec["hidden_coupling"] = len(pairs)
    rec["hidden_coupling_strong"] = sum(1 for p in pairs if p.get("strong"))
    rec["commits_analyzed"] = cc.get("commits_analyzed", 0)
    disp = [x.get("median_files_per_commit") for x in h.get("hotspots", []) if x["path"] in gset]
    disp = [x for x in disp if x is not None]
    rec["dispersion_files"] = max(disp) if disp else None

    dc = fallow(["dead-code"], wt)
    dead = sum(1 for x in dc.get("unused_files", []) if x["path"] in gset)
    for k in DEAD_KEYS:
        dead += sum(1 for x in dc.get(k, []) if x.get("path") in gset)
    rec["dead_code"] = dead

    cx = fallow(["health", "--complexity", "--max-cyclomatic", "1", "--max-cognitive", "0",
                 "--max-crap", "1000000000"], wt)
    cyc, cog = 1, 0
    for f in cx.get("findings", []):
        if f.get("path") not in gset or "cyclomatic" not in f:
            continue
        end = f["line"] + max(f.get("line_count", 1), 1) - 1
        if overlaps(f["line"], end, gold["old_lines"].get(f["path"], [])):
            cyc = max(cyc, f["cyclomatic"])
            cog = max(cog, f["cognitive"])
    rec["cyclomatic"], rec["cognitive"] = cyc, cog

    edges = hidden = 0
    texts = {}
    for f in files:
        if not SOURCE_EXT.search(f):
            continue
        tr = fallow(["dead-code", "--trace-file", f], wt, ok=(0, 1, 2))
        if tr.get("error"):
            # a file outside the module graph (ignored or not discovered) has no edges
            if "not found in module graph" not in tr.get("message", ""):
                raise RuntimeError(f"trace {f}: {tr.get('message')}")
            rec["gold_files_outside_graph"] = rec.get("gold_files_outside_graph", 0) + 1
            continue
        for ex in tr.get("exports", []):
            pat = word_re(search_term(f, ex["name"]))
            for ref in ex.get("referenced_by", []):
                cons = ref["from_file"]
                if cons not in texts:
                    try:
                        with open(os.path.join(wt, cons), errors="replace") as fh:
                            texts[cons] = fh.read()
                    except OSError:
                        texts[cons] = ""
                edges += 1
                hidden += 0 if pat.search(texts[cons]) else 1
    rec["search_edges"], rec["search_gap"] = edges, hidden
    rec["seconds"] = round(time.time() - t0, 1)
    return rec


def main():
    tasks_csv, repos = sys.argv[1], set(sys.argv[2:])
    cache = os.path.join(WORK, "cache")
    os.makedirs(cache, exist_ok=True)
    tasks = [t for t in csv.DictReader(open(tasks_csv)) if t["repo"] in repos]
    tasks.sort(key=lambda t: (t["repo"], t["base_sha"]))
    i, n = (int(x) for x in SHARD.split("/"))
    tasks = tasks[i::n]
    for i, t in enumerate(tasks):
        out = os.path.join(cache, t["instance_id"] + ".json")
        if os.path.exists(out):
            continue
        gold = json.load(open(os.path.join(WORK, "gold", t["instance_id"] + ".json")))
        try:
            rec = measure(t, gold)
        except Exception as e:  # recorded as an exclusion, with the reason
            rec = {"instance_id": t["instance_id"], "error": str(e)[:500]}
        with open(out, "w") as fh:
            json.dump(rec, fh)
        print(f"[{i + 1}/{len(tasks)}] {t['instance_id']} {rec.get('seconds', rec.get('error', ''))}",
              flush=True)


if __name__ == "__main__":
    main()
