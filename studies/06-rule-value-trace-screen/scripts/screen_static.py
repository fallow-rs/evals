#!/usr/bin/env python3
"""Deterministic Stage 1 static screen and Stage 2 30-task selection for Study 06.

Downloads the pinned AmazonScience/SWE-PolyBench test parquet, excludes any task
overlapping Study 01, selects up to 30 eligible tasks per eligible repository
(<= 250 MB, 5 JS/TS repos), runs pinned fallow 4.1.0 duplication and dead-code
at each task's base_commit, writes data/static_screen.csv and
data/selected_agent_tasks.csv, and caches raw Fallow artifacts + task payloads in
work/ (untracked) for run_traces.py.

Usage:
  uv run --with pandas --with pyarrow python3 studies/06-rule-value-trace-screen/scripts/screen_static.py
"""

import csv
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import pandas as pd

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STUDY_DIR = os.path.dirname(SCRIPT_DIR)
REPO_ROOT = os.path.dirname(os.path.dirname(STUDY_DIR))
sys.path.insert(0, SCRIPT_DIR)

from common import (  # noqa: E402
    compute_static_metrics,
    extract_fallow_artifacts,
    extract_gold_info,
    resolve_fallow_binary,
    run_fallow_json,
    sha256_hex,
)

POLYBENCH_REV = "d56445f9940eae4e9d2974ec66820c2f1d7754e6"
POLYBENCH_PARQUET_URL = (
    "https://huggingface.co/datasets/AmazonScience/SWE-PolyBench/"
    "resolve/refs%2Fconvert%2Fparquet/default/test/0000.parquet"
)

ELIGIBLE_REPOS = (
    "coder/code-server",
    "prettier/prettier",
    "serverless/serverless",
    "sveltejs/svelte",
    "tailwindlabs/tailwindcss",
)
POOL_PER_REPO = 30
MAX_SOURCE_LINES = 200
AGENT_TARGET_N = 30
AGENT_MAX_PER_REPO = 8
STRATUM_QUOTA = 10


def load_study01_overlaps() -> tuple[set[tuple[str, int]], set[str]]:
    prs = set()
    shas = set()
    for name in ("tasks_primary.csv", "tasks_check.csv"):
        p = os.path.join(REPO_ROOT, "studies", "01-agent-legibility", "data", name)
        with open(p, encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                shas.add(row["base_sha"].strip())
                m = re.search(r"/pull/(\d+)$", row.get("pr_url", ""))
                if m:
                    prs.add((row["repo"].strip(), int(m.group(1))))
    return prs, shas


def ensure_parquet(work_dir: str) -> str:
    path = os.path.join(work_dir, "swe_polybench_test.parquet")
    if not os.path.isfile(path):
        os.makedirs(work_dir, exist_ok=True)
        print(f"Downloading SWE-PolyBench parquet -> {path}", flush=True)
        urllib.request.urlretrieve(POLYBENCH_PARQUET_URL, path)
    return path


def select_pool(df: pd.DataFrame) -> list[dict]:
    s01_prs, s01_shas = load_study01_overlaps()
    by_repo = {r: [] for r in ELIGIBLE_REPOS}

    for _, row in df.iterrows():
        repo = str(row["repo"])
        if repo not in by_repo:
            continue
        lang = str(row.get("language", ""))
        if lang.lower() not in ("javascript", "typescript"):
            continue
        pr_num = int(row["pull_number"])
        base_sha = str(row["base_commit"]).strip()
        if (repo, pr_num) in s01_prs or base_sha in s01_shas:
            continue
        stmt = str(row.get("problem_statement") or "").strip()
        if not stmt:
            continue
        patch = str(row.get("patch") or "")
        ginfo = extract_gold_info(patch)
        if not ginfo["gold_files"]:
            continue
        if ginfo["lines_changed"] < 1 or ginfo["lines_changed"] > MAX_SOURCE_LINES:
            continue
        iid = str(row["instance_id"])
        by_repo[repo].append(
            {
                "instance_id": iid,
                "repo": repo,
                "language": lang,
                "pull_number": pr_num,
                "base_commit": base_sha,
                "task_category": str(row.get("task_category") or ""),
                "created_at": str(row.get("created_at") or ""),
                "problem_statement": stmt,
                "patch": patch,
                "gold_info": ginfo,
                "pool_hash": sha256_hex(f"06-rule-value-trace-screen:pool:{iid}"),
                "agent_hash": sha256_hex(f"06-rule-value-trace-screen:agent:{iid}"),
            }
        )

    selected = []
    for repo in ELIGIBLE_REPOS:
        cands = sorted(by_repo[repo], key=lambda x: x["pool_hash"])
        chosen = cands[:POOL_PER_REPO]
        print(f"Pool {repo}: {len(chosen)} / {len(cands)} eligible", flush=True)
        selected.extend(chosen)
    return selected


def ensure_repo_clone(repo: str, work_dir: str) -> str:
    repos_dir = os.path.join(work_dir, "repos")
    os.makedirs(repos_dir, exist_ok=True)
    dest = os.path.join(repos_dir, repo.replace("/", "__"))
    if not os.path.isdir(os.path.join(dest, ".git")):
        url = f"https://github.com/{repo}.git"
        print(f"Cloning {repo} (blobless)...", flush=True)
        subprocess.run(
            ["git", "clone", "--filter=blob:none", "--no-checkout", url, dest],
            check=True,
            timeout=600,
        )
    return dest


def checkout_worktree(repo_dir: str, wt_dir: str, sha: str) -> None:
    # Ensure commit is present locally
    chk = subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=repo_dir)
    if chk.returncode != 0:
        subprocess.run(["git", "fetch", "--depth=1", "origin", sha], cwd=repo_dir, check=True, timeout=300)
    if not os.path.isdir(wt_dir):
        os.makedirs(os.path.dirname(wt_dir), exist_ok=True)
        subprocess.run(["git", "worktree", "add", "-q", "--detach", wt_dir, sha], cwd=repo_dir, check=True, timeout=300)
    else:
        subprocess.run(["git", "checkout", "-q", "-f", "--detach", sha], cwd=wt_dir, check=True, timeout=300)
        subprocess.run(["git", "clean", "-q", "-fdx"], cwd=wt_dir, check=True, timeout=300)


