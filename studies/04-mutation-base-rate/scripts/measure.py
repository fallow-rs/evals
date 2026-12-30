#!/usr/bin/env python3
"""Measure fallow mutation survivor base rate on fixed vs same-file random lines at fix^.

See studies/04-mutation-base-rate/PREREGISTRATION.md for the frozen protocol.

Usage:
  python3 studies/04-mutation-base-rate/scripts/measure.py
  python3 studies/04-mutation-base-rate/scripts/measure.py --projects await-for-it,filesize
  python3 studies/04-mutation-base-rate/scripts/measure.py --synthetic-test
"""

import argparse
import concurrent.futures
import csv
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

STUDY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(STUDY_DIR, "data")

PINNED_FALLOW_VERSION = "4.1.0"
ORACLES_REPO = "https://github.com/TanStack/oracles.git"
ORACLES_COMMIT = "b4f7db038f0fd2d20aefe817ed3318c6184d74ec"
ORACLES_MANIFESTS_REL = "packages/bug-search/bench"

SELECTION_UNTIL = "2026-12-09T00:00:00Z"
SELECTION_UNTIL_EPOCH = int(
    datetime.fromisoformat(SELECTION_UNTIL.replace("Z", "+00:00")).timestamp()
)
SELECTION_SUBJECT_RE = re.compile(r"^fix(?:e[ds]|ing)?\b", re.IGNORECASE)
MAX_PER_PROJECT = 5
CTRL_MIN_LINES = 20
TIME_BUDGET = "10m"
INSTALL_TIMEOUT = 900
TEST_TIMEOUT = 300
MUTATION_TIMEOUT = 900
PLAN_TIMEOUT = 180

SOURCE_EXT_RE = re.compile(r"\.(?:[cm]?[jt]sx?)$")
TEST_DIR_RE = re.compile(r"(?:^|/)(?:__tests__|tests?|specs?)/")
TEST_NAME_RE = re.compile(r"\.(?:test|spec)\.[cm]?[jt]sx?$")
NOT_SOURCE_RES = (
    re.compile(r"\.d\.[cm]?ts$"),
    re.compile(r"(?:^|/)[^/]*\.config\.[cm]?[jt]s$"),
    re.compile(
        r"(?:^|/)(?:docs?|examples?|benchmarks?|bench|scripts|fixtures?|__fixtures__|playground|website)/"
    ),
)
HIDDEN_OR_VENDOR_RE = re.compile(r"(?:^|/)(?:\.[^/]+|node_modules)/")
TEST_MODULE_PATTERN = r"(from|import|require)[ (]*[\"'](vitest|vite-plus/test|bun:test|node:test)[\"']"
TEST_MODULE_LINE_RE = re.compile(
    r"""^[^:]+:(.+?):.*?["'](vitest|vite-plus/test|bun:test|node:test)["']"""
)
MANIFEST_FILES = {
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
    "yarn.lock",
    "package-lock.json",
    "bun.lock",
    "bun.lockb",
    ".yarnrc.yml",
    ".npmrc",
}
SETUP_FAILURE_RES = (
    re.compile(r"No test files found|Could not find test files", re.IGNORECASE),
    re.compile(
        r"(?:Cannot find module|ERR_MODULE_NOT_FOUND|Failed to load url|Failed to resolve import)[^\n]*(?:/dist/|node_modules|/build/|/lib/)"
    ),
    re.compile(r"Failed to resolve entry for package|failed to load config|Startup Error"),
)
ERROR_CLASS_RES = (
    ("runner-version", re.compile(r"is not supported; the supported range")),
    ("config-load", re.compile(r"config-load-failed")),
    ("runner-not-found", re.compile(r"runner-not-found")),
    ("baseline-failure", re.compile(r"test suite fails with no active mutant")),
    ("diff-not-applied", re.compile(r"FALLOW_MUTATION_DIFF_NOT_APPLIED|cannot be placed")),
)

FLAGGED_STATUSES = {"survived", "no_coverage"}
KILLED_STATUSES = {"killed", "timeout"}
ELIGIBLE_PLAN_DISPOSITIONS = {"planned", "no_coverage"}
ALLOWED_PARTIAL_REASONS = {"runtime-error"}


def is_test_file(path):
    return bool(SOURCE_EXT_RE.search(path) and (TEST_NAME_RE.search(path) or TEST_DIR_RE.search(path)))


def is_source_file(path):
    return bool(
        SOURCE_EXT_RE.search(path)
        and not is_test_file(path)
        and not any(rx.search(path) for rx in NOT_SOURCE_RES)
    )


def classify_commit(subject, files):
    if not SELECTION_SUBJECT_RE.search(subject):
        return "other"
    if not any(is_source_file(f) for f in files):
        return "other"
    return "fix-with-test" if any(is_test_file(f) for f in files) else "fix-without-test"


def parse_git_log(text):
    commits = []
    for record in text.split("\0")[1:]:
        lines = record.split("\n")
        header = lines[0].split("\t")
        if len(header) < 4:
            continue
        sha, parents_str, date_str = header[0], header[1], header[2]
        subject = "\t".join(header[3:])
        files = [ln.strip() for ln in lines[1:] if ln.strip()]
        commits.append(
            {
                "sha": sha,
                "parents": [p for p in parents_str.split(" ") if p],
                "date": date_str,
                "subject": subject,
                "files": files,
            }
        )
    return commits


def parse_iso_epoch(date_str):
    ds = date_str.strip()
    if ds.endswith("Z"):
        ds = ds[:-1] + "+00:00"
    return int(datetime.fromisoformat(ds).timestamp())


def select_commits(commits):
    eligible = [
        c
        for c in commits
        if len(c["parents"]) == 1 and parse_iso_epoch(c["date"]) <= SELECTION_UNTIL_EPOCH
    ]
    with_test = [c for c in eligible if classify_commit(c["subject"], c["files"]) == "fix-with-test"]
    without_test = [
        c for c in eligible if classify_commit(c["subject"], c["files"]) == "fix-without-test"
    ]
    return {
        "selected": with_test[:MAX_PER_PROJECT],
        "fix_with_test": len(with_test),
        "fix_without_test": len(without_test),
    }


def has_dependency(pkg, name):
    if not isinstance(pkg, dict):
        return False
    for field in ("dependencies", "devDependencies", "optionalDependencies"):
        sec = pkg.get(field)
        if isinstance(sec, dict) and name in sec:
            return True
    return False


def detect_runner(pkg, imports, root_files):
    if has_dependency(pkg, "vitest"):
        return "vitest"
    most = max(imports["vitest"], imports["bun"], imports["node"])
    if most > 0:
        if imports["vitest"] == most:
            return "vitest"
        return "bun-test" if imports["bun"] == most else "node-test"
    if has_dependency(pkg, "vite-plus"):
        return "vitest"
    if any(name in root_files for name in ("bunfig.toml", "bun.lock", "bun.lockb")):
        return "bun-test"
    scripts = pkg.get("scripts") if isinstance(pkg, dict) else None
    if isinstance(scripts, dict):
        for val in scripts.values():
            if isinstance(val, str) and (
                "node --test" in val or re.search(r"(?:^|[\s/])borp\b", val)
            ):
                return "node-test"
    return None


def count_test_imports(grep_output):
    modules = {"vitest": set(), "bun": set(), "node": set()}
    mapping = {
        "vitest": "vitest",
        "vite-plus/test": "vitest",
        "bun:test": "bun",
        "node:test": "node",
    }
    for line in grep_output.splitlines():
        m = TEST_MODULE_LINE_RE.search(line)
        if not m:
            continue
        path, mod = m.group(1), m.group(2)
        if not is_test_file(path) or HIDDEN_OR_VENDOR_RE.search(path):
            continue
        modules[mapping[mod]].add(path)
    return {k: len(v) for k, v in modules.items()}


