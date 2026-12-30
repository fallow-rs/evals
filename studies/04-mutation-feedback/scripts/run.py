#!/usr/bin/env python3
"""Run the writer on each task and store the submissions.

Round 1 is shared. Its container becomes an image, which is the snapshot of the
workspace and the session. Each fork of round 2 starts from that image. The
credential comes from CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY of the host. It
exists only in the process of the agent, so no image contains it.

`--stub <script>` runs a shell script in place of the agent, to test the harness.

Usage: run.py --tasks data/tasks --out work/runs [--task <id>] [--replicates 3]
"""

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import pathlib
import re
import shlex
import sys
import threading
import time
import uuid

import harness
from harness import CONFIG, STUDY, WORK

NETWORK, PROXY, FALLOW_VOLUME = "study04-egress", "study04-proxy", "study04-fallow"
CREDENTIALS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
RETRY_WAITS = (60, 600, 3600)  # seconds before each repeat, long enough for a rate limit
FALLOW = "/opt/fallow/node_modules/.bin/fallow"
WRITER, MUTATION, DESIGN = CONFIG["writer"], CONFIG["mutation"], CONFIG["design"]
mutation_slot = threading.Semaphore(CONFIG["resources"]["mutation_container"]["max_parallel"])
key_lock = threading.Lock()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def prompt(name, **values):
    text = (STUDY / "prompts" / f"{name}.md").read_text()
    for key, value in values.items():
        text = text.replace("{{" + key.upper() + "}}", value)
    if "{{" in re.sub(r"(?s)" + "|".join(map(re.escape, values.values())), "", text):
        raise RuntimeError(f"{name}: a placeholder has no value")
    return text


def prepare_infrastructure(stub):
    version = MUTATION["fallow_version"]
    harness.docker("volume", "create", FALLOW_VOLUME)
    harness.docker("run", "--rm", "-u", "root", "-v", f"{FALLOW_VOLUME}:/opt/fallow", harness.BASE_IMAGE, "sh", "-c",
                   f"test -x {FALLOW} || npm install --prefix /opt/fallow --ignore-scripts fallow@{version}")
    if stub:
        return
    if harness.docker("network", "inspect", NETWORK, check=False).returncode:
        harness.docker("network", "create", "--internal", NETWORK)
    harness.docker("rm", "-f", PROXY, check=False)
    harness.docker("run", "-d", "--init", "--name", PROXY, "--cap-drop", "ALL", harness.BASE_IMAGE,
                   "node", "--input-type=module", "-e", (STUDY / "container" / "egress-proxy.mjs").read_text())
    harness.docker("network", "connect", NETWORK, PROXY)


def agent_command(session):
    args = [
        WRITER["cli"], "-p", "--model", WRITER["model"], "--effort", WRITER["effort"],
        "--max-turns", str(WRITER["max_turns_per_round"]), "--permission-mode", "bypassPermissions",
        "--tools", ",".join(WRITER["allowed_tools"]),
        "--disallowedTools", ",".join(WRITER["disallowed_tools"]),
        "--strict-mcp-config", "--disable-slash-commands", "--output-format", "json",
    ]
    if session:
        args += ["--resume", session, "--fork-session"]
    return shlex.join(args)


def read_outcome(code, out, err):
    """Classify a round: `done`, an agent failure, or an infrastructure failure."""
    if code in (124, 137):
        return "time_limit", {}
    try:
        result = json.loads(out)
    except ValueError:
        return "infrastructure", {"error": (err or out)[-800:]}
    if result.get("subtype") == "error_max_turns":
        return "turn_limit", result
    if code or result.get("is_error"):
        return "infrastructure", {"error": str(result.get("result"))[-800:], **result}
    return "done", result


def agent_round(image, text, *, session, stub, finish):
    """Run one round from an image. Call `finish` with the container at the end."""
    resources = CONFIG["resources"]["agent_container"]
    attempts = []
    for wait in (0, *RETRY_WAITS):
        if not stub:
            time.sleep(wait)
        started, clock = now(), time.monotonic()
        with harness.container(image, network="none" if stub else NETWORK, cpus=resources["cpus"],
                               memory_gb=resources["memory_gb"]) as box:
            if stub:
                code, out, err = box.exec(stub, env={"STUB_SESSION": session or ""}, data=text.encode())
            else:
                proxy = f"http://{PROXY}:3128"
                code, out, err = box.exec(
                    agent_command(session), data=text.encode(), seconds=WRITER["timeout_seconds_per_round"],
                    env={"HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "DISABLE_AUTOUPDATER": "1",
                         "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"},
                    secrets=[name for name in CREDENTIALS if os.environ.get(name)])
            outcome, result = read_outcome(code, out, err)
            attempts.append({
                "outcome": outcome, "started": started, "ended": now(),
                "seconds": round(time.monotonic() - clock, 1), "session": result.get("session_id"),
                "turns": result.get("num_turns"), "usage": result.get("usage"),
                "models": sorted(result.get("modelUsage") or {}), "error": result.get("error"),
            })
            if outcome != "infrastructure":
                box.exec("pkill -u node -x claude; true")
                return attempts, finish(box)
    return attempts, None