def select_agent_tasks(static_rows: list[dict]) -> list[dict]:
    """Deterministic stratified round-robin selection of 30 enriched tasks."""
    enriched = [
        r
        for r in static_rows
        if r["status"] == "ok" and (int(r["has_clone_siblings"]) == 1 or int(r["has_dead_code_in_gold"]) == 1)
    ]
    for r in enriched:
        if int(r["has_clone_siblings"]) == 1 and int(r["has_dead_code_in_gold"]) == 1:
            r["enrichment_stratum"] = "both"
        elif int(r["has_clone_siblings"]) == 1:
            r["enrichment_stratum"] = "clone_only"
        else:
            r["enrichment_stratum"] = "dead_code_only"

    enriched.sort(key=lambda r: r["agent_hash"])
    selected = []
    selected_ids = set()
    repo_counts = {repo: 0 for repo in ELIGIBLE_REPOS}

    def pick_round_robin(pool: list[dict], limit: int, max_per_repo: int | None) -> None:
        by_repo = {repo: [] for repo in ELIGIBLE_REPOS}
        for r in pool:
            if r["instance_id"] not in selected_ids:
                by_repo[r["repo"]].append(r)
        picked = 0
        while picked < limit and len(selected) < AGENT_TARGET_N:
            progressed = False
            for repo in ELIGIBLE_REPOS:
                if picked >= limit or len(selected) >= AGENT_TARGET_N:
                    break
                if max_per_repo is not None and repo_counts[repo] >= max_per_repo:
                    continue
                if by_repo[repo]:
                    item = by_repo[repo].pop(0)
                    selected.append(item)
                    selected_ids.add(item["instance_id"])
                    repo_counts[repo] += 1
                    picked += 1
                    progressed = True
            if not progressed:
                break

    for stratum in ("both", "clone_only", "dead_code_only"):
        sub = [r for r in enriched if r["enrichment_stratum"] == stratum]
        pick_round_robin(sub, STRATUM_QUOTA, AGENT_MAX_PER_REPO)

    if len(selected) < AGENT_TARGET_N:
        pick_round_robin(enriched, AGENT_TARGET_N - len(selected), AGENT_MAX_PER_REPO)
    if len(selected) < AGENT_TARGET_N:
        pick_round_robin(enriched, AGENT_TARGET_N - len(selected), None)

    for idx, r in enumerate(selected, start=1):
        r["selection_order"] = idx
    return selected


