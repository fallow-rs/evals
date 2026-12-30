"""Shared parts of the qualification, run, and judge scripts.

Project code runs only in containers. A container gets no host directory and no
credential, and it has no network, except where a script says so.
"""

import base64
import contextlib
import io
import json
import pathlib
import re
import shlex
import subprocess
import tarfile
import time
import uuid

from select_corpus import CODE, NOT_SOURCE, TEST_FILE, TEST_SUPPORT

STUDY = pathlib.Path(__file__).resolve().parent.parent
CONFIG = json.loads((STUDY / "harness.json").read_text())
BASE_IMAGE = "study05:base"
WORK = "/work"
TOOLS = "/tmp/study"  # only in containers that no agent gets
REPEATS = 3
SUITE_SECONDS = 300
SNAPSHOT = re.compile(r"(^|/)__snapshots__/.*\.snap$")
AGENT_FILES = [
    "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", ".claude", ".codex", ".cursor",
    ".cursorrules", ".windsurf", ".windsurfrules", ".agents", ".gemini", ".mcp.json",
    "copilot-instructions.md",
]


class Rejected(Exception):
    """A candidate does not meet a qualification condition."""

    def __init__(self, condition, detail):
        super().__init__(detail)
        self.condition = condition
        self.detail = detail


def docker(*args, data=None, check=True):
    done = subprocess.run(["docker", *args], input=data, capture_output=True)
    if check and done.returncode:
        raise RuntimeError(f"docker {args[0]}: {done.stderr.decode(errors='replace')[-2000:]}")
    return done


def image_id(image):
    return docker("image", "inspect", "--format", "{{.Id}}", image).stdout.decode().strip()


class Container:
    def __init__(self, name):
        self.name = name

    def exec(self, command, *, cwd=WORK, env=None, seconds=600, data=None, user="node"):
        """Run a shell command. Return the exit code, stdout, and stderr.

        The exit code is 124 or 137 when the time limit stops the command.
        """
        args = ["exec", "-i", "-w", cwd]
        for key, value in (env or {}).items():
            args += ["-e", f"{key}={value}"]
        args += ["-u", user]
        done = docker(*args, self.name, "timeout", "-k", "10", str(seconds), "sh", "-c", command,
                      data=data, check=False)
        if done.returncode and not self.is_running():
            raise RuntimeError(f"container stopped during: {command[:200]}")
        return done.returncode, done.stdout.decode(errors="replace"), done.stderr.decode(errors="replace")

    def is_running(self):
        state = docker("inspect", "--format", "{{.State.Running}}", self.name, check=False)
        return state.stdout.strip() == b"true"

    def must(self, command, **options):
        code, out, err = self.exec(command, **options)
        if code:
            raise RuntimeError(f"exit {code}: {command[:200]}\n{(err or out)[-2000:]}")
        return out

    def write(self, files, root=WORK):
        """Write a mapping of path to bytes. A value of None deletes the path."""
        gone = [path for path, content in files.items() if content is None]
        if gone:
            self.must("rm -f -- " + " ".join(map(shlex.quote, gone)), cwd=root)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for path, content in files.items():
                if content is not None:
                    info = tarfile.TarInfo(path)
                    info.size, info.mode, info.mtime = len(content), 0o644, int(time.time())
                    tar.addfile(info, io.BytesIO(content))
        self.must("tar -xf -", cwd=root, data=buffer.getvalue())

    def read(self, paths, root=WORK):
        """Read regular files. The archive comes from untrusted code, so keep only
        the requested names, and refuse a name that leaves the root.
        """
        if not paths:
            return {}
        for path in paths:
            if path.startswith("/") or ".." in path.split("/") or not path.isprintable():
                raise RuntimeError(f"unsafe path: {path!r}")
        done = docker("exec", "-i", "-u", "node", "-w", root, self.name, "tar", "-cf", "-", "--null",
                      "--verbatim-files-from", "--no-recursion", "-T", "-", data="\0".join(paths).encode())
        with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
            return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile() and m.name in paths}

    def stop_processes(self):
        """Stop each process of the agent, also the ones in the background."""
        self.exec("kill -9 -1")

    def add_tool(self, name):
        self.must(f"mkdir -p {TOOLS}")
        self.write({name: (STUDY / "container" / name).read_bytes()}, root=TOOLS)
        return f"{TOOLS}/{name}"

    def commit(self, image):
        self.must(f"rm -rf {TOOLS}")
        docker("commit", self.name, image)
        return image_id(image)


@contextlib.contextmanager
def container(image, *, network="none", cpus=4, memory_gb=8, options=()):
    """Start a container. Its main process belongs to root, because the tests of
    some projects send signals to process 1.
    """
    name = f"box-{uuid.uuid4().hex[:12]}"
    docker("run", "-d", "--init", "--name", name, "--network", network, "--cpus", str(cpus),
           "--memory", f"{memory_gb}g", "--memory-swap", f"{memory_gb}g", "--pids-limit", "4096",
           "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "-u", "root", *options,
           image, "sleep", "infinity")
    try:
        yield Container(name)
    finally:
        docker("rm", "-f", name, check=False)