def package_directory(files, tree):
    def nearest(file_path):
        parts = file_path.split("/")[:-1]
        for depth in range(len(parts), 0, -1):
            cand = "/".join(parts[:depth])
            if f"{cand}/package.json" in tree:
                return cand
        return ""

    dirs = {nearest(f) for f in files}
    return next(iter(dirs)) if len(dirs) == 1 else ""


def filter_patch(patch_text, keep_fn):
    sections = re.split(r"(?m)(?=^diff --git )", patch_text)
    kept = []
    for sec in sections:
        if not sec:
            continue
        m = re.search(r"(?m)^\+\+\+ b/(.+)$", sec)
        if m and keep_fn(m.group(1)):
            kept.append(sec)
    return "".join(kept)


def added_lines(patch_text):
    files = {}
    cur = None
    line_no = 0
    for text in patch_text.split("\n"):
        if text.startswith("+++ "):
            path = re.sub(r"^b/", "", text[4:])
            if path == "/dev/null":
                cur = None
            else:
                cur = files.setdefault(path, set())
        elif text.startswith("@@"):
            m = re.search(r"\+(\d+)", text)
            line_no = int(m.group(1)) if m else 0
        elif text.startswith("+") or text.startswith(" "):
            if text.startswith("+") and cur is not None:
                cur.add(line_no)
            line_no += 1
    return files


def build_synthetic_diff(pkg_dir, lines_by_file):
    """Build a valid unified diff selecting exact 1-based lines in existing files."""
    chunks = []
    for rel_path in sorted(lines_by_file.keys()):
        target_lines = sorted(set(lines_by_file[rel_path]))
        if not target_lines:
            continue
        full_path = os.path.join(pkg_dir, rel_path)
        with open(full_path, encoding="utf-8", errors="surrogateescape") as fh:
            raw = fh.read()
        file_lines = raw.splitlines()
        chunks.append(f"diff --git a/{rel_path} b/{rel_path}\n")
        chunks.append(f"--- a/{rel_path}\n")
        chunks.append(f"+++ b/{rel_path}\n")
        for ln in target_lines:
            if ln < 1 or ln > len(file_lines):
                continue
            text = file_lines[ln - 1]
            chunks.append(f"@@ -{ln},1 +{ln},1 @@\n")
            chunks.append(f"-{text}\n")
            chunks.append(f"+{text}\n")
    return "".join(chunks)


def sample_control_lines(project, sha, rel_file, ctrl_pool_sorted, fixed_count):
    if not ctrl_pool_sorted:
        return []
    m = min(len(ctrl_pool_sorted), max(fixed_count, CTRL_MIN_LINES))
    seed_hex = hashlib.sha256(
        f"04-mutation-base-rate:{project}:{sha}:{rel_file}".encode("utf-8")
    ).hexdigest()
    rng = random.Random(int(seed_hex, 16))
    return sorted(rng.sample(ctrl_pool_sorted, m))


def sanitize_text(text, work_dir=None, limit=400):
    if text is None:
        return ""
    out = str(text)
    if work_dir:
        out = out.replace(work_dir, "<work_dir>")
    home = os.path.expanduser("~")
    if home and home != "~":
        out = out.replace(home, "<home>")
    out = out.replace("\u2014", "-").replace("\r", " ").replace("\n", " ")
    out = re.sub(r"\s+", " ", out).strip()
    return out[:limit]


def error_class(reason):
    msg = reason or ""
    for label, rx in ERROR_CLASS_RES:
        if rx.search(msg):
            return label
    return "other"


