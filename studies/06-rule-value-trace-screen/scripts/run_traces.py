#!/usr/bin/env python3
"""Run isolated OpenCode Go baseline agent traces on the 30 selected tasks for Study 06.

Reads data/selected_agent_tasks.csv and cached Fallow artifacts + task payloads
from work/, executes opencode-go/deepseek-v4-pro in a clean single-commit git
checkout with isolated XDG_CONFIG_HOME / OPENCODE_CONFIG (no MCP servers, no
user AGENTS.md/skills, web tools denied, fallow omitted from PATH), scores M1
and M2 deterministically via common.py, and writes data/agent_runs.csv and
data/mechanism_events.csv.

Resumable per task via work/agent_cache/<instance_id>.json.

Usage:
  python3 studies/06-rule-value-trace-screen/scripts/run_traces.py [--workers 2] [--limit 30]
"""

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STUDY_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)

from common import (  # noqa: E402
    STRIP_AGENT_FILES,
    evaluate_mechanisms,
    parse_opencode_trace,
)

MODEL_ID = "opencode-go/deepseek-v4-pro"
TASK_TIMEOUT_SECONDS = 300
MAX_RETRIES = 2
RETRY_BACKOFFS = (15, 60)

ALLOWED_PATH_TOOLS = (
    "opencode",
    "git",
    "rg",
    "grep",
    "egrep",
    "fgrep",
    "find",
    "sed",
    "awk",
    "cat",
    "head",
    "tail",
    "wc",
    "sort",
    "uniq",
    "diff",
    "ls",
    "pwd",
    "env",
    "sh",
    "bash",
    "zsh",
    "mkdir",
    "rm",
    "mv",
    "cp",
    "touch",
    "tr",
    "cut",
    "xargs",
    "dirname",
    "basename",
    "realpath",
    "stat",
    "nl",
    "which",
    "uname",
    "mktemp",
    "echo",
    "printf",
    "test",
    "true",
    "false",
    "date",
    "node",
    "python3",
)


def detect_opencode_version() -> str:
    r = subprocess.run(["opencode", "--version"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(f"opencode --version failed: {r.stderr.strip()}")
    return r.stdout.strip().splitlines()[0]


def build_clean_path_dir(dest_dir: str) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    for tool in ALLOWED_PATH_TOOLS:
        found = shutil.which(tool)
        if found and os.path.basename(found) != "fallow":
            link = os.path.join(dest_dir, tool)
            if not os.path.exists(link):
                os.symlink(found, link)
    return dest_dir


def build_isolated_config(cfg_root: str) -> str:
    oc_dir = os.path.join(cfg_root, "opencode")
    os.makedirs(oc_dir, exist_ok=True)
    cfg_path = os.path.join(oc_dir, "opencode.jsonc")
    with open(cfg_path, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "model": MODEL_ID,
                "permission": {
                    "edit": "allow",
                    "bash": "allow",
                    "webfetch": "deny",
                    "websearch": "deny",
                    "external_directory": "deny",
                },
                "mcp": {"servers": {}},
            },
            fh,
            indent=2,
        )
    return cfg_path


def materialize_clean_checkout(repo_dir: str, sha: str, dest_dir: str) -> None:
    """Export base_commit tree into dest_dir as a single-commit git repo with no history."""
    os.makedirs(dest_dir, exist_ok=True)
    p_arch = subprocess.Popen(
        ["git", "archive", "--format=tar", sha],
        cwd=repo_dir,
        stdout=subprocess.PIPE,
    )
    p_tar = subprocess.Popen(
        ["tar", "-xf", "-"],
        cwd=dest_dir,
        stdin=p_arch.stdout,
    )
    assert p_arch.stdout is not None
    p_arch.stdout.close()
    rc_tar = p_tar.wait()
    rc_arch = p_arch.wait()
    if rc_arch != 0 or rc_tar != 0:
        raise RuntimeError(f"git archive/tar failed for {sha}: arch={rc_arch}, tar={rc_tar}")

    for rel in STRIP_AGENT_FILES:
        target = os.path.join(dest_dir, rel)
        if os.path.isfile(target) or os.path.islink(target):
            os.unlink(target)

    subprocess.run(["git", "init", "-q"], cwd=dest_dir, check=True)
    subprocess.run(["git", "add", "-A"], cwd=dest_dir, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=benchmark",
            "-c",
            "user.email=benchmark@example.com",
            "commit",
            "-q",
            "--no-gpg-sign",
            "-m",
            "base snapshot",
        ],
        cwd=dest_dir,
        check=True,
    )


