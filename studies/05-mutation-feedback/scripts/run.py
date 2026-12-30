#!/usr/bin/env python3
"""Run the writer on each task and store the submissions.

Round 1 is shared. Its container becomes an image, which is the snapshot of the
workspace and the session. Each fork of round 2 starts from that image. The
credential comes from CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY of the host. Only
the gateway container gets it. An agent container gets a placeholder and a network
of its own, on which it can reach only the gateway.

Each finished round is stored at once. A second start of the script continues after
the last stored round, and it never repeats a stored one. Only one start can use an
output folder at a time.
`--stub <script>` runs a shell script in place of the agent, to test the harness.

Usage: run.py --tasks data/tasks.json --out work/runs [--task <id>] [--replicates 3]
"""

import argparse
import base64
import concurrent.futures
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import pathlib
import posixpath
import re
import shlex
import sys
import threading
import time
import uuid

import harness
from harness import CONFIG, STUDY, WORK
from manifest import read_tasks

GATEWAY, FALLOW_VOLUME = "model-gateway", "study05-fallow"
CREDENTIALS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")
RETRY_WAITS = (60, 600, 3600)  # seconds before each repeat, long enough for a rate limit
FORK_ATTEMPTS = 3
FALLOW = "/opt/fallow/node_modules/.bin/fallow"
SESSIONS = "~/.claude/projects"
WRITER, MUTATION, DESIGN = CONFIG["writer"], CONFIG["mutation"], CONFIG["design"]
mutation_slot = threading.Semaphore(CONFIG["resources"]["mutation_container"]["max_parallel"])


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def prompt(name, **values):
    template = (STUDY / "prompts" / f"{name}.md").read_text()
    return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match[1].lower()], template)


def credential():
    return next(name for name in CREDENTIALS if os.environ.get(name))


def prepare_infrastructure(stub):
    """Install Fallow in a volume and start the gateway. Return the versions."""
    version = MUTATION["fallow_version"]
    harness.docker("volume", "create", FALLOW_VOLUME)
    harness.docker("run", "--rm", "-u", "root", "-v", f"{FALLOW_VOLUME}:/opt/fallow", harness.BASE_IMAGE, "sh", "-c",
                   f"{FALLOW} --version | grep -qw {version} || npm install --prefix /opt/fallow --ignore-scripts fallow@{version}")
    with harness.container(harness.BASE_IMAGE, options=("-v", f"{FALLOW_VOLUME}:/opt/fallow:ro")) as box:
        installed = box.must(f"{FALLOW} --version").split()
        if version not in installed:
            raise RuntimeError(f"the volume has {installed}, not Fallow {version}")
        binary = "find /opt/fallow/node_modules/@fallow-cli -type f -name 'fallow*' | sort | xargs sha256sum"
        versions = {"fallow": version, "fallow_binaries": box.must(binary).splitlines(),
                    "cli": box.must(f"{WRITER['cli']} --version").strip(), "provider": "Anthropic API",
                    "base_image": harness.image_id(harness.BASE_IMAGE)}
    if not stub:
        harness.docker("rm", "-f", GATEWAY, check=False)
        # Docker reads the value of the variable itself, so it is in no argument list.
        harness.docker("run", "-d", "--init", "--name", GATEWAY, "--cap-drop", "ALL", "-e", credential(),
                       "-e", f"STUDY_MODEL={WRITER['model']}", "--restart", "on-failure",
                       # This keeps the volume in use, so that a cleanup of Docker does not remove it.
                       "-v", f"{FALLOW_VOLUME}:/opt/fallow:ro",
                       harness.BASE_IMAGE, "node", "--input-type=module", "-e",
                       (STUDY / "container" / "gateway.mjs").read_text())
        check_isolation()
    return versions


@contextlib.contextmanager
def agent_network():
    """A network with one agent and the gateway, without an address of the host."""
    name = f"net-{uuid.uuid4().hex[:12]}"
    harness.docker("network", "create", "--internal", "-o", "com.docker.network.bridge.gateway_mode_ipv4=isolated", name)
    try:
        harness.docker("network", "connect", name, GATEWAY)
        yield name
    finally:
        harness.docker("network", "disconnect", "-f", name, GATEWAY, check=False)
        harness.docker("network", "rm", name, check=False)


