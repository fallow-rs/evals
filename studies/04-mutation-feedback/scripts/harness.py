"""Shared parts of the qualification, run, and judge scripts.

Project code runs only in containers. A container gets no host directory and no
credential, and it has no network, except where a script says so.
"""

import contextlib
import io
import json
import pathlib
import re
import shlex
import subprocess
import tarfile
import uuid

from select_corpus import CODE, NOT_SOURCE, TEST_FILE, TEST_SUPPORT

STUDY = pathlib.Path(__file__).resolve().parent.parent
CONFIG = json.loads((STUDY / "harness.json").read_text())
BASE_IMAGE = "study04:base"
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

    def exec(self, command, *, cwd=WORK, env=None, seconds=600, data=None, user="node", secrets=()):
        """Run a shell command. Return the exit code, stdout, and stderr.

        `secrets` names host variables. Docker reads their values itself, so they
        are in no argument list and no image.

        The exit code is 124 or 137 when the time limit stops the command.
        """
        args = ["exec", "-i", "-w", cwd]
        for key, value in (env or {}).items():
            args += ["-e", f"{key}={value}"]
        for name in secrets:
            args += ["-e", name]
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
                    info.size, info.mode = len(content), 0o644
                    tar.addfile(info, io.BytesIO(content))
        self.must("tar -xf -", cwd=root, data=buffer.getvalue())

    def read(self, paths, root=WORK):
        if not paths:
            return {}
        done = docker("exec", "-i", "-u", "node", "-w", root, self.name, "tar", "-cf", "-", "-T", "-",
                      data="\n".join(paths).encode())
        with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
            return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}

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
    name = f"study04-{uuid.uuid4().hex[:12]}"
    docker("run", "-d", "--init", "--name", name, "--network", network, "--cpus", str(cpus),
           "--memory", f"{memory_gb}g", "--memory-swap", f"{memory_gb}g", "--pids-limit", "4096",
           "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "-u", "root", *options,
           image, "sleep", "infinity")
    try:
        yield Container(name)
    finally:
        docker("rm", "-f", name, check=False)


def reset_git(box):
    """Replace the history with one commit, so that no upstream data remains."""
    box.must(
        "rm -rf .git && git init -q -b main && echo node_modules >> .git/info/exclude"
        " && git add -A && git -c user.name=dev -c user.email=dev@example.invalid"
        " -c commit.gpgsign=false commit -q --no-verify -m 'Initial commit'"
    )
    return box.must("git rev-parse 'HEAD^{tree}'").strip()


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
    """Run the suite, or only the given files, and return the report and exit code."""
    cwd, command, scope = where
    report = "/tmp/study-report.json"
    targets = [scope] if scope else []
    if files is not None:
        targets = [f"{WORK}/{path}" for path in files]
    box.exec(f"rm -f {report}")
    reporter = box.add_tool("vitest-reporter.mjs")
    code, out, err = box.exec(
        f"{command} --retry=0 --coverage.enabled=false --reporter={reporter} "
        + " ".join(map(shlex.quote, targets)),
        cwd=cwd, env={"STUDY_REPORT": report}, seconds=seconds)
    exists, text, _ = box.exec(f"cat {report}")
    if exists:
        return {"code": code, "cases": [], "module_errors": [{"message": (err or out)[-1500:]}],
                "unhandled_errors": [], "reason": "no-report"}
    data = json.loads(text)
    prefix = cwd[len(WORK):].strip("/")
    for item in data["cases"]:
        item["file"] = f"{prefix}/{item['file']}" if prefix else item["file"]
    return {"code": code, **data}


def case_key(item):
    return (item["project"], item["file"], item["title"], item["index"])


def all_pass(report):
    return (report["code"] == 0 and bool(report["cases"]) and not report["module_errors"]
            and not report["unhandled_errors"]
            and all(item["state"] != "failed" for item in report["cases"]))


def stable(reports, accept):
    """The test cases that `accept` accepts in every report."""
    sets = [{case_key(item) for item in report["cases"] if accept(item)} for report in reports]
    return set.intersection(*sets)


def is_pass(item):
    return item["state"] == "passed"


def is_valid_failure(item):
    return item["state"] == "failed" and item.get("phase") == "body"