def run_one_task(
    task_row: dict,
    prompt_template: str,
    opencode_version: str,
    work_dir: str,
    clean_bin_dir: str,
) -> dict:
    iid = task_row["instance_id"]
    agent_cache_dir = os.path.join(work_dir, "agent_cache")
    traces_dir = os.path.join(work_dir, "traces")
    os.makedirs(agent_cache_dir, exist_ok=True)
    os.makedirs(traces_dir, exist_ok=True)

    cache_path = os.path.join(agent_cache_dir, f"{iid}.json")
    if os.path.isfile(cache_path):
        with open(cache_path, encoding="utf-8") as fh:
            return json.load(fh)

    with open(os.path.join(work_dir, "task_payloads", f"{iid}.json"), encoding="utf-8") as fh:
        payload = json.load(fh)
    with open(os.path.join(work_dir, "fallow_cache", f"{iid}.json"), encoding="utf-8") as fh:
        fcache = json.load(fh)
    artifacts = fcache["artifacts"]

    repo_dir = os.path.join(work_dir, "repos", task_row["repo"].replace("/", "__"))
    prompt_text = prompt_template.format(
        repo=task_row["repo"],
        problem_statement=payload["problem_statement"],
    )

    with tempfile.TemporaryDirectory(prefix=f"s06_{iid[:24]}_") as td:
        cfg_root = os.path.join(td, "xdg_cfg")
        cfg_path = build_isolated_config(cfg_root)
        checkout_dir = os.path.join(td, "repo")
        materialize_clean_checkout(repo_dir, task_row["base_commit"], checkout_dir)

        env = {
            "HOME": os.path.expanduser("~"),
            "XDG_CONFIG_HOME": cfg_root,
            "OPENCODE_CONFIG": cfg_path,
            "PATH": clean_bin_dir,
            "TERM": "dumb",
            "FALLOW_TELEMETRY": "off",
            "DO_NOT_TRACK": "1",
        }

        retries = 0
        stdout_text = ""
        stderr_text = ""
        exit_code = -1
        timed_out = 0
        started_utc = ""
        ended_utc = ""
        wall_seconds = 0.0
        trace_info = None

        for attempt in range(MAX_RETRIES + 1):
            started_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            t0 = time.time()
            timed_out = 0
            try:
                proc = subprocess.run(
                    [
                        "opencode",
                        "run",
                        "--standalone",
                        "--auto",
                        "--archived",
                        "-m",
                        MODEL_ID,
                        "--format",
                        "json",
                        prompt_text,
                    ],
                    cwd=checkout_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=TASK_TIMEOUT_SECONDS,
                )
                stdout_text = proc.stdout or ""
                stderr_text = proc.stderr or ""
                exit_code = proc.returncode
            except subprocess.TimeoutExpired as exc:
                stdout_text = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                stderr_text = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
                exit_code = 124
                timed_out = 1
            wall_seconds = round(time.time() - t0, 2)
            ended_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            trace_info = parse_opencode_trace(stdout_text, checkout_dir)

            if trace_info["turns"] >= 1 or attempt == MAX_RETRIES:
                break
            retries += 1
            time.sleep(RETRY_BACKOFFS[min(attempt, len(RETRY_BACKOFFS) - 1)])

        assert trace_info is not None
        # Capture final git diff including newly added untracked files
        subprocess.run(["git", "add", "-N", "."], cwd=checkout_dir, check=False)
        diff_proc = subprocess.run(
            ["git", "diff", "HEAD"],
            cwd=checkout_dir,
            capture_output=True,
            text=True,
            check=False,
        )
        agent_diff = diff_proc.stdout or ""

        # Save raw trace and diff under work/traces/ (untracked) for audit
        with open(os.path.join(traces_dir, f"{iid}.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(stdout_text)
        with open(os.path.join(traces_dir, f"{iid}.diff"), "w", encoding="utf-8") as fh:
            fh.write(agent_diff)

        mech_summary, events = evaluate_mechanisms(
            gold_info=payload["gold_info"],
            gold_patch_text=payload["patch"],
            problem_statement=payload["problem_statement"],
            artifacts=artifacts,
            trace_info=trace_info,
            agent_diff_text=agent_diff,
        )

    completed = int(trace_info["turns"] >= 1)
    run_row = {
        "selection_order": int(task_row["selection_order"]),
        "instance_id": iid,
        "repo": task_row["repo"],
        "language": task_row["language"],
        "base_commit": task_row["base_commit"],
        "enrichment_stratum": task_row["enrichment_stratum"],
        "has_clone_siblings": int(task_row["has_clone_siblings"]),
        "has_gold_coedited_clone": int(task_row["has_gold_coedited_clone"]),
        "has_dead_code_in_gold": int(task_row["has_dead_code_in_gold"]),
        "gold_files_existing": int(task_row["gold_files_existing"]),
        "source_lines_changed": int(task_row["source_lines_changed"]),
        "opencode_version": opencode_version,
        "model_id": MODEL_ID,
        "session_id": trace_info["session_id"],
        "started_at_utc": started_utc,
        "ended_at_utc": ended_utc,
        "wall_seconds": wall_seconds,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "retries": retries,
        "completed": completed,
        "turns": trace_info["turns"],
        "tool_calls_total": trace_info["tool_calls_total"],
        "tool_read": trace_info["tool_counts"].get("read", 0),
        "tool_edit": trace_info["tool_counts"].get("edit", 0) + trace_info["tool_counts"].get("write", 0) + trace_info["tool_counts"].get("patch", 0),
        "tool_grep": trace_info["tool_counts"].get("grep", 0),
        "tool_glob": trace_info["tool_counts"].get("glob", 0),
        "tool_bash": trace_info["tool_counts"].get("bash", 0),
        "files_read_count": len(trace_info["files_read"]),
        "files_edited_trace_count": len(trace_info["files_edited_trace"]),
        "tokens_input": trace_info["tokens_input"],
        "tokens_output": trace_info["tokens_output"],
        "tokens_reasoning": trace_info["tokens_reasoning"],
        "tokens_cache_read": trace_info["tokens_cache_read"],
        "tokens_cache_write": trace_info["tokens_cache_write"],
        "cost_reported": round(trace_info["cost_reported"], 6),
        "error_summary": json.dumps(trace_info["errors"])[:200] if trace_info["errors"] else "",
    }
    run_row.update(mech_summary)

    event_rows = [
        {
            "instance_id": iid,
            "repo": task_row["repo"],
            "enrichment_stratum": task_row["enrichment_stratum"],
            "mechanism": ev["mechanism"],
            "finding_id": ev["finding_id"],
            "detail": ev["detail"],
        }
        for ev in events
    ]

    result = {"run_row": run_row, "event_rows": event_rows}
    with open(cache_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--limit", type=int, default=30)
    args = parser.parse_args()

    work_dir = os.path.join(STUDY_DIR, "work")
    data_dir = os.path.join(STUDY_DIR, "data")
    sel_csv = os.path.join(data_dir, "selected_agent_tasks.csv")
    with open(sel_csv, encoding="utf-8") as fh:
        tasks = list(csv.DictReader(fh))[: args.limit]
    with open(os.path.join(STUDY_DIR, "prompts", "baseline.md"), encoding="utf-8") as fh:
        prompt_template = fh.read()

    opencode_version = detect_opencode_version()
    clean_bin_dir = build_clean_path_dir(os.path.join(work_dir, "clean_bin"))
    print(f"Running {len(tasks)} traces with {opencode_version} / {MODEL_ID} (workers={args.workers})", flush=True)

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {
            pool.submit(run_one_task, t, prompt_template, opencode_version, work_dir, clean_bin_dir): t
            for t in tasks
        }
        for fut in concurrent.futures.as_completed(futs):
            t = futs[fut]
            res = fut.result()
            r = res["run_row"]
            results.append(res)
            print(
                f"[{len(results)}/{len(tasks)}] {r['instance_id']} done={r['completed']} "
                f"t={r['wall_seconds']}s turns={r['turns']} to={r['timed_out']} "
                f"recall={r['gold_file_recall']:.2f} M1={r['m1_missed_gold_clone_sibling']} "
                f"M1w={r['m1_wrong_clone_sibling_edit']} M2={r['m2_dead_code_distraction']}",
                flush=True,
            )

    results.sort(key=lambda x: int(x["run_row"]["selection_order"]))
    run_rows = [x["run_row"] for x in results]
    event_rows = [ev for x in results for ev in x["event_rows"]]

    runs_csv = os.path.join(data_dir, "agent_runs.csv")
    with open(runs_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(run_rows[0].keys()))
        w.writeheader()
        w.writerows(run_rows)
    print(f"Wrote {runs_csv} ({len(run_rows)} rows)", flush=True)

    ev_csv = os.path.join(data_dir, "mechanism_events.csv")
    ev_fields = ["instance_id", "repo", "enrichment_stratum", "mechanism", "finding_id", "detail"]
    with open(ev_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=ev_fields)
        w.writeheader()
        w.writerows(event_rows)
    print(f"Wrote {ev_csv} ({len(event_rows)} rows)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