def reset_git(box):
    """Replace the history with one commit, and give each file the same time.

    No upstream data remains, and a time does not show which files changed.
    The commit starts no background cleanup, because that still writes to .git
    during the next step.
    """
    box.must(
        "rm -rf .git && git init -q -b main && echo node_modules >> .git/info/exclude"
        " && git ls-files -o -z --exclude-standard | xargs -0 touch -h -r .git/HEAD"
        " && git add -A && git -c user.name=dev -c user.email=dev@example.invalid"
        " -c gc.auto=0 -c maintenance.auto=false -c commit.gpgsign=false commit -q --no-verify -m 'Initial commit'"
    )
    return box.must("git rev-parse 'HEAD^{tree}'").strip()


def read_files(submission):
    """The test files of a stored submission."""
    files = json.loads(submission.read_text())["files"]
    return {path: base64.b64decode(content) for path, content in files.items()}


def is_source(path):
    return bool(CODE.search(path)) and not TEST_SUPPORT.search(path) and not NOT_SOURCE.search(path)


def is_test(path):
    return bool(TEST_FILE.search(path))


def test_command(box, package):
    """Return the directory and the command for the Vitest suite of the package.

    The suite starts in the package. When only the repository root has a Vitest
    configuration, it starts there with the package as the filter.
    """
    config = "ls vitest.config.* vitest.workspace.* vite.config.* 2>/dev/null | head -1"
    here = f"{WORK}/{package}".rstrip("/.")
    own = box.exec(config, cwd=here)[1].strip()
    root = box.exec(config)[1].strip()
    if package != "." and not own and root:
        return WORK, "npx --no-install vitest run", f"{package}/"
    return here, "npx --no-install vitest run", ""


def run_vitest(box, where, *, files=None, seconds=SUITE_SECONDS):
    """Run the suite, or only the given files, and return the report.

    The reporter limits the run to exactly these files.
    """
    if files is not None and not files:
        raise ValueError("no test file to run")
    cwd, command, scope = where
    report = f"/tmp/{uuid.uuid4().hex}.json"
    reporter = box.add_tool("vitest-reporter.mjs")
    # The runner imports `vitest`, so it must be below the package that has it.
    home = box.must("d=$PWD; while [ ! -e $d/node_modules/vitest ] && [ $d != / ]; do d=$(dirname $d); done; echo $d",
                    cwd=cwd).strip()
    if home == "/":
        raise Rejected(4, "Vitest is not installed")
    runner = f"{home}/node_modules/.study/vitest-runner.mjs"
    box.must(f"mkdir -p {home}/node_modules/.study")
    box.write({"vitest-runner.mjs": (STUDY / "container" / "vitest-runner.mjs").read_bytes()},
              root=f"{home}/node_modules/.study")
    targets = [f"{WORK}/{path}" for path in files] if files is not None else [scope] if scope else []
    code, out, err = box.exec(
        f"{command} --coverage.enabled=false --reporter={reporter} " + " ".join(map(shlex.quote, targets)),
        cwd=cwd, env={"STUDY_REPORT": report, "STUDY_RUNNER": runner,
                      "STUDY_FILES": json.dumps(targets) if files is not None else ""}, seconds=seconds)
    exists, text, _ = box.exec(f"cat {report}")
    if exists:
        return {"code": code, "reason": "no report", "files": [], "cases": [], "unhandled_errors": [],
                "output": (err or out)[-1500:]}
    data = json.loads(text)
    prefix = cwd[len(WORK):].strip("/")
    for item in data["cases"] + data["files"]:
        item["file"] = f"{prefix}/{item['file']}" if prefix else item["file"]
    if code == 0 and any(item["state"] == "failed" for item in data["cases"]):
        raise RuntimeError("the report has a failure, but Vitest exited with 0")
    if files is not None and not {item["file"] for item in data["files"]} <= set(files):
        raise RuntimeError(f"Vitest ran other files than {files}")
    return {"code": code, **data}


def case_key(item):
    return (item["project"], item["file"], item["title"], item["index"])


def problem(report):
    """The reason why a report is not valid evidence, or None."""
    if report["code"] not in (0, 1) or report["reason"] not in ("passed", "failed"):
        return f"run ended with exit {report['code']} ({report['reason']}): {report.get('output', '')[:300]}"
    for error in report["unhandled_errors"]:
        return f"unhandled error: {error['message'][:300]}"
    for item in report["files"]:
        for error in item["errors"]:
            return f"{item['file']} did not load: {error['message'][:300]}"
    if any(item["reruns"] for item in report["cases"]):
        return "a test case ran more than once"
    return None


def failure(report, files=None):
    """The reason why a report is not a pass, or None.

    With `files`, each of these files must have a case that passes.
    """
    failed = [item["title"] for item in report["cases"] if item["state"] == "failed"]
    if problem(report) or failed:
        return problem(report) or f"failed: {failed[:3]}"
    passed = {item["file"] for item in report["cases"] if is_pass(item)}
    empty = sorted(set(files) - passed) if files is not None else [] if passed else ["the suite"]
    return f"no passing case in {empty}" if empty else None


def stable(reports, accept):
    """The test cases that `accept` accepts in every report."""
    sets = [{case_key(item) for item in report["cases"] if accept(item)} for report in reports]
    return set.intersection(*sets)


def detections(fixed, buggy):
    """The cases that pass on each fixed run and have a valid failure on each buggy run."""
    if any(problem(report) for report in fixed + buggy):
        return set()
    return stable(fixed, is_pass) & stable(buggy, is_valid_failure)


def is_pass(item):
    return item["state"] == "passed"


def is_valid_failure(item):
    return item["state"] == "failed" and item["body"] == "failed"