def check_isolation():
    """Stop when an agent container can reach more than the model API."""
    gateway = f"http://{GATEWAY}:3128"
    with agent_network() as network, harness.container(harness.BASE_IMAGE, network=network) as box:
        for address in ("https://example.com", "https://1.1.1.1", "http://host.docker.internal"):
            if box.exec(f"curl -s -m 5 -o /dev/null {address}")[0] == 0:
                raise RuntimeError(f"an agent container can reach {address}")
        message = {"model": WRITER["model"], "max_tokens": 1, "messages": [{"role": "user", "content": "hi"}]}
        page = {"type": "document", "source": {"type": "url", "url": "https://example.com/a.pdf"}}
        probes = {
            "a message": ("/v1/messages", message, True),
            "another path": ("/v1/files", message, False),
            "another model": ("/v1/messages", {**message, "model": "other"}, False),
            "web search": ("/v1/messages", {**message, "tools": [{"type": "web_search_20250305", "name": "web_search"}]}, False),
            "a remote page": ("/v1/messages", {**message, "messages": [{"role": "user", "content": [page]}]}, False),
            "an MCP server": ("/v1/messages", {**message, "mcp_servers": []}, False),
        }
        for name, (path, body, allowed) in probes.items():
            answer = box.exec(f"curl -s -m 30 {gateway}{path} -d @-", data=json.dumps(body).encode())[1]
            if not answer or ("gateway: " in answer) == allowed:
                raise RuntimeError(f"the gateway answers {name} with {answer[:200]!r}")
        secret = os.environ[credential()]
        if secret in box.must("env; cat /proc/*/environ 2>/dev/null | tr '\\0' '\\n'; true"):
            raise RuntimeError("an agent container holds the credential")


def agent_command(session, resume):
    args = [
        WRITER["cli"], "-p", "--model", WRITER["model"], "--effort", WRITER["effort"],
        "--max-turns", str(WRITER["max_turns_per_round"]), "--permission-mode", "bypassPermissions",
        "--tools", ",".join(WRITER["allowed_tools"]),
        "--disallowedTools", ",".join(WRITER["disallowed_tools"]),
        "--strict-mcp-config", "--disable-slash-commands", "--output-format", "stream-json", "--verbose",
        "--session-id", session,
    ]
    if resume:
        args += ["--resume", resume, "--fork-session"]
    return shlex.join(args)


def read_outcome(code, out, err):
    """Classify a round: `done`, an agent failure, or an infrastructure failure."""
    events = []
    for line in out.splitlines():
        with contextlib.suppress(ValueError):
            events.append(json.loads(line))
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    if not result:
        # Without a result, add up the messages. A message can have several events.
        usage = {e["message"]["id"]: e["message"].get("usage") or {} for e in events if e.get("type") == "assistant"}
        fields = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        result = {"num_turns": len(usage), "usage": {f: sum(u.get(f) or 0 for u in usage.values()) for f in fields}}
    if code in (124, 137):
        return "time_limit", result
    if result.get("subtype") == "error_max_turns":
        return "turn_limit", result
    if code or result.get("is_error") or "subtype" not in result:
        return "infrastructure", {**result, "error": str(result.get("result") or err or out)[-800:]}
    return "done", result


