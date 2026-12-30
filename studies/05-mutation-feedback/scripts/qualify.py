#!/usr/bin/env python3
"""Find the tasks of each repository and build their two trees.

Visits the candidate commits of a repository in seeded order, and keeps the first
ones that meet the five conditions of the pre-registration. Each task gets two
images, `study05/<task>:buggy` and `study05/<task>:fixed`. Runs no agent and no
Fallow command.

Usage: qualify.py --work-dir work/study05 --out data/qualification [--only owner/name]
       qualify.py --work-dir work/study05 --out work/pilot --pilot owner/name@<sha>
"""

import argparse
import hashlib
import json
import pathlib
import shlex
import subprocess
import sys

import harness
import select_corpus
from harness import Rejected

INSTALL = {
    "pnpm-lock.yaml": "pnpm install --frozen-lockfile --ignore-scripts",
    "package-lock.json": "npm ci --ignore-scripts --no-audit --no-fund",
    "bun.lock": "bun install --frozen-lockfile --ignore-scripts",
    "bun.lockb": "bun install --frozen-lockfile --ignore-scripts",
}
YARN = ('case "$(yarn --version)" in 1.*) yarn install --frozen-lockfile --ignore-scripts;;'
        " *) YARN_ENABLE_SCRIPTS=0 yarn install --immutable;; esac")


def git(clone, *args, text=True):
    return subprocess.run(["git", "-C", str(clone), *args], check=True, capture_output=True, text=text).stdout


def seeded(shas):
    return sorted(shas, key=lambda sha: hashlib.sha256(f"{select_corpus.SEED}:{sha}".encode()).hexdigest())


def package_of(path, manifests):
    for parent in pathlib.PurePosixPath(path).parents:
        if str(parent) in manifests:
            return str(parent)
    return None


def read_change(clone, sha):
    parent = git(clone, "rev-parse", f"{sha}^").strip()
    diff = git(clone, "-c", "diff.renames=false", "diff", "--name-status", "-z", parent, sha).split("\0")
    status = dict(zip(diff[1::2], diff[0::2]))
    listing = git(clone, "ls-tree", "-r", "--name-only", "-z", parent).split("\0")
    manifests = {str(pathlib.PurePosixPath(p).parent) for p in listing
                 if pathlib.PurePosixPath(p).name == "package.json"}

    def content(path):
        return None if status[path] == "D" else git(clone, "show", f"{sha}:{path}", text=False)

    sources = sorted(p for p in status if harness.is_source(p))
    tests = sorted(p for p in status if harness.is_test(p))
    snapshots = sorted(p for p in status if harness.SNAPSHOT.search(p))
    packages = {package_of(p, manifests) for p in sources + tests}
    if len(packages) != 1 or None in packages:
        raise Rejected(1, f"changed files are in {len(packages)} packages")
    numstat = git(clone, "-c", "diff.renames=false", "diff", "--numstat", parent, sha, "--", *sources)
    lines = sum(int(n) for row in numstat.splitlines() for n in row.split("\t")[:2] if n != "-")
    return {
        "parent": parent, "package": packages.pop(), "lines": lines, "sources": sources,
        "tests": [p for p in tests if status[p] != "D"],
        "fix": {p: content(p) for p in sources},
        "regression": {p: content(p) for p in tests + snapshots},
    }


def install_command(box):
    present = set(box.must("ls -a").split())
    for lockfile, command in INSTALL.items():
        if lockfile in present:
            return command
    if "yarn.lock" in present:
        return YARN
    raise Rejected(2, "no lockfile at the root")


def build_trees(clone, change, image):
    archive = git(clone, "archive", "--format=tar", change["parent"], text=False)
    with harness.container(harness.BASE_IMAGE, network="bridge") as box:
        box.must("tar -xf -", data=archive)
        names = " -o ".join(f"-name {shlex.quote(name)}" for name in harness.AGENT_FILES)
        box.must(f"find . \\( {names} \\) -prune -exec rm -rf {{}} +")
        command = install_command(box)
        code, out, err = box.exec(command, seconds=1200)
        if code:
            raise Rejected(2, f"{command} exited {code}: {(err or out)[-400:]}")
        change["install"] = command
        change["buggy_tree"] = harness.reset_git(box)
        change["buggy_image"] = box.commit(f"{image}:buggy")
        sources = " ".join(map(shlex.quote, change["sources"]))
        reader = box.add_tool("export-names.mjs")
        before = box.exec(f"node {reader} {sources}")
        box.write(change["fix"])
        after = box.exec(f"node {reader} {sources}")
        if before[0] or after[0] or json.loads(before[1]) != json.loads(after[1]):
            raise Rejected(3, "the exported names differ, or a source file is new, removed, or not parsed")
        change["fixed_tree"] = harness.reset_git(box)
        change["fixed_image"] = box.commit(f"{image}:fixed")


