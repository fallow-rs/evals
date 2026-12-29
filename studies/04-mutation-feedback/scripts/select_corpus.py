#!/usr/bin/env python3
"""Recount the candidate fix commits of the pinned corpus.

Reads data/corpus_selection.json, which holds the eligible repositories in seeded
order, and checks each candidate count and the primary and reserve lists.
Clones have no file contents, so a full check needs little disk space.

Usage: select_corpus.py --work-dir work/study04
"""

import argparse
import concurrent.futures
import hashlib
import json
import pathlib
import re
import subprocess
import sys

STUDY = pathlib.Path(__file__).resolve().parent.parent
SEED = "04-mutation-feedback"
SINCE = "2026-07-01"
MIN_CANDIDATES = 30
PRIMARY, RESERVE = 24, 12
CODE = re.compile(r"\.[cm]?[jt]sx?$")
TEST = re.compile(r"(\.(test|spec)\.[cm]?[jt]sx?$)|(^|/)(__tests__|tests?|e2e|__mocks__|fixtures)/")
NOT_SOURCE = re.compile(r"\.d\.ts$|\.config\.")
FIX = re.compile(r"fix(e[ds]|ing)?\b", re.IGNORECASE)


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def is_candidate(subject, files):
    tests = [f for f in files if CODE.search(f) and TEST.search(f)]
    sources = [f for f in files if CODE.search(f) and not TEST.search(f) and not NOT_SOURCE.search(f)]
    return bool(FIX.match(subject) and len(files) <= 30 and tests and 1 <= len(sources) <= 3)


def count_candidates(repo, work_dir):
    clone = work_dir / repo["name"].replace("/", "__")
    if not clone.is_dir():
        git("clone", "-q", "--filter=blob:none", "--no-checkout", "--single-branch",
            f"--shallow-since={SINCE}", f"https://github.com/{repo['name']}", str(clone))
    log = git("-C", str(clone), "-c", "diff.renames=false", "log", "--first-parent", "--no-merges",
              f"--since={SINCE}", "--name-only", "--format=%x00%s", repo["commit"])
    count = 0
    for entry in log.split("\0")[1:]:
        subject, *files = entry.split("\n")
        count += is_candidate(subject, [f for f in files if f])
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=pathlib.Path, required=True)
    args = parser.parse_args()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads((STUDY / "data" / "corpus_selection.json").read_text())
    repos = data["repositories"]
    errors = []

    keys = [hashlib.sha256(f"{SEED}:{r['name']}".encode()).hexdigest() for r in repos]
    if keys != sorted(keys):
        errors.append("repositories are not in seeded order")

    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        counts = list(pool.map(lambda r: count_candidates(r, args.work_dir), repos))
    for repo, count in zip(repos, counts):
        if count != repo["candidates"]:
            errors.append(f"{repo['name']}: {count} candidates, recorded {repo['candidates']}")

    kept = [r["name"] for r, count in zip(repos, counts) if count >= MIN_CANDIDATES]
    if kept[:PRIMARY] != data["primary"]:
        errors.append("primary list differs")
    if kept[PRIMARY:PRIMARY + RESERVE] != data["reserve"]:
        errors.append("reserve list differs")

    print("\n".join(errors) if errors else f"OK: {len(repos)} repositories checked")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