def agent_round(image, text, *, resume, stub, finish, out, keep_session=False):
    """Run one round from an image. Call `finish` with the container at the end.

    With `keep_session`, a round whose session is not saved is an infrastructure
    failure, because another round must resume it.
    """
    resources = CONFIG["resources"]["agent_container"]
    attempts = []
    for wait in (0, *RETRY_WAITS):
        time.sleep(0 if stub else wait)
        session = str(uuid.uuid4())
        attempt = {"session": session, "started": now().isoformat(timespec="seconds")}
        attempts.append(attempt)
        # An interruption leaves a session here that no pair record has.
        with (out / "sessions.jsonl").open("a") as stream:
            stream.write(json.dumps(attempt) + "\n")
        finished = None
        try:
            with (contextlib.nullcontext("none") if stub else agent_network()) as network, harness.container(
                    image, network=network, cpus=resources["cpus"], memory_gb=resources["memory_gb"]) as box:
                clock = time.monotonic()
                attempt["started"] = now().isoformat(timespec="seconds")
                if stub:
                    code, text_out, err = box.exec(stub, env={"SESSION": session}, data=text.encode())
                else:
                    code, text_out, err = box.exec(
                        agent_command(session, resume), data=text.encode(), seconds=WRITER["timeout_seconds_per_round"],
                        env={"ANTHROPIC_BASE_URL": f"http://{GATEWAY}:3128", credential(): "placeholder",
                             "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
                (out / "transcripts" / f"{session}.jsonl").write_text(text_out)
                outcome, result = read_outcome(code, text_out, err)
                attempt.update(
                    seconds=round(time.monotonic() - clock, 1), turns=result.get("num_turns"),
                    usage=result.get("usage"), models=sorted(result.get("modelUsage") or {}), error=result.get("error"))
                if outcome != "infrastructure":
                    box.stop_processes()
                    if keep_session and box.exec(f"ls {SESSIONS}/*/{session}.jsonl")[0]:
                        outcome, attempt["error"] = "infrastructure", "the session was not saved"
                    else:
                        finished = finish(box)
        except RuntimeError as error:
            outcome, attempt["error"], finished = "infrastructure", str(error)[-800:], None
        attempt.update(outcome=outcome, ended=now().isoformat(timespec="seconds"))
        if finished is not None:
            return attempts, finished
    return attempts, None


def collect(box, base_tree):
    """The test files that the agent added or changed, compared with the task tree.

    Other changes, and removals of files, are dropped.
    """
    box.must("git add -A")
    changed = {}
    for kind in ("d", "D"):
        names = box.must(f"git diff --cached --no-renames --name-only --diff-filter={kind} -z {base_tree}")
        changed[kind] = [name for name in names.split("\0") if name]
    kept = [n for n in changed["d"] if harness.TEST_SUPPORT.search(n) or harness.SNAPSHOT.search(n)]
    files = box.read(kept)
    paths = " ".join(shlex.quote(f":(literal){path}") for path in files)
    return {
        "files": files,
        "dropped": sorted(set(changed["d"]) - set(files)) + [f"removed: {path}" for path in changed["D"]],
        "patch": box.must(f"git diff --cached --no-renames {base_tree} -- {paths}") if files else "",
    }


def store(args, collected, task):
    """Write a submission under a random ID. Only the pair folder holds its arm.

    One JSON file holds all paths, because the file system of the host can treat
    two names of the container as one.
    """
    run_id = uuid.uuid4().hex
    files = {path: base64.b64encode(content).decode() for path, content in collected["files"].items()}
    write_json(args.out / "stored" / f"{run_id}.json", {"task": task["task"], "files": files, "patch": collected["patch"]})
    return run_id


def publish(args, run_id):
    """Give a submission of a complete pair to the judge."""
    source, target = (args.out / name / f"{run_id}.json" for name in ("stored", "submissions"))
    if not target.exists():
        write_json(target, json.loads(source.read_text()))


def mutate(task, files, *, stub=None):
    """Run fallow mutation on the task tree with the test files of a submission.

    A fault of Fallow gives a `failed` record. A fault of the host, such as a lost
    image, is no result of the study: after the last repeat, it gives a `missing`
    record. `faults` lists each repeat with its reason.
    """
    faults = []
    for wait in (0, *RETRY_WAITS):
        time.sleep(0 if stub else wait)
        record = {"exit_code": None, "seconds": None, "cpu_seconds": None}
        try:
            with mutation_slot:
                result = run_mutation(task, files, record)
            return {**record, **result, "faults": faults}
        except (RuntimeError, OSError) as error:
            faults.append({"time": now().isoformat(timespec="seconds"), "error": repr(error)[-800:]})
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            return {**record, "completion": "failed", "error": repr(error)[-800:], "tasks": [], "report": None, "faults": faults}
    return {**record, "completion": "missing", "error": faults[-1]["error"], "tasks": [], "report": None, "faults": faults}


def run_mutation(task, files, record):
    """Fallow starts in the directory of the test command, as the agent does."""
    resources = CONFIG["resources"]["mutation_container"]
    report, cwd = "/tmp/report.json", task["test_directory"]
    prefix = cwd[len(WORK):].strip("/")
    targets = " ".join(shlex.quote(posixpath.relpath(path, prefix or ".")) for path in task["sources"])
    with harness.container(task["fixed_image"], cpus=resources["cpus"], memory_gb=resources["memory_gb"],
                           options=("-v", f"{FALLOW_VOLUME}:/opt/fallow:ro")) as box:
        box.must(f"{FALLOW} --version | grep -qw {MUTATION['fallow_version']}")
        box.write(files)
        started = time.monotonic()
        record["exit_code"], out, err = box.exec(
            f"{FALLOW} mutation {targets} --root . --allow-dirty --format json --quiet --no-cache"
            f" --max-mutants {MUTATION['max_mutants']} --time-budget {MUTATION['time_budget']}"
            f" --concurrency {MUTATION['concurrency']} -o {report}", cwd=cwd, seconds=1800)
        record["seconds"] = round(time.monotonic() - started, 1)
        cpu = re.search(r"usage_usec (\d+)", box.exec("cat /sys/fs/cgroup/cpu.stat")[1])
        record["cpu_seconds"] = round(int(cpu[1]) / 1e6, 1) if cpu else None
        missing, text, _ = box.exec(f"cat {report}")
        if missing:
            raise ValueError((err or out)[-700:])
        data = json.loads(text)
        code, listing, err = box.exec(f"{FALLOW} mutation tasks --root . --report {report} --format json --quiet", cwd=cwd)
        if code:
            raise ValueError((err or listing)[-700:])
        # A stale entry has no source lines.
        tasks = [{**t, "file": posixpath.join(prefix, t["file"])} for t in json.loads(listing)["tasks"]
                 if t.get("original_lines") is not None and t.get("mutated_lines") is not None]
        format_mutants(tasks)  # an entry without a field is a fault of Fallow
        return {"completion": data["completion"]["status"], "error": None, "tasks": tasks, "report": data}


def write_json(path, data):
    """Write a record in one step, so that a stop cannot leave a part of it."""
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(data, indent=2) + "\n")
    partial.replace(path)


def read_json(path):
    return json.loads(path.read_text()) if path.exists() else None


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


def in_window(starts):
    """True when both forks started within the window and on the same UTC day."""
    apart = abs((starts[1] - starts[0]).total_seconds()) / 60
    return apart <= DESIGN["fork_window_minutes"] and starts[0].date() == starts[1].date()


def run_fork(path, snapshot, snapshot_id, text, session, task, args):
    """Run one fork, or read its stored record."""
    fork = read_json(path)
    if fork is None:
        if harness.image_id(snapshot) != snapshot_id:
            raise RuntimeError(f"{snapshot} is not the snapshot of round 1")
        attempts, collected = agent_round(snapshot, text, resume=session, stub=args.stub, out=args.out,
                                          finish=lambda box: collect(box, task["fixed_tree"]))
        fork = {"attempts": attempts}
        if collected is not None:
            fork.update(dropped=collected["dropped"], run_id=store(args, collected, task))
        write_json(path, fork)
    return fork


def run_forks(folder, snapshot, snapshot_id, texts, order, session, task, args):
    """Run both forks. Repeat both when they do not start in one window."""
    history = []
    for number in range(1, FORK_ATTEMPTS + 1):
        forks = {}
        history.append(forks)
        for arm in order:
            path = folder / f"fork-{number}-{arm}.json"
            if forks and not path.exists() and not in_window([started(*forks.values()), now()]):
                break  # an interruption was too long
            forks[arm] = run_fork(path, snapshot, snapshot_id, texts[arm], session, task, args)
            if "run_id" not in forks[arm]:
                return None, history
        if len(forks) == 2 and in_window([started(fork) for fork in forks.values()]):
            return forks, history
    return None, history


def started(fork):
    return datetime.datetime.fromisoformat(fork["attempts"][-1]["started"])


def after_record(args, task, folder, pair):
    """Publish a complete pair, and run fallow mutation on the final submissions of
    replicate 1. Each step continues after an interruption. A fault here does not
    change the primary outcome.
    """
    if pair["status"] != "complete":
        return
    for part in ("round_1", *pair["order"]):
        publish(args, pair[part]["run_id"])
    for arm in pair["order"] if pair["replicate"] == 1 else ():
        target = folder / f"mutation-{arm}.json"
        if not target.exists():
            write_json(target, mutate(task, harness.read_files(args.out / "stored" / f"{pair[arm]['run_id']}.json"), stub=args.stub))


def run_round_1(path, image, snapshot, text, task, args):
    """Run round 1, or read its stored record."""
    first = read_json(path)
    if first is None:
        attempts, collected = agent_round(
            image, text, resume=None, stub=args.stub, out=args.out, keep_session=True,
            finish=lambda box: {"image": box.commit(snapshot), **collect(box, task["fixed_tree"])})
        first = {"attempts": attempts}
        if collected is not None:
            first.update(dropped=collected["dropped"], snapshot=collected["image"], run_id=store(args, collected, task))
        write_json(path, first)
    return first


def run_pair(args, task, replicate):
    folder = args.out / "pairs" / f"{task['task']}__{replicate}"
    pair = read_json(folder / "pair.json")
    if pair is not None:
        after_record(args, task, folder, pair)
        return "skipped"
    folder.mkdir(parents=True, exist_ok=True)
    package = task["test_directory"][len(WORK):].strip("/")
    command = " ".join(filter(None, [f"cd {package} &&" if package else "", "npx vitest run", task["test_scope"]]))
    order = fork_order(task["task"], replicate)
    pair = {"task": task["task"], "repository": task["repository"], "replicate": replicate, "order": order}
    snapshot = f"study05/{task['task']}:round1-{replicate}"

    def finish(status, **values):
        pair.update(values, status=status)
        write_json(folder / "pair.json", pair)
        harness.docker("rmi", "-f", snapshot, check=False)
        after_record(args, task, folder, pair)
        return status

    image = f"study05/{task['task']}:fixed"
    if harness.image_id(image) != task["fixed_image"]:
        raise RuntimeError(f"{image} is not the qualified image")
    targets = "\n".join(f"- {path}" for path in task["sources"])
    first = run_round_1(folder / "round-1.json", image, snapshot,
                        prompt("round-1", target_files=targets, test_command=command), task, args)
    pair["round_1"] = first
    if "run_id" not in first:
        return finish("missing", reason="round 1 has no result")

    mutation = read_json(folder / "mutation.json")
    if mutation is None:
        mutation = mutate(task, harness.read_files(args.out / "stored" / f"{first['run_id']}.json"), stub=args.stub)
        write_json(folder / "mutation.json", mutation)
    pair["mutation"] = {k: mutation[k] for k in ("exit_code", "seconds", "cpu_seconds", "completion", "error", "faults")}
    if mutation["completion"] == "missing":
        # The control prompt in both arms would hide the fault as a zero effect.
        return finish("missing", reason="the mutation run of round 1 has no result")
    pair["mutation"]["listed"] = min(len(mutation["tasks"]), MUTATION["max_listed_mutants"])
    pair["fallback"] = not mutation["tasks"]

    control = prompt("round-2-control", test_command=command)
    texts = {"control": control, "treatment": control if pair["fallback"] else prompt(
        "round-2-treatment", surviving_mutants=format_mutants(mutation["tasks"]), test_command=command)}
    pair["prompt_sha256"] = {arm: hashlib.sha256(text.encode()).hexdigest() for arm, text in texts.items()}
    session = first["attempts"][-1]["session"]
    forks, history = run_forks(folder, snapshot, first["snapshot"], texts, order, session, task, args)
    pair["fork_history"] = [{arm: fork["attempts"] for arm, fork in entry.items()} for entry in history]
    if forks is None:
        return finish("missing", reason="a fork has no result, or no two forks started in one window")
    return finish("complete", **forks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=pathlib.Path, required=True)
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--task", action="append")
    parser.add_argument("--replicates", type=int, default=DESIGN["replicates"])
    parser.add_argument("--pilot", action="store_true", help="accept a pilot task list")
    parser.add_argument("--stub", type=pathlib.Path)
    args = parser.parse_args()
    args.stub = args.stub.read_text() if args.stub else None
    if not args.stub and not any(os.environ.get(name) for name in CREDENTIALS):
        parser.error(f"set {' or '.join(CREDENTIALS)}")
    tasks = [t for t in read_tasks(args.tasks, pilot=args.pilot) if not args.task or t["task"] in args.task]
    for name in ("pairs", "stored", "submissions", "transcripts"):
        (args.out / name).mkdir(parents=True, exist_ok=True)
    lock = (args.out / "lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error(f"another start uses {args.out}")
    versions = prepare_infrastructure(args.stub)
    with (args.out / "versions.jsonl").open("a") as stream:
        stream.write(json.dumps({"started": now().isoformat(timespec="seconds"), **versions}) + "\n")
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