def repeat(image, where, *, files=None, overlay=None):
    """Run the tests in new containers. A suite stops at its first bad run."""
    reports = []
    for _ in range(harness.REPEATS):
        with harness.container(image) as box:
            if overlay:
                box.write(overlay)
            reports.append(harness.run_vitest(box, where, files=files))
        if files is None and harness.failure(reports[-1]):
            break
    return reports


def check_suites(change, image):
    with harness.container(f"{image}:fixed") as box:
        where = harness.test_command(box, change["package"])
    change["test_directory"], change["test_command"], change["test_scope"] = where
    for tree in ("buggy", "fixed"):
        reason = harness.failure(repeat(f"{image}:{tree}", where)[-1])
        if reason:
            raise Rejected(4, f"{tree} tree: {reason}")
    if not change["tests"]:
        raise Rejected(5, "the fix only removes test files")
    fixed = repeat(f"{image}:fixed", where, files=change["tests"], overlay=change["regression"])
    buggy = repeat(f"{image}:buggy", where, files=change["tests"], overlay=change["regression"])
    regressions = harness.detections(fixed, buggy)
    if not regressions:
        reasons = [harness.problem(report) for report in fixed + buggy if harness.problem(report)]
        raise Rejected(5, f"no regression test case of the fix detects the change {reasons[:1]}")
    change["regressions"] = sorted(regressions)


def qualify(repository, clone, sha):
    git(clone, "fetch", "-q", "--depth=2", f"https://github.com/{repository}", sha)
    task = f"{repository.replace('/', '__').lower()}__{sha[:12]}"
    image = f"study05/{task}"
    row = {"task": task, "repository": repository, "fix": sha, "qualified": False}
    try:
        change = read_change(clone, sha)
        if change["lines"] > 100:
            raise Rejected(3, f"{change['lines']} changed source lines")
        build_trees(clone, change, image)
        check_suites(change, image)
    except Rejected as reason:
        harness.docker("rmi", "-f", f"{image}:buggy", f"{image}:fixed", check=False)
        return {**row, "failed_condition": reason.condition, "detail": reason.detail}
    for key in ("fix", "regression"):
        change.pop(key)
    return {**row, **change, "qualified": True, "fix": sha}


def run_repository(name, shas, args):
    out = args.out / f"{name.replace('/', '__')}.jsonl"
    rows = [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
    done = {row["fix"] for row in rows}
    clone = args.work_dir / "full" / name.replace("/", "__")
    if not clone.is_dir():
        clone.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", "--bare", str(clone)], check=True)
    for sha in shas:
        if sum(row["qualified"] for row in rows) >= harness.CONFIG["design"]["tasks_per_repository"]:
            break
        if sha in done:
            continue
        row = qualify(name, clone, sha)
        rows.append(row)
        with out.open("a") as stream:
            stream.write(json.dumps(row) + "\n")
        result = "qualified" if row["qualified"] else f"condition {row['failed_condition']}: {row['detail'][:160]}"
        print(f"{name} {sha[:12]} {result}", flush=True)
    return name, sum(row["qualified"] for row in rows), len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--only", action="append", help="repository of the corpus")
    parser.add_argument("--pilot", help="owner/name@sha of a repository outside the corpus")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    data = json.loads((harness.STUDY / "data" / "corpus_selection.json").read_text())
    corpus = data["primary"] + data["reserve"]

    if args.pilot:
        name, _, commit = args.pilot.partition("@")
        if name in corpus:
            parser.error(f"{name} is in the corpus")
        repositories, reserves = [{"name": name, "commit": commit}], []
    else:
        wanted = args.only or data["primary"]
        repositories = [r for r in data["repositories"] if r["name"] in wanted and r["name"] in corpus]
        reserves = [] if args.only else [r for r in data["repositories"] if r["name"] in data["reserve"]]
    lists = args.work_dir / "lists"
    lists.mkdir(parents=True, exist_ok=True)

    # A repository with too few tasks adds the next reserve to the queue.
    queue = list(repositories)
    while queue:
        repository = queue.pop(0)
        shas = seeded(select_corpus.list_candidates(repository, lists))
        name, tasks, visited = run_repository(repository["name"], shas, args)
        print(f"{name}: {tasks} tasks from {visited} candidates", flush=True)
        if tasks < harness.CONFIG["design"]["min_tasks_per_repository"] and reserves:
            queue.append(reserves.pop(0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