def collect(box, base_tree):
    """The files that the agent added or changed, compared with the task tree."""
    box.must("git add -A")
    names = box.must(f"git diff --cached --no-renames --name-only --diff-filter=d -z {base_tree}").split("\0")
    kept = [n for n in names if n and (harness.TEST_SUPPORT.search(n) or harness.SNAPSHOT.search(n))]
    return {
        "files": box.read(kept),
        "dropped": [n for n in names if n and n not in kept],
        "patch": box.must(f"git diff --cached --no-renames {base_tree}"),
    }


def store(args, collected, task, replicate, stage):
    """Write a submission under a random ID. Only key.jsonl holds its arm."""
    run_id = uuid.uuid4().hex
    folder = args.out / "submissions" / run_id
    for path, content in collected["files"].items():
        target = folder / "files" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "submission.json").write_text(json.dumps({"task": task["task"]}))
    (args.out / "patches").mkdir(exist_ok=True)
    (args.out / "patches" / f"{run_id}.patch").write_text(collected["patch"])
    with key_lock, (args.out / "key.jsonl").open("a") as stream:
        stream.write(json.dumps({"run_id": run_id, "task": task["task"], "repository": task["repository"],
                                 "replicate": replicate, "stage": stage}) + "\n")
    return run_id


def mutate(image, task):
    """Run fallow mutation in a container that is then deleted."""
    resources = CONFIG["resources"]["mutation_container"]
    report = "/tmp/report.json"
    files = " ".join(map(shlex.quote, task["sources"]))
    with mutation_slot, harness.container(image, cpus=resources["cpus"], memory_gb=resources["memory_gb"],
                                          options=("-v", f"{FALLOW_VOLUME}:/opt/fallow:ro")) as box:
        started = time.monotonic()
        code, out, err = box.exec(
            f"{FALLOW} mutation {files} --allow-dirty --format json --quiet --no-cache"
            f" --max-mutants {MUTATION['max_mutants']} --time-budget {MUTATION['time_budget']}"
            f" --concurrency {MUTATION['concurrency']} -o {report}", seconds=1800)
        seconds = round(time.monotonic() - started, 1)
        stat = box.exec("cat /sys/fs/cgroup/cpu.stat")[1]
        cpu = re.search(r"usage_usec (\d+)", stat)
        record = {"exit_code": code, "seconds": seconds, "cpu_seconds": round(int(cpu[1]) / 1e6, 1) if cpu else None}
        missing, text, _ = box.exec(f"cat {report}")
        if missing:
            return {**record, "error": (err or out)[-800:], "tasks": [], "report": None}
        listing = box.exec(f"{FALLOW} mutation tasks --report {report} --format json --quiet")
        data = json.loads(text)
        tasks = json.loads(listing[1]).get("tasks", []) if listing[0] == 0 else []
        return {**record, "completion": data["completion"]["status"], "tasks": tasks, "report": data}


def format_mutants(tasks):
    entries = []
    for item in tasks[: MUTATION["max_listed_mutants"]]:
        before = "\n".join(f"- {line}" for line in item["original_lines"].splitlines())
        after = "\n".join(f"+ {line}" for line in item["mutated_lines"].splitlines())
        entries.append(f"{item['file']}:{item['line']} ({item['status']})\n```diff\n{before}\n{after}\n```")
    return "\n\n".join(entries)


def fork_order(task, replicate):
    digest = hashlib.sha256(f"{DESIGN['seed']}:{task}:{replicate}".encode()).digest()
    return ("treatment", "control") if digest[0] % 2 == 0 else ("control", "treatment")


