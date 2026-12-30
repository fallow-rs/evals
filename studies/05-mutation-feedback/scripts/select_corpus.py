#!/usr/bin/env python3
"""List and check the candidate fix commits of the pinned corpus.

Reads data/corpus_selection.json, which holds the eligible repositories in seeded
order, and checks each candidate list and the primary and reserve lists.
data/repository_screen.csv holds the screen that gave the eligible repositories.
Clones have no file contents, so a full check needs little disk space.

Usage: select_corpus.py --work-dir work/study05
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
# The study had number 04 when it selected the corpus. The string stays, so that
# the selection stays.
SEED = "04-mutation-feedback"
START = 1782864000  # 2026-07-01T00:00:00Z
FETCH_SINCE = "2026-06-01T00:00:00Z"  # early enough to include each parent
MIN_CANDIDATES = 30
PRIMARY, RESERVE = 24, 12
CODE = re.compile(r"\.[cm]?[jt]sx?$")
TEST_FILE = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$")
TEST_SUPPORT = re.compile(r"(\.(test|spec)\.[cm]?[jt]sx?$)|(^|/)(__tests__|tests?|e2e|__mocks__|fixtures)/")
NOT_SOURCE = re.compile(r"\.d\.ts$|\.config\.")
FIX = re.compile(r"fix(e[ds]|ing)?\b", re.IGNORECASE)


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def is_candidate(subject, files):
    sources = [
        f for f in files
        if CODE.search(f) and not TEST_SUPPORT.search(f) and not NOT_SOURCE.search(f)
    ]
    has_test = any(TEST_FILE.search(f) for f in files)
    return bool(FIX.match(subject)) and len(files) <= 30 and has_test and 1 <= len(sources) <= 3


def list_candidates(repo, work_dir):
    clone = work_dir / repo["name"].replace("/", "__")
    if not clone.is_dir():
        git("init", "-q", "--bare", str(clone))
        git("-C", str(clone), "fetch", "-q", "--filter=blob:none", f"--shallow-since={FETCH_SINCE}",
            f"https://github.com/{repo['name']}", repo["commit"])
    log = git("-C", str(clone), "-c", "diff.renames=false", "log", "--first-parent", "--no-merges",
              "--name-only", "--format=%x00%H %ct %s", repo["commit"])
    candidates = []
    for entry in log.split("\0")[1:]:
        header, *files = entry.split("\n")
        sha, committed, subject = (header.split(" ", 2) + [""])[:3]
        if int(committed) >= START and is_candidate(subject, [f for f in files if f]):
            candidates.append(sha)
    return candidates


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
        found = list(pool.map(lambda r: list_candidates(r, args.work_dir), repos))
    for repo, shas in zip(repos, found):
        digest = hashlib.sha256("\n".join(sorted(shas)).encode()).hexdigest()
        if len(shas) != repo["candidates"] or digest != repo["candidates_sha256"]:
            errors.append(f"{repo['name']}: {len(shas)} candidates differ from the record")

    kept = [r["name"] for r, shas in zip(repos, found) if len(shas) >= MIN_CANDIDATES]
    if kept[:PRIMARY] != data["primary"]:
        errors.append("primary list differs")
    if kept[PRIMARY:PRIMARY + RESERVE] != data["reserve"]:
        errors.append("reserve list differs")

    print("\n".join(errors) if errors else f"OK: {len(repos)} repositories checked")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