def resolve_bin(name):
    """Resolve binary directly, bypassing mise shims so repo configs cannot override tools."""
    if os.path.isabs(name) and os.path.isfile(name):
        return name
    if shutil.which("mise"):
        r = subprocess.run(["mise", "which", name], capture_output=True, text=True)
        cand = r.stdout.strip()
        if r.returncode == 0 and cand and os.path.isfile(cand) and "/shims/" not in cand:
            return cand
    if name == "bun":
        mise_bun_root = os.path.expanduser("~/.local/share/mise/installs/bun")
        if os.path.isdir(mise_bun_root):
            versions = sorted(os.listdir(mise_bun_root), reverse=True)
            for ver in versions:
                cand = os.path.join(mise_bun_root, ver, "bin", "bun")
                if os.path.isfile(cand) and os.access(cand, os.X_OK):
                    return cand
        home_bun = os.path.expanduser("~/.bun/bin/bun")
        if os.path.isfile(home_bun) and os.access(home_bun, os.X_OK):
            return home_bun
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or "/mise/shims" in d:
            continue
        cand = os.path.join(d, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return shutil.which(name) or name


ENV_ALLOWLIST = ("LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ")


def ensure_private_dir(path):
    """Create or validate a non-symlink directory owned by the current user with 0700 mode."""
    if os.path.islink(path):
        raise RuntimeError(f"Refusing symlink directory: {path}")
    os.makedirs(path, mode=0o700, exist_ok=True)
    st = os.lstat(path)
    if st.st_uid != os.getuid():
        raise RuntimeError(f"Refusing directory not owned by current user: {path}")
    os.chmod(path, 0o700)
    return path


def build_clean_env(tool_bins, sandbox_home, extra=None):
    """Build a minimal allowlisted environment with an isolated empty HOME (no host secrets)."""
    ensure_private_dir(sandbox_home)
    tmp_dir = ensure_private_dir(os.path.join(sandbox_home, "tmp"))
    cache_dir = ensure_private_dir(os.path.join(sandbox_home, "cache"))
    env = {k: os.environ[k] for k in ENV_ALLOWLIST if k in os.environ}
    path_parts = []
    seen = set()
    for path in tool_bins.values():
        if path and os.path.isabs(path):
            d = os.path.dirname(path)
            if d not in seen and "/mise/shims" not in d:
                path_parts.append(d)
                seen.add(d)
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d and "/mise/shims" not in d and d not in seen:
            path_parts.append(d)
            seen.add(d)
    env["PATH"] = os.pathsep.join(path_parts)
    env["HOME"] = sandbox_home
    env["TMPDIR"] = tmp_dir
    env["XDG_CONFIG_HOME"] = ensure_private_dir(os.path.join(sandbox_home, "config"))
    env["XDG_CACHE_HOME"] = cache_dir
    env["XDG_DATA_HOME"] = ensure_private_dir(os.path.join(sandbox_home, "data"))
    env["npm_config_cache"] = os.path.join(cache_dir, "npm")
    env["COREPACK_HOME"] = os.path.join(cache_dir, "corepack")
    env["YARN_CACHE_FOLDER"] = os.path.join(cache_dir, "yarn")
    env["BUN_INSTALL_CACHE_DIR"] = os.path.join(cache_dir, "bun")
    env["CI"] = "1"
    env["HUSKY"] = "0"
    env["FORCE_COLOR"] = "0"
    env["NO_COLOR"] = "1"
    env["FALLOW_TELEMETRY"] = "off"
    env["FALLOW_TELEMETRY_DISABLED"] = "1"
    env["DO_NOT_TRACK"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["YARN_IGNORE_PATH"] = "1"
    env["YARN_ENABLE_SCRIPTS"] = "0"
    env["YARN_ENABLE_TELEMETRY"] = "0"
    env["COREPACK_ENABLE_DOWNLOAD_PROMPT"] = "0"
    if extra:
        env.update(extra)
    return env


def git_run(repo_dir, args, env, check=True, timeout=300):
    r = subprocess.run(
        ["git", "-C", repo_dir, *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )
    if check and r.returncode != 0:
        raise RuntimeError(f"git {args[:4]} failed ({r.returncode}): {r.stderr[-400:]}")
    return r


def ensure_clone(url, dest, env):
    if os.path.isdir(os.path.join(dest, ".git")):
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    r = subprocess.run(
        ["git", "clone", "--quiet", "--filter=blob:none", url, dest],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
    )
    if r.returncode != 0:
        raise RuntimeError(f"git clone {url} failed: {r.stderr[-400:]}")


def read_manifests(work_dir, env):
    oracles_dir = os.path.join(work_dir, "oracles")
    ensure_clone(ORACLES_REPO, oracles_dir, env)
    git_run(oracles_dir, ["checkout", "--quiet", "--detach", ORACLES_COMMIT], env)
    root = os.path.join(oracles_dir, ORACLES_MANIFESTS_REL)
    manifests = []
    for name in sorted(os.listdir(root)):
        mpath = os.path.join(root, name, "manifest.json")
        if os.path.isfile(mpath):
            with open(mpath, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data.get("url"), str) and isinstance(data.get("cutoff"), str):
                manifests.append(data)
    manifests.sort(key=lambda m: m["name"])
    return manifests


def tree_files(repo_dir, revision, env):
    out = git_run(repo_dir, ["ls-tree", "-r", "--name-only", revision], env).stdout
    return {ln for ln in out.splitlines() if ln}


def read_json_at(repo_dir, revision, rel_path, env):
    r = git_run(repo_dir, ["show", f"{revision}:{rel_path}"], env, check=False)
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except json.JSONDecodeError:
        return None


def runner_at(repo_dir, revision, pkg, env):
    prefix = "" if pkg == "" else f"{pkg}/"
    grep = git_run(
        repo_dir,
        ["grep", "-o", "-E", TEST_MODULE_PATTERN, revision, "--", "." if pkg == "" else pkg],
        env,
        check=False,
    )
    files = tree_files(repo_dir, revision, env)
    root_files = {
        p[len(prefix) :]
        for p in files
        if p.startswith(prefix) and "/" not in p[len(prefix) :]
    }
    return detect_runner(
        read_json_at(repo_dir, revision, f"{prefix}package.json", env),
        count_test_imports(grep.stdout or ""),
        root_files,
    )


def select_project(work_dir, manifest, env):
    repo_dir = os.path.join(work_dir, "repos", manifest["name"])
    ensure_clone(manifest["url"], repo_dir, env)
    branch = git_run(repo_dir, ["rev-parse", "--abbrev-ref", "origin/HEAD"], env).stdout.strip()
    log_text = git_run(
        repo_dir,
        [
            "log",
            "--first-parent",
            "--reverse",
            "--format=%x00%H%x09%P%x09%cI%x09%s",
            "--name-only",
            f"{manifest['cutoff']}..{branch}",
        ],
        env,
    ).stdout
    sel = select_commits(parse_git_log(log_text))
    described = []
    for c in sel["selected"]:
        parent = c["parents"][0]
        sources = [f for f in c["files"] if is_source_file(f)]
        tests = [f for f in c["files"] if is_test_file(f)]
        tree = tree_files(repo_dir, c["sha"], env)
        pkg = package_directory(sources + tests, tree)
        runner = runner_at(repo_dir, parent, pkg, env)
        described.append(
            {
                **c,
                "parent": parent,
                "sources": sources,
                "tests": tests,
                "pkg": pkg,
                "runner": runner,
            }
        )
    return {
        "manifest": manifest,
        "repo_dir": repo_dir,
        "fix_with_test": sel["fix_with_test"],
        "fix_without_test": sel["fix_without_test"],
        "selected": described,
    }


def install_commands(files, pkg, tool_bins):
    pm = (pkg.get("packageManager") or "") if isinstance(pkg, dict) else ""
    manager = pm.split("@")[0] if pm else None
    yarn_env = {
        "YARN_IGNORE_PATH": "1",
        "YARN_ENABLE_SCRIPTS": "0",
        "YARN_ENABLE_TELEMETRY": "0",
    }

    def maybe_corepack(tool, args):
        if manager == tool and os.path.isfile(tool_bins["corepack"]):
            return (
                tool_bins["corepack"],
                [tool, *args],
                {"COREPACK_ENABLE_DOWNLOAD_PROMPT": "0", **yarn_env},
            )
        return (tool_bins[tool], args, yarn_env)

    if "pnpm-lock.yaml" in files or manager == "pnpm":
        return [
            maybe_corepack("pnpm", ["install", "--frozen-lockfile", "--ignore-scripts", "--ignore-pnpmfile"]),
            maybe_corepack("pnpm", ["install", "--no-frozen-lockfile", "--ignore-scripts", "--ignore-pnpmfile"]),
        ]
    m_yarn = re.match(r"^yarn@(\d+)", pm)
    yarn_major = int(m_yarn.group(1)) if m_yarn else 1
    if (manager == "yarn" and yarn_major >= 2) or ".yarnrc.yml" in files:
        return [
            maybe_corepack("yarn", ["install", "--immutable", "--mode=skip-build"]),
            maybe_corepack("yarn", ["install", "--mode=skip-build"]),
        ]
    if "yarn.lock" in files or manager == "yarn":
        return [
            maybe_corepack("yarn", ["install", "--frozen-lockfile", "--ignore-scripts"]),
            maybe_corepack("yarn", ["install", "--ignore-scripts"]),
        ]
    if "bun.lock" in files or "bun.lockb" in files:
        return [
            (tool_bins["bun"], ["install", "--frozen-lockfile", "--ignore-scripts"], {}),
            (tool_bins["bun"], ["install", "--ignore-scripts"], {}),
        ]
    npm_args = ["--ignore-scripts", "--no-audit", "--no-fund"]
    if "package-lock.json" in files:
        return [
            (tool_bins["npm"], ["ci", *npm_args], {}),
            (tool_bins["npm"], ["install", *npm_args], {}),
        ]
    return [(tool_bins["npm"], ["install", *npm_args], {})]


def run_logged(log_path, cmd, args, cwd, env, timeout):
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    timed_out = False
    proc_err = None
    returncode = None
    stdout = ""
    stderr = ""
    try:
        r = subprocess.run(
            [cmd, *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        returncode = r.returncode
        stdout = r.stdout or ""
        stderr = r.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout = (exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else exc.stdout) or ""
        stderr = (exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else exc.stderr) or ""
    except OSError as exc:
        proc_err = str(exc)
    with open(log_path, "w", encoding="utf-8", errors="replace") as fh:
        fh.write(f"$ {cmd} {' '.join(args)}\n(cwd {cwd})\nexit={returncode} timeout={timed_out} err={proc_err}\n")
        fh.write(f"--- stdout\n{stdout}\n--- stderr\n{stderr}\n")
    return {
        "returncode": returncode,
        "timed_out": timed_out,
        "error": proc_err,
        "stdout": stdout,
        "stderr": stderr,
    }


def checkout_clean(wt_dir, revision, env):
    git_run(wt_dir, ["checkout", "--quiet", "--force", "--detach", revision], env)
    git_run(wt_dir, ["clean", "-fdq"], env)


def ensure_installed(ctx, revision):
    ls_out = git_run(ctx["wt_dir"], ["ls-tree", "-r", revision], ctx["env"]).stdout
    key = "\n".join(
        ln
        for ln in ls_out.splitlines()
        if ln.split("/")[-1].split("\t")[-1] in MANIFEST_FILES
    )
    if key == ctx["installed_key"]:
        return ctx["install_ok"]
    files = tree_files(ctx["wt_dir"], revision, ctx["env"])
    pkg = read_json_at(ctx["wt_dir"], revision, "package.json", ctx["env"])
    cmds = install_commands(files, pkg, ctx["tool_bins"])
    ok = False
    for idx, (cmd, args, extra_env) in enumerate(cmds):
        step_env = {**ctx["env"], **extra_env}
        log_path = os.path.join(ctx["logs_dir"], f"install-{revision[:10]}-{idx}.log")
        res = run_logged(log_path, cmd, args, ctx["wt_dir"], step_env, INSTALL_TIMEOUT)
        if res["returncode"] == 0 and not res["timed_out"] and res["error"] is None:
            ok = True
            break
    ctx["installed_key"] = key
    ctx["install_ok"] = ok
    return ok


def find_node_bin(wt_dir, pkg_dir, name):
    cur = pkg_dir
    while True:
        cand = os.path.join(cur, "node_modules", ".bin", name)
        if os.path.isfile(cand):
            return cand
        if cur == wt_dir or cur == os.path.dirname(cur):
            return None
        cur = os.path.dirname(cur)


def runnable_tests(tests):
    named = [t for t in tests if TEST_NAME_RE.search(t)]
    return named if named else tests


def test_verdict(res):
    if res["timed_out"]:
        return "timeout"
    if res["error"] is not None:
        return "error"
    if res["returncode"] == 0:
        return "pass"
    output = f"{res['stdout']}{res['stderr']}"
    return "error" if any(rx.search(output) for rx in SETUP_FAILURE_RES) else "fail"


def run_tests(ctx, runner, pkg_dir, test_files, label):
    if not test_files:
        return "error"
    rel_files = [os.path.relpath(os.path.join(ctx["wt_dir"], f), pkg_dir) for f in test_files]
    if runner == "vitest":
        cmd = find_node_bin(ctx["wt_dir"], pkg_dir, "vitest")
        args = ["run", *rel_files]
    elif runner == "bun-test":
        cmd = ctx["tool_bins"]["bun"]
        args = ["test", *[f"./{f}" for f in rel_files]]
    elif runner == "node-test":
        cmd = ctx["tool_bins"]["node"]
        args = ["--test", *rel_files]
    else:
        return "error"
    if not cmd:
        return "error"
    res = run_logged(
        os.path.join(ctx["logs_dir"], f"{label}.log"),
        cmd,
        args,
        pkg_dir,
        ctx["env"],
        TEST_TIMEOUT,
    )
    return test_verdict(res)


def fact_c_verdict(revert, fix, placebo):
    if revert in ("error", "timeout") or fix in ("error", "timeout"):
        return "error"
    if fix == "fail":
        return "fails-on-fix"
    if revert == "pass":
        return "no-flip"
    if placebo == "pass":
        return "placebo-flip"
    if placebo == "fail":
        return "fail-to-pass"
    return "no-placebo"


def assert_fallow_envelope(report, expected_kind):
    if report.get("version") != PINNED_FALLOW_VERSION:
        raise RuntimeError(
            f"fallow version mismatch: expected {PINNED_FALLOW_VERSION}, got {report.get('version')!r}"
        )
    if report.get("protocol_version") != 1:
        raise RuntimeError(f"unexpected protocol_version: {report.get('protocol_version')!r}")
    if expected_kind and report.get("kind") != expected_kind:
        raise RuntimeError(f"unexpected kind: expected {expected_kind!r}, got {report.get('kind')!r}")


def classify_line_statuses(statuses):
    if not statuses:
        return "undecided"
    if any(s in FLAGGED_STATUSES for s in statuses):
        return "flagged"
    if all(s in KILLED_STATUSES for s in statuses):
        return "killed"
    return "undecided"


def runtime_for_runner(runner, tool_bins):
    return tool_bins["bun"] if runner == "bun-test" else tool_bins["node"]


def run_fallow_plan(ctx, pkg_dir, rel_source_files, label):
    args = [
        "mutation",
        "--plan",
        "--root",
        pkg_dir,
        "--format",
        "json",
        "--quiet",
        "--no-cache",
        "--allow-dirty",
        *rel_source_files,
    ]
    res = run_logged(
        os.path.join(ctx["logs_dir"], f"{label}-plan.log"),
        ctx["fallow_bin"],
        args,
        pkg_dir,
        ctx["env"],
        PLAN_TIMEOUT,
    )
    if res["timed_out"] or res["error"] is not None:
        return None, "plan-error", res["error"] or "timeout"
    try:
        report = json.loads(res["stdout"])
    except json.JSONDecodeError:
        tail = "\n".join(res["stderr"].strip().splitlines()[-3:])
        return None, "plan-error", tail or "invalid-json"
    if report.get("kind") != "mutation-plan":
        return None, "plan-error", str(report.get("message") or "unexpected-kind")
    assert_fallow_envelope(report, "mutation-plan")
    runner_info = report.get("runner")
    if isinstance(runner_info, dict) and runner_info.get("supported") is False:
        return report, "plan-unsupported-runner", str(runner_info.get("message") or "unsupported-runner")
    return report, None, ""


def run_fallow_mutation(ctx, pkg_dir, runner, patch_path, label):
    args = [
        "mutation",
        "--diff-file",
        patch_path,
        "--root",
        pkg_dir,
        "--runtime",
        runtime_for_runner(runner, ctx["tool_bins"]),
        "--format",
        "json",
        "--quiet",
        "--no-cache",
        "--allow-dirty",
        "--concurrency",
        "2",
        "--time-budget",
        TIME_BUDGET,
    ]
    t0 = time.monotonic()
    res = run_logged(
        os.path.join(ctx["logs_dir"], f"{label}-mutation.log"),
        ctx["fallow_bin"],
        args,
        pkg_dir,
        ctx["env"],
        MUTATION_TIMEOUT,
    )
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    if res["timed_out"] or res["error"] is not None:
        return None, elapsed_ms, "timeout" if res["timed_out"] else res["error"]
    try:
        report = json.loads(res["stdout"])
    except json.JSONDecodeError:
        tail = "\n".join(res["stderr"].strip().splitlines()[-3:])
        return None, elapsed_ms, tail or "invalid-json"
    if not isinstance(report, dict) or not isinstance(report.get("mutants"), list):
        msg = None
        if isinstance(report, dict):
            msg = report.get("message") or (
                report.get("error").get("message") if isinstance(report.get("error"), dict) else None
            )
        tail = "\n".join(res["stderr"].strip().splitlines()[-3:])
        return None, elapsed_ms, str(msg or tail or "missing-mutants")
    assert_fallow_envelope(report, "mutation")
    return report, report.get("elapsed_ms") or elapsed_ms, ""


def measure_fact_c(ctx, commit, label):
    fix_files = tree_files(ctx["wt_dir"], commit["sha"], ctx["env"])
    tests = [t for t in commit["tests"] if t in fix_files]
    runnable = runnable_tests(tests)
    pkg_dir = os.path.join(ctx["wt_dir"], commit["pkg"]) if commit["pkg"] else ctx["wt_dir"]

    def checkout_with_fix_tests(rev):
        checkout_clean(ctx["wt_dir"], rev, ctx["env"])
        if tests:
            git_run(ctx["wt_dir"], ["checkout", "--quiet", commit["sha"], "--", *tests], ctx["env"])

    gp_res = git_run(
        ctx["wt_dir"], ["rev-parse", "--verify", "--quiet", f"{commit['parent']}^"], ctx["env"], check=False
    )
    grandparent = gp_res.stdout.strip()
    placebo = "none"
    if grandparent:
        checkout_with_fix_tests(grandparent)
        placebo = (
            run_tests(ctx, commit["runner"], pkg_dir, runnable, f"{label}-placebo")
            if ensure_installed(ctx, grandparent)
            else "error"
        )
    checkout_with_fix_tests(commit["parent"])
    revert = (
        run_tests(ctx, commit["runner"], pkg_dir, runnable, f"{label}-revert")
        if ensure_installed(ctx, commit["parent"])
        else "error"
    )
    checkout_clean(ctx["wt_dir"], commit["sha"], ctx["env"])
    fix = (
        run_tests(ctx, commit["runner"], pkg_dir, runnable, f"{label}-fix")
        if ensure_installed(ctx, commit["sha"])
        else "error"
    )
    return {
        "fact_c": fact_c_verdict(revert, fix, placebo),
        "test_fix": fix,
        "test_revert": revert,
        "test_placebo": placebo,
    }


def empty_commit_row(project, commit, status, exclusion_reason, work_dir, note=""):
    return {
        "project": project,
        "sha": commit["sha"],
        "parent_sha": commit["parent"],
        "committer_date": commit["date"],
        "subject": sanitize_text(commit["subject"], work_dir, 240),
        "package_dir": commit["pkg"],
        "runner": commit["runner"] or "",
        "source_files_changed": len(commit["sources"]),
        "test_files_changed": len(commit["tests"]),
        "status": status,
        "exclusion_reason": exclusion_reason,
        "completion_status": "",
        "fact_c": "",
        "test_fix": "",
        "test_revert": "",
        "test_placebo": "",
        "paired_files": 0,
        "unpaired_fixed_files": 0,
        "fixed_planned_lines": 0,
        "fixed_decided_lines": 0,
        "fixed_flagged_lines": 0,
        "fixed_decided_mutants": 0,
        "fixed_flagged_mutants": 0,
        "fixed_survived_mutants": 0,
        "fixed_no_coverage_mutants": 0,
        "fixed_killed_mutants": 0,
        "ctrl_pool_lines": 0,
        "ctrl_sampled_lines": 0,
        "ctrl_decided_lines": 0,
        "ctrl_flagged_lines": 0,
        "ctrl_decided_mutants": 0,
        "ctrl_flagged_mutants": 0,
        "ctrl_survived_mutants": 0,
        "ctrl_no_coverage_mutants": 0,
        "ctrl_killed_mutants": 0,
        "h2_eligible": 0,
        "elapsed_ms": 0,
        "note": sanitize_text(note, work_dir, 400),
    }


def measure_one_commit(ctx, project, commit, work_dir, skip_fact_c=False):
    label = commit["sha"][:10]
    if not commit["runner"]:
        return empty_commit_row(project, commit, "excluded", "unsupported-runner", work_dir), [], []

    checkout_clean(ctx["wt_dir"], commit["parent"], ctx["env"])
    if not ensure_installed(ctx, commit["parent"]):
        return empty_commit_row(project, commit, "excluded", "install-failed", work_dir), [], []

    pkg = commit["pkg"]
    pkg_dir = os.path.join(ctx["wt_dir"], pkg) if pkg else ctx["wt_dir"]
    diff_args = ["diff", "-M", "-C"]
    if pkg:
        diff_args.append(f"--relative={pkg}")
    diff_args.extend([commit["sha"], commit["parent"]])
    raw_diff = git_run(ctx["wt_dir"], diff_args, ctx["env"]).stdout
    patch = filter_patch(
        raw_diff,
        lambda p: is_source_file(p if pkg == "" else f"{pkg}/{p}"),
    )
    fixed_lines_by_file = added_lines(patch)
    existing_fixed_files = sorted(
        f for f, lines in fixed_lines_by_file.items() if lines and os.path.isfile(os.path.join(pkg_dir, f))
    )
    if not existing_fixed_files:
        return (
            empty_commit_row(
                project, commit, "excluded", "no-fixed-mutants", work_dir, note="insertion-only"
            ),
            [],
            [],
        )

    plan, plan_err, plan_msg = run_fallow_plan(ctx, pkg_dir, existing_fixed_files, label)
    if plan_err is not None:
        return (
            empty_commit_row(project, commit, "excluded", plan_err, work_dir, note=plan_msg),
            [],
            [],
        )

    # Collect non-pruned executable mutable lines per changed file from --plan.
    plan_disp_by_id = {}
    mut_lines_by_file = {f: set() for f in existing_fixed_files}
    for m in plan.get("mutants", []):
        mid = m.get("mutant_id", "")
        disp = m.get("disposition", "")
        if mid:
            plan_disp_by_id[mid] = disp
        f = m.get("file", "")
        if f in mut_lines_by_file and disp in ELIGIBLE_PLAN_DISPOSITIONS:
            mut_lines_by_file[f].add(int(m["line"]))

    fixed_mut_by_file = {}
    ctrl_pool_by_file = {}
    ctrl_sample_by_file = {}
    unpaired_fixed_files = 0
    for f in existing_fixed_files:
        f_mut = sorted(mut_lines_by_file[f] & fixed_lines_by_file[f])
        c_pool = sorted(mut_lines_by_file[f] - fixed_lines_by_file[f])
        if not f_mut:
            continue
        if not c_pool:
            unpaired_fixed_files += 1
            continue
        fixed_mut_by_file[f] = f_mut
        ctrl_pool_by_file[f] = c_pool
        ctrl_sample_by_file[f] = sample_control_lines(project, commit["sha"], f, c_pool, len(f_mut))

    if not fixed_mut_by_file:
        reason = "no-control-lines" if unpaired_fixed_files > 0 else "no-fixed-mutants"
        row = empty_commit_row(project, commit, "excluded", reason, work_dir)
        row["unpaired_fixed_files"] = unpaired_fixed_files
        return row, [], []

    combined_lines = {
        f: sorted(set(fixed_mut_by_file[f]) | set(ctrl_sample_by_file[f]))
        for f in fixed_mut_by_file
    }
    synth_patch = build_synthetic_diff(pkg_dir, combined_lines)
    patch_path = os.path.join(ctx["logs_dir"], f"{label}-paired.patch")
    os.makedirs(ctx["logs_dir"], exist_ok=True)
    with open(patch_path, "w", encoding="utf-8") as fh:
        fh.write(synth_patch)

    report, elapsed_ms, mut_err = run_fallow_mutation(
        ctx, pkg_dir, commit["runner"], patch_path, label
    )
    if report is None:
        cls = error_class(mut_err)
        row = empty_commit_row(
            project,
            commit,
            "excluded",
            f"mutation-error:{cls}",
            work_dir,
            note=mut_err,
        )
        row["elapsed_ms"] = elapsed_ms
        row["unpaired_fixed_files"] = unpaired_fixed_files
        return row, [], []

    comp_obj = report.get("completion") or {}
    comp_status = comp_obj.get("status") or ""
    comp_reasons = [str(x) for x in (comp_obj.get("reasons") or [])]
    comp_label = (
        f"{comp_status}:{','.join(comp_reasons)}" if comp_status != "complete" and comp_reasons else comp_status
    )
    fixed_sets = {f: set(ls) for f, ls in fixed_mut_by_file.items()}
    ctrl_sets = {f: set(ls) for f, ls in ctrl_sample_by_file.items()}

    # Assign mutants strictly by (file, line) to fixed or control.
    per_file_arm_lines = {
        f: {"fixed": {ln: [] for ln in fixed_mut_by_file[f]}, "control": {ln: [] for ln in ctrl_sample_by_file[f]}}
        for f in fixed_mut_by_file
    }
    mutant_rows = []
    any_pending = False
    for m in report.get("mutants", []):
        f = m.get("file", "")
        ln = int(m.get("line", 0))
        if f not in fixed_sets:
            continue
        if ln in fixed_sets[f]:
            arm = "fixed"
        elif ln in ctrl_sets[f]:
            arm = "control"
        else:
            continue
        status = m.get("status", "")
        if status == "pending":
            any_pending = True
        per_file_arm_lines[f][arm][ln].append(status)
        mutant_rows.append(
            {
                "project": project,
                "sha": commit["sha"],
                "file": f,
                "line": ln,
                "arm": arm,
                "mutant_id": m.get("mutant_id", ""),
                "operator": m.get("operator", ""),
                "plan_disposition": plan_disp_by_id.get(m.get("mutant_id", ""), ""),
                "status": status,
            }
        )

    truncated = any_pending or (
        comp_status != "complete"
        and not (comp_reasons and all(r in ALLOWED_PARTIAL_REASONS for r in comp_reasons))
    )
    if truncated:
        row = empty_commit_row(
            project,
            commit,
            "excluded",
            "incomplete-run",
            work_dir,
            note=f"completion={comp_label} any_pending={any_pending}",
        )
        row["completion_status"] = comp_label
        row["elapsed_ms"] = elapsed_ms
        row["unpaired_fixed_files"] = unpaired_fixed_files
        return row, [], []

    file_rows = []
    valid_files = set()
    for f in sorted(fixed_mut_by_file.keys()):
        def agg_arm(line_map):
            dec_lines = 0
            flg_lines = 0
            dec_mut = 0
            flg_mut = 0
            surv_mut = 0
            nocov_mut = 0
            kill_mut = 0
            for statuses in line_map.values():
                lv = classify_line_statuses(statuses)
                if lv in ("flagged", "killed"):
                    dec_lines += 1
                    if lv == "flagged":
                        flg_lines += 1
                for st in statuses:
                    if st in FLAGGED_STATUSES or st in KILLED_STATUSES:
                        dec_mut += 1
                    if st in FLAGGED_STATUSES:
                        flg_mut += 1
                    if st == "survived":
                        surv_mut += 1
                    elif st == "no_coverage":
                        nocov_mut += 1
                    elif st in KILLED_STATUSES:
                        kill_mut += 1
            return {
                "dec_lines": dec_lines,
                "flg_lines": flg_lines,
                "dec_mut": dec_mut,
                "flg_mut": flg_mut,
                "surv_mut": surv_mut,
                "nocov_mut": nocov_mut,
                "kill_mut": kill_mut,
            }

        fa = agg_arm(per_file_arm_lines[f]["fixed"])
        ca = agg_arm(per_file_arm_lines[f]["control"])
        if fa["dec_lines"] < 1 or ca["dec_lines"] < 1:
            unpaired_fixed_files += 1
            continue
        valid_files.add(f)
        file_rows.append(
            {
                "project": project,
                "sha": commit["sha"],
                "file": f,
                "fixed_planned_lines": len(fixed_mut_by_file[f]),
                "fixed_decided_lines": fa["dec_lines"],
                "fixed_flagged_lines": fa["flg_lines"],
                "fixed_decided_mutants": fa["dec_mut"],
                "fixed_flagged_mutants": fa["flg_mut"],
                "fixed_survived_mutants": fa["surv_mut"],
                "fixed_no_coverage_mutants": fa["nocov_mut"],
                "fixed_killed_mutants": fa["kill_mut"],
                "ctrl_pool_lines": len(ctrl_pool_by_file[f]),
                "ctrl_sampled_lines": len(ctrl_sample_by_file[f]),
                "ctrl_decided_lines": ca["dec_lines"],
                "ctrl_flagged_lines": ca["flg_lines"],
                "ctrl_decided_mutants": ca["dec_mut"],
                "ctrl_flagged_mutants": ca["flg_mut"],
                "ctrl_survived_mutants": ca["surv_mut"],
                "ctrl_no_coverage_mutants": ca["nocov_mut"],
                "ctrl_killed_mutants": ca["kill_mut"],
            }
        )

    if not file_rows:
        row = empty_commit_row(
            project, commit, "excluded", "no-decided-paired-files", work_dir
        )
        row["completion_status"] = comp_label
        row["elapsed_ms"] = elapsed_ms
        row["unpaired_fixed_files"] = unpaired_fixed_files
        return row, [], []

    kept_mutants = [m for m in mutant_rows if m["file"] in valid_files]
    kept_mutants.sort(key=lambda m: (m["file"], m["line"], m["arm"], m["mutant_id"]))

    fc = (
        {"fact_c": "skipped", "test_fix": "", "test_revert": "", "test_placebo": ""}
        if skip_fact_c
        else measure_fact_c(ctx, commit, label)
    )

    h2_eligible = int(all(r["ctrl_decided_lines"] >= r["fixed_decided_lines"] for r in file_rows))
    row = empty_commit_row(project, commit, "eligible", "", work_dir)
    row["completion_status"] = comp_label
    row["fact_c"] = fc["fact_c"]
    row["test_fix"] = fc["test_fix"]
    row["test_revert"] = fc["test_revert"]
    row["test_placebo"] = fc["test_placebo"]
    row["paired_files"] = len(file_rows)
    row["unpaired_fixed_files"] = unpaired_fixed_files
    row["h2_eligible"] = h2_eligible
    row["elapsed_ms"] = elapsed_ms
    for col in (
        "fixed_planned_lines",
        "fixed_decided_lines",
        "fixed_flagged_lines",
        "fixed_decided_mutants",
        "fixed_flagged_mutants",
        "fixed_survived_mutants",
        "fixed_no_coverage_mutants",
        "fixed_killed_mutants",
        "ctrl_pool_lines",
        "ctrl_sampled_lines",
        "ctrl_decided_lines",
        "ctrl_flagged_lines",
        "ctrl_decided_mutants",
        "ctrl_flagged_mutants",
        "ctrl_survived_mutants",
        "ctrl_no_coverage_mutants",
        "ctrl_killed_mutants",
    ):
        row[col] = sum(r[col] for r in file_rows)
    return row, file_rows, kept_mutants


def measure_project(project_info, fallow_bin, tool_bins, env, work_dir, skip_fact_c=False):
    name = project_info["manifest"]["name"]
    cache_path = os.path.join(work_dir, "cache", f"{name}.json")
    cache_key = {
        "fallow_version": PINNED_FALLOW_VERSION,
        "oracles_commit": ORACLES_COMMIT,
        "until": SELECTION_UNTIL,
        "max_per_project": MAX_PER_PROJECT,
        "ctrl_min_lines": CTRL_MIN_LINES,
        "time_budget": TIME_BUDGET,
        "skip_fact_c": skip_fact_c,
    }
    if os.path.isfile(cache_path) and not os.path.islink(cache_path):
        st = os.lstat(cache_path)
        if st.st_uid == os.getuid():
            with open(cache_path, encoding="utf-8") as fh:
                saved = json.load(fh)
            if saved.get("key") == cache_key:
                return saved

    has_supported = any(c["runner"] for c in project_info["selected"])
    if not has_supported:
        commit_rows = [
            empty_commit_row(name, c, "excluded", "unsupported-runner", work_dir)
            for c in project_info["selected"]
        ]
        proj_row = {
            "project": name,
            "repo_url": project_info["manifest"]["url"],
            "cutoff_sha": project_info["manifest"]["cutoff"],
            "fix_with_test": project_info["fix_with_test"],
            "fix_without_test": project_info["fix_without_test"],
            "selected_commits": len(project_info["selected"]),
            "supported_runner_commits": 0,
            "eligible_commits": 0,
            "error": "",
        }
        payload = {
            "key": cache_key,
            "project_row": proj_row,
            "commit_rows": commit_rows,
            "file_rows": [],
            "mutant_rows": [],
        }
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        return payload

    wt_dir = os.path.join(work_dir, "worktrees", name)
    git_run(project_info["repo_dir"], ["worktree", "remove", "--force", wt_dir], env, check=False)
    shutil.rmtree(wt_dir, ignore_errors=True)
    git_run(project_info["repo_dir"], ["worktree", "prune"], env, check=False)
    git_run(
        project_info["repo_dir"],
        ["worktree", "add", "--quiet", "--detach", wt_dir, "HEAD"],
        env,
    )
    ctx = {
        "wt_dir": wt_dir,
        "logs_dir": os.path.join(work_dir, "logs", name),
        "fallow_bin": fallow_bin,
        "tool_bins": tool_bins,
        "env": env,
        "installed_key": None,
        "install_ok": False,
    }
    commit_rows = []
    file_rows = []
    mutant_rows = []
    try:
        for commit in project_info["selected"]:
            sys.stderr.write(
                f"[measure] {name} {commit['sha'][:10]} runner={commit['runner'] or 'none'} {commit['subject'][:60]}\n"
            )
            crow, frows, mrows = measure_one_commit(
                ctx, name, commit, work_dir, skip_fact_c=skip_fact_c
            )
            commit_rows.append(crow)
            file_rows.extend(frows)
            mutant_rows.extend(mrows)
    finally:
        git_run(project_info["repo_dir"], ["worktree", "remove", "--force", wt_dir], env, check=False)
        shutil.rmtree(wt_dir, ignore_errors=True)

    proj_row = {
        "project": name,
        "repo_url": project_info["manifest"]["url"],
        "cutoff_sha": project_info["manifest"]["cutoff"],
        "fix_with_test": project_info["fix_with_test"],
        "fix_without_test": project_info["fix_without_test"],
        "selected_commits": len(project_info["selected"]),
        "supported_runner_commits": sum(1 for c in project_info["selected"] if c["runner"]),
        "eligible_commits": sum(1 for r in commit_rows if r["status"] == "eligible"),
        "error": "",
    }
    payload = {
        "key": cache_key,
        "project_row": proj_row,
        "commit_rows": commit_rows,
        "file_rows": file_rows,
        "mutant_rows": mutant_rows,
    }
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    return payload


def write_csv(path, fieldnames, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})


PROJECT_FIELDS = [
    "project",
    "repo_url",
    "cutoff_sha",
    "fix_with_test",
    "fix_without_test",
    "selected_commits",
    "supported_runner_commits",
    "eligible_commits",
    "error",
]
COMMIT_FIELDS = [
    "project",
    "sha",
    "parent_sha",
    "committer_date",
    "subject",
    "package_dir",
    "runner",
    "source_files_changed",
    "test_files_changed",
    "status",
    "exclusion_reason",
    "completion_status",
    "fact_c",
    "test_fix",
    "test_revert",
    "test_placebo",
    "paired_files",
    "unpaired_fixed_files",
    "fixed_planned_lines",
    "fixed_decided_lines",
    "fixed_flagged_lines",
    "fixed_decided_mutants",
    "fixed_flagged_mutants",
    "fixed_survived_mutants",
    "fixed_no_coverage_mutants",
    "fixed_killed_mutants",
    "ctrl_pool_lines",
    "ctrl_sampled_lines",
    "ctrl_decided_lines",
    "ctrl_flagged_lines",
    "ctrl_decided_mutants",
    "ctrl_flagged_mutants",
    "ctrl_survived_mutants",
    "ctrl_no_coverage_mutants",
    "ctrl_killed_mutants",
    "h2_eligible",
    "elapsed_ms",
    "note",
]
FILE_FIELDS = [
    "project",
    "sha",
    "file",
    "fixed_planned_lines",
    "fixed_decided_lines",
    "fixed_flagged_lines",
    "fixed_decided_mutants",
    "fixed_flagged_mutants",
    "fixed_survived_mutants",
    "fixed_no_coverage_mutants",
    "fixed_killed_mutants",
    "ctrl_pool_lines",
    "ctrl_sampled_lines",
    "ctrl_decided_lines",
    "ctrl_flagged_lines",
    "ctrl_decided_mutants",
    "ctrl_flagged_mutants",
    "ctrl_survived_mutants",
    "ctrl_no_coverage_mutants",
    "ctrl_killed_mutants",
]
MUTANT_FIELDS = [
    "project",
    "sha",
    "file",
    "line",
    "arm",
    "mutant_id",
    "operator",
    "plan_disposition",
    "status",
]


def run_synthetic_smoke_test(fallow_bin, tool_bins, env):
    """End-to-end verification on a synthetic repo before touching held-out data."""
    with tempfile.TemporaryDirectory(prefix="study04-synth-") as tmp:
        repo = os.path.join(tmp, "repo")
        os.makedirs(os.path.join(repo, "src"))
        os.makedirs(os.path.join(repo, "test"))
        git_run(repo, ["init", "-q"], env)
        git_run(repo, ["config", "user.name", "Synthetic"], env)
        git_run(repo, ["config", "user.email", "synth@example.com"], env)
        with open(os.path.join(repo, "package.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "synth", "type": "module", "scripts": {"test": "node --test"}}, fh)
        with open(os.path.join(repo, "src", "calc.js"), "w", encoding="utf-8") as fh:
            fh.write(
                "export function add(a, b) {\n"
                "  return a + b;\n"
                "}\n"
                "export function sub(a, b) {\n"
                "  return a - b;\n"
                "}\n"
                "export function mul(a, b) {\n"
                "  return a * b;\n"
                "}\n"
                "export function gt(a, b) {\n"
                "  return a > b;\n"
                "}\n"
                "export function untested(x) {\n"
                "  return x + 10;\n"
                "}\n"
            )
        with open(os.path.join(repo, "test", "calc.test.js"), "w", encoding="utf-8") as fh:
            fh.write(
                'import test from "node:test";\n'
                'import assert from "node:assert/strict";\n'
                'import { add, sub, mul, gt } from "../src/calc.js";\n'
                'test("add", () => { assert.equal(add(2, 3), 5); });\n'
                'test("sub", () => { assert.equal(sub(5, 2), 3); });\n'
                'test("mul", () => { assert.equal(mul(3, 4), 12); });\n'
                'test("gt weak", () => { assert.equal(gt(5, 1), true); });\n'
            )
        git_run(repo, ["add", "."], env)
        git_run(repo, ["commit", "-qm", "init"], env)
        # Parent commit (fix^): introduces a boundary bug in gt (>= vs >)
        with open(os.path.join(repo, "src", "calc.js"), "w", encoding="utf-8") as fh:
            fh.write(
                "export function add(a, b) {\n"
                "  return a + b;\n"
                "}\n"
                "export function sub(a, b) {\n"
                "  return a - b;\n"
                "}\n"
                "export function mul(a, b) {\n"
                "  return a * b;\n"
                "}\n"
                "export function gt(a, b) {\n"
                "  return a >= b;\n"
                "}\n"
                "export function untested(x) {\n"
                "  return x + 10;\n"
                "}\n"
            )
        git_run(repo, ["add", "."], env)
        git_run(repo, ["commit", "-qm", "chore: parent state"], env)
        parent_sha = git_run(repo, ["rev-parse", "HEAD"], env).stdout.strip()

        # Fix commit: fixes gt boundary and adds boundary test
        with open(os.path.join(repo, "src", "calc.js"), "w", encoding="utf-8") as fh:
            fh.write(
                "export function add(a, b) {\n"
                "  return a + b;\n"
                "}\n"
                "export function sub(a, b) {\n"
                "  return a - b;\n"
                "}\n"
                "export function mul(a, b) {\n"
                "  return a * b;\n"
                "}\n"
                "export function gt(a, b) {\n"
                "  return a > b;\n"
                "}\n"
                "export function untested(x) {\n"
                "  return x + 10;\n"
                "}\n"
            )
        with open(os.path.join(repo, "test", "calc.test.js"), "w", encoding="utf-8") as fh:
            fh.write(
                'import test from "node:test";\n'
                'import assert from "node:assert/strict";\n'
                'import { add, sub, mul, gt } from "../src/calc.js";\n'
                'test("add", () => { assert.equal(add(2, 3), 5); });\n'
                'test("sub", () => { assert.equal(sub(5, 2), 3); });\n'
                'test("mul", () => { assert.equal(mul(3, 4), 12); });\n'
                'test("gt exact", () => { assert.equal(gt(5, 1), true); assert.equal(gt(2, 2), false); });\n'
            )
        git_run(repo, ["add", "."], env)
        git_run(repo, ["commit", "-qm", "fix: reject equal values in gt"], env)
        fix_sha = git_run(repo, ["rev-parse", "HEAD"], env).stdout.strip()

        commit = {
            "sha": fix_sha,
            "parent": parent_sha,
            "date": "2026-12-01T00:00:00Z",
            "subject": "fix: reject equal values in gt",
            "sources": ["src/calc.js"],
            "tests": ["test/calc.test.js"],
            "pkg": "",
            "runner": "node-test",
        }
        ctx = {
            "wt_dir": repo,
            "logs_dir": os.path.join(tmp, "logs"),
            "fallow_bin": fallow_bin,
            "tool_bins": tool_bins,
            "env": env,
            "installed_key": None,
            "install_ok": True,
        }
        # Skip npm install inside synthetic temp repo without dependencies
        ctx["installed_key"] = "\n".join(
            ln
            for ln in git_run(repo, ["ls-tree", "-r", parent_sha], env).stdout.splitlines()
            if ln.split("/")[-1].split("\t")[-1] in MANIFEST_FILES
        )
        crow, frows, mrows = measure_one_commit(ctx, "synth", commit, tmp, skip_fact_c=False)
        assert crow["status"] == "eligible", f"expected eligible, got {crow}"
        assert crow["fixed_decided_lines"] == 1, f"expected 1 fixed line, got {crow}"
        assert crow["fixed_flagged_lines"] == 1, f"expected fixed line flagged, got {crow}"
        assert crow["ctrl_decided_lines"] == 4, f"expected 4 control lines, got {crow}"
        assert crow["ctrl_flagged_lines"] == 1, f"expected 1 flagged control line (untested), got {crow}"
        assert crow["h2_eligible"] == 1, f"expected h2_eligible=1, got {crow}"
        assert crow["fact_c"] == "placebo-flip", f"expected placebo-flip on grandparent=fixed, got {crow['fact_c']}"

        out_data = os.path.join(tmp, "data")
        out_res = os.path.join(tmp, "results")
        write_csv(os.path.join(out_data, "projects.csv"), PROJECT_FIELDS, [])
        write_csv(os.path.join(out_data, "commits.csv"), COMMIT_FIELDS, [crow])
        write_csv(os.path.join(out_data, "files.csv"), FILE_FIELDS, frows)
        write_csv(os.path.join(out_data, "mutants.csv"), MUTANT_FIELDS, mrows)
        analyze_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyze.py")
        r = subprocess.run(
            [sys.executable, analyze_script, "--data-dir", out_data, "--results-dir", out_res],
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, f"analyze.py failed on synthetic data: {r.stderr}"
        with open(os.path.join(out_res, "summary.json"), encoding="utf-8") as fh:
            summary = json.load(fh)
        h1 = summary["hypotheses"]["H1_line_survivor_diff"]
        h2 = summary["hypotheses"]["H2_commit_hit_diff"]
        assert abs(h1["fixed_mean"] - 1.0) < 1e-9, h1
        assert abs(h1["control_mean"] - 0.25) < 1e-9, h1
        assert abs(h1["diff"] - 0.75) < 1e-9, h1
        assert abs(h2["fixed_mean"] - 1.0) < 1e-9, h2
        assert abs(h2["control_mean"] - 0.25) < 1e-9, h2
        assert abs(h2["diff"] - 0.75) < 1e-9, h2
        print("OK: synthetic end-to-end smoke test passed (measure.py + fallow 4.1.0 + analyze.py)")


def main():
    parser = argparse.ArgumentParser(description="Measure Study 04 mutation base rate.")
    parser.add_argument(
        "--work-dir",
        default=None,
        help="Private 0700 work directory (defaults to a fresh mkdtemp directory)",
    )
    parser.add_argument("--data-dir", default=DATA_DIR)
    parser.add_argument("--fallow-bin", default=None)
    parser.add_argument("--projects", default=None, help="Comma-separated subset of projects")
    parser.add_argument("--workers", type=int, default=1, help="Parallel project workers")
    parser.add_argument("--skip-fact-c", action="store_true")
    parser.add_argument("--synthetic-test", action="store_true")
    args = parser.parse_args()

    fallow_bin = resolve_bin(args.fallow_bin or "fallow")
    tool_bins = {
        name: resolve_bin(name)
        for name in ("node", "npm", "pnpm", "yarn", "bun", "corepack")
    }

    if args.synthetic_test:
        with tempfile.TemporaryDirectory(prefix="study04-synth-home-") as synth_home:
            env = build_clean_env({**tool_bins, "fallow": fallow_bin}, synth_home)
            ver_out = subprocess.check_output([fallow_bin, "--version"], env=env, text=True).splitlines()[0]
            got_ver = ver_out.split()[1] if ver_out.startswith("fallow ") else ver_out
            if got_ver != PINNED_FALLOW_VERSION:
                raise RuntimeError(
                    f"Resolved fallow binary {fallow_bin} is version {got_ver}, expected {PINNED_FALLOW_VERSION}"
                )
            run_synthetic_smoke_test(fallow_bin, tool_bins, env)
        return 0

    if args.work_dir:
        work_dir = ensure_private_dir(os.path.abspath(args.work_dir))
    else:
        work_dir = tempfile.mkdtemp(prefix="fallow-study04-")
        os.chmod(work_dir, 0o700)
    sandbox_home = ensure_private_dir(os.path.join(work_dir, "sandbox-home"))
    env = build_clean_env({**tool_bins, "fallow": fallow_bin}, sandbox_home)

    ver_out = subprocess.check_output([fallow_bin, "--version"], env=env, text=True).splitlines()[0]
    got_ver = ver_out.split()[1] if ver_out.startswith("fallow ") else ver_out
    if got_ver != PINNED_FALLOW_VERSION:
        raise RuntimeError(
            f"Resolved fallow binary {fallow_bin} is version {got_ver}, expected {PINNED_FALLOW_VERSION}"
        )
    filter_set = set(args.projects.split(",")) if args.projects else None
    manifests = read_manifests(work_dir, env)
    if filter_set is not None:
        manifests = [m for m in manifests if m["name"] in filter_set]

    project_rows = []
    commit_rows = []
    file_rows = []
    mutant_rows = []

    def process_manifest(item):
        idx, manifest = item
        name = manifest["name"]
        sys.stderr.write(f"=== [{idx}/{len(manifests)}] {name} ===\n")
        try:
            proj_info = select_project(work_dir, manifest, env)
        except Exception as exc:
            return {
                "project_row": {
                    "project": name,
                    "repo_url": manifest["url"],
                    "cutoff_sha": manifest["cutoff"],
                    "fix_with_test": 0,
                    "fix_without_test": 0,
                    "selected_commits": 0,
                    "supported_runner_commits": 0,
                    "eligible_commits": 0,
                    "error": sanitize_text(str(exc), work_dir, 240),
                },
                "commit_rows": [],
                "file_rows": [],
                "mutant_rows": [],
            }
        return measure_project(
            proj_info, fallow_bin, tool_bins, env, work_dir, skip_fact_c=args.skip_fact_c
        )

    items = list(enumerate(manifests, start=1))
    if args.workers > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            payloads = list(pool.map(process_manifest, items))
    else:
        payloads = [process_manifest(item) for item in items]

    for payload in payloads:
        project_rows.append(payload["project_row"])
        commit_rows.extend(payload["commit_rows"])
        file_rows.extend(payload["file_rows"])
        mutant_rows.extend(payload["mutant_rows"])

    project_rows.sort(key=lambda r: r["project"])
    commit_rows.sort(key=lambda r: (r["project"], r["committer_date"], r["sha"]))
    file_rows.sort(key=lambda r: (r["project"], r["sha"], r["file"]))
    mutant_rows.sort(key=lambda r: (r["project"], r["sha"], r["file"], int(r["line"]), r["arm"], r["mutant_id"]))

    write_csv(os.path.join(args.data_dir, "projects.csv"), PROJECT_FIELDS, project_rows)
    write_csv(os.path.join(args.data_dir, "commits.csv"), COMMIT_FIELDS, commit_rows)
    write_csv(os.path.join(args.data_dir, "files.csv"), FILE_FIELDS, file_rows)
    write_csv(os.path.join(args.data_dir, "mutants.csv"), MUTANT_FIELDS, mutant_rows)

    elig = sum(1 for r in commit_rows if r["status"] == "eligible")
    sys.stderr.write(
        f"DONE: {len(project_rows)} projects, {len(commit_rows)} selected commits, {elig} eligible commits\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