def run_pair(args, task, replicate):
    folder = args.out / "pairs" / f"{task['task']}__{replicate}"
    if (folder / "pair.json").exists():
        return "skipped"
    folder.mkdir(parents=True, exist_ok=True)
    image = f"study04/{task['task']}:fixed"
    if harness.image_id(image) != task["fixed_image"]:
        raise RuntimeError(f"{image} is not the qualified image")
    package = task["test_directory"][len(WORK):].strip("/")
    command = " ".join(filter(None, [f"cd {package} &&" if package else "", "npx vitest run", task["test_scope"]]))
    values = {"test_command": command}
    pair = {"task": task["task"], "repository": task["repository"], "replicate": replicate,
            "order": fork_order(task["task"], replicate)}
    snapshot = f"study04/{task['task']}:round1-{replicate}"
    images = []

    def finish_round_1(box):
        images.append(box.commit(snapshot))
        return collect(box, task["fixed_tree"])

    try:
        targets = "\n".join(f"- {path}" for path in task["sources"])
        attempts, collected = agent_round(image, prompt("round-1", target_files=targets, **values),
                                          session=None, stub=args.stub, finish=finish_round_1)
        pair["round_1"] = {"attempts": attempts}
        if collected is None:
            return finish_pair(folder, {**pair, "status": "missing"})
        pair["round_1"].update(run_id=store(args, collected, task, replicate, "round-1"),
                               dropped=collected["dropped"], snapshot=images[0])
        session = attempts[-1]["session"]

        mutation = mutate(snapshot, task)
        (folder / "mutation.json").write_text(json.dumps(mutation))
        pair["mutation"] = {k: mutation.get(k) for k in ("exit_code", "seconds", "cpu_seconds", "completion", "error")}
        pair["mutation"]["listed"] = min(len(mutation["tasks"]), MUTATION["max_listed_mutants"])
        pair["fallback"] = not mutation["tasks"]

        for arm in pair["order"]:
            if arm == "treatment" and mutation["tasks"]:
                text = prompt("round-2-treatment", surviving_mutants=format_mutants(mutation["tasks"]), **values)
            else:
                text = prompt("round-2-control", **values)
            if harness.image_id(snapshot) != images[0]:
                raise RuntimeError(f"{snapshot} changed between the forks")
            final = f"study04/{task['task']}:final-{replicate}-{arm}"

            def finish_round_2(box):
                if replicate == 1:
                    box.commit(final)
                return collect(box, task["fixed_tree"])

            attempts, collected = agent_round(snapshot, text, session=session, stub=args.stub, finish=finish_round_2)
            pair[arm] = {"attempts": attempts, "prompt_sha256": hashlib.sha256(text.encode()).hexdigest()}
            if collected:
                pair[arm].update(run_id=store(args, collected, task, replicate, arm), dropped=collected["dropped"])
                if replicate == 1:
                    (folder / f"mutation-{arm}.json").write_text(json.dumps(mutate(final, task)))
                    harness.docker("rmi", "-f", final, check=False)
        starts = [datetime.datetime.fromisoformat(pair[arm]["attempts"][-1]["started"]) for arm in pair["order"]]
        pair["fork_minutes_apart"] = round((starts[1] - starts[0]).total_seconds() / 60, 1)
        complete = all("run_id" in pair[arm] for arm in pair["order"])
        return finish_pair(folder, {**pair, "status": "complete" if complete else "missing"})
    finally:
        harness.docker("rmi", "-f", snapshot, check=False)


def finish_pair(folder, pair):
    (folder / "pair.json").write_text(json.dumps(pair, indent=2) + "\n")
    return pair["status"]


def load_tasks(folder):
    rows = [json.loads(line) for path in sorted(folder.glob("*.jsonl")) for line in path.read_text().splitlines()]
    return [row for row in rows if row["qualified"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--task", action="append")
    parser.add_argument("--replicates", type=int, default=DESIGN["replicates"])
    parser.add_argument("--stub", type=pathlib.Path)
    args = parser.parse_args()
    args.stub = args.stub.read_text() if args.stub else None
    if not args.stub and not any(os.environ.get(name) for name in CREDENTIALS):
        parser.error(f"set {' or '.join(CREDENTIALS)}")
    args.out.mkdir(parents=True, exist_ok=True)
    prepare_infrastructure(args.stub)
    tasks = [t for t in load_tasks(args.tasks) if not args.task or t["task"] in args.task]
    pairs = [(task, replicate) for replicate in range(1, args.replicates + 1) for task in tasks]
    failures = 0
    with concurrent.futures.ThreadPoolExecutor(CONFIG["resources"]["agent_container"]["max_parallel"]) as pool:
        jobs = {pool.submit(run_pair, args, task, replicate): (task["task"], replicate) for task, replicate in pairs}
        for job in concurrent.futures.as_completed(jobs):
            try:
                print(*jobs[job], job.result(), flush=True)
            except Exception as error:  # report each broken pair, then continue
                failures += 1
                print(*jobs[job], f"ERROR {error}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