def main() -> int:
    work_dir = os.path.join(STUDY_DIR, "work")
    data_dir = os.path.join(STUDY_DIR, "data")
    cache_dir = os.path.join(work_dir, "fallow_cache")
    tasks_dir = os.path.join(work_dir, "task_payloads")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)
    os.makedirs(tasks_dir, exist_ok=True)

    fallow_bin = resolve_fallow_binary()
    print(f"Using fallow binary: {fallow_bin}", flush=True)

    pq_path = ensure_parquet(work_dir)
    df = pd.read_parquet(pq_path)
    pool = select_pool(df)
    print(f"Total static screen pool: {len(pool)} tasks across {len(ELIGIBLE_REPOS)} repos", flush=True)

    static_rows = []
    wt_root = os.path.join(work_dir, "wt")

    for repo in ELIGIBLE_REPOS:
        repo_tasks = [t for t in pool if t["repo"] == repo]
        if not repo_tasks:
            continue
        repo_dir = ensure_repo_clone(repo, work_dir)
        wt_dir = os.path.join(wt_root, repo.replace("/", "__"))

        for idx, t in enumerate(repo_tasks, start=1):
            iid = t["instance_id"]
            payload_path = os.path.join(tasks_dir, f"{iid}.json")
            with open(payload_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "instance_id": iid,
                        "repo": repo,
                        "language": t["language"],
                        "pull_number": t["pull_number"],
                        "base_commit": t["base_commit"],
                        "task_category": t["task_category"],
                        "problem_statement": t["problem_statement"],
                        "patch": t["patch"],
                        "gold_info": t["gold_info"],
                    },
                    fh,
                )

            cache_path = os.path.join(cache_dir, f"{iid}.json")
            if os.path.isfile(cache_path):
                with open(cache_path, encoding="utf-8") as fh:
                    cached = json.load(fh)
                static_rows.append(cached["row"])
                continue

            t0 = time.time()
            row = {
                "instance_id": iid,
                "repo": repo,
                "language": t["language"],
                "pull_number": t["pull_number"],
                "base_commit": t["base_commit"],
                "task_category": t["task_category"],
                "gold_files_existing": len(t["gold_info"]["gold_files"]),
                "source_lines_changed": t["gold_info"]["lines_changed"],
                "pool_hash": t["pool_hash"],
                "agent_hash": t["agent_hash"],
                "status": "ok",
                "error": "",
                "clone_groups_touching_gold": 0,
                "clone_sibling_files_outside_gold": 0,
                "has_clone_siblings": 0,
                "gold_coedited_clone_groups": 0,
                "has_gold_coedited_clone": 0,
                "unused_files_total_repo": 0,
                "dead_files_in_gold": 0,
                "dead_symbols_in_gold": 0,
                "dead_code_findings_in_gold": 0,
                "has_dead_code_in_gold": 0,
                "gold_touches_dead_code": 0,
                "fallow_seconds": 0.0,
            }
            artifacts = None
            try:
                checkout_worktree(repo_dir, wt_dir, t["base_commit"])
                # Verify gold files exist at base_commit
                present = [f for f in t["gold_info"]["gold_files"] if os.path.isfile(os.path.join(wt_dir, f))]
                if not present:
                    raise RuntimeError("No gold source files present at base_commit")
                dup_json = run_fallow_json(fallow_bin, "duplication", wt_dir)
                dc_json = run_fallow_json(fallow_bin, "dead-code", wt_dir)
                artifacts = extract_fallow_artifacts(dup_json, dc_json)
                metrics = compute_static_metrics(t["gold_info"], artifacts)
                row.update(metrics)
            except Exception as exc:
                row["status"] = "error"
                row["error"] = str(exc)[:300]
            row["fallow_seconds"] = round(time.time() - t0, 2)

            with open(cache_path, "w", encoding="utf-8") as fh:
                json.dump({"row": row, "artifacts": artifacts}, fh)
            static_rows.append(row)
            print(
                f"[{repo} {idx}/{len(repo_tasks)}] {iid} status={row['status']} "
                f"clone={row['has_clone_siblings']} coedit={row['has_gold_coedited_clone']} "
                f"dead={row['has_dead_code_in_gold']} ({row['fallow_seconds']}s)",
                flush=True,
            )

    static_rows.sort(key=lambda r: (r["repo"], r["pool_hash"]))
    static_csv = os.path.join(data_dir, "static_screen.csv")
    fieldnames = list(static_rows[0].keys())
    with open(static_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(static_rows)
    print(f"Wrote {static_csv} ({len(static_rows)} rows)", flush=True)

    selected = select_agent_tasks(static_rows)
    sel_csv = os.path.join(data_dir, "selected_agent_tasks.csv")
    sel_fields = [
        "selection_order",
        "instance_id",
        "repo",
        "language",
        "pull_number",
        "base_commit",
        "enrichment_stratum",
        "has_clone_siblings",
        "has_gold_coedited_clone",
        "has_dead_code_in_gold",
        "gold_files_existing",
        "source_lines_changed",
        "agent_hash",
    ]
    with open(sel_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=sel_fields)
        w.writeheader()
        for r in selected:
            w.writerow({k: r[k] for k in sel_fields})
    print(f"Wrote {sel_csv} ({len(selected)} tasks)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
