#!/usr/bin/env python3
"""Measure 180-day dead-code lifecycle and dependency hygiene on Study 03 held-out repos.

See studies/03-dead-code-lifecycle-replication/PREREGISTRATION.md for the exact protocol.

Usage:
  python3 studies/03-dead-code-lifecycle-replication/scripts/measure.py --work-dir work/study03
  python3 studies/03-dead-code-lifecycle-replication/scripts/measure.py --work-dir work/study03 --repos kaneo
"""

import argparse
import csv
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from collections import deque

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
STUDY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUDY_META_PATH = os.path.join(STUDY_DIR, "study.json")
CORPUS_PATH = os.path.join(REPO_ROOT, "ledger", "corpus.json")
DATA_DIR = os.path.join(STUDY_DIR, "data")

CONFIRMATORY_RULES = ("unused-export", "unused-type", "unused-file", "unused-dependency")
Q3_RULES = ("unused-dependency", "unused-dev-dependency")
DAYS_180 = 180 * 86400
INSTALL_TIMEOUT = 360
FALLOW_TIMEOUT = 360
PINNED_FALLOW_VERSION = "4.0.1"


def sh(args, cwd=None, env=None, ok=(0,), timeout=300):
    r = subprocess.run(
        args,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if r.returncode not in ok:
        raise RuntimeError(f"{args[:4]} exited {r.returncode}: {r.stderr[-400:]}")
    return r.stdout


def resolve_bin(name):
    """Resolve binary path, bypassing mise shims so repo mise.toml/.nvmrc never override tools."""
    if os.path.isabs(name) and os.path.isfile(name):
        return name
    if shutil.which("mise"):
        r = subprocess.run(["mise", "which", name], capture_output=True, text=True)
        cand = r.stdout.strip()
        if r.returncode == 0 and cand and os.path.isfile(cand) and "/shims/" not in cand:
            return cand
    # Search PATH skipping mise shims
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or "/mise/shims" in d:
            continue
        cand = os.path.join(d, name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    if name == "bun":
        home_bun = os.path.expanduser("~/.bun/bin/bun")
        if os.path.isfile(home_bun) and os.access(home_bun, os.X_OK):
            return home_bun
    return shutil.which(name) or name


def fallow_version(fallow_bin):
    first = sh([fallow_bin, "--version"]).strip().splitlines()[0]
    return first.split()[1] if first.startswith("fallow ") and len(first.split()) >= 2 else first


def run_fallow_dead_code(fallow_bin, expected_ver, cwd):
    env = dict(os.environ)
    env["FALLOW_TELEMETRY"] = "off"
    env["FALLOW_TELEMETRY_DISABLED"] = "1"
    env["DO_NOT_TRACK"] = "1"
    out = sh(
        [fallow_bin, "dead-code", "--format", "json", "--quiet", "--no-cache"],
        cwd=cwd,
        env=env,
        ok=(0, 1),
        timeout=FALLOW_TIMEOUT,
    )
    report = json.loads(out)
    got_ver = report.get("version")
    if got_ver != expected_ver:
        raise RuntimeError(f"fallow version mismatch in {cwd}: expected {expected_ver}, got {got_ver}")
    if report.get("protocol_version") != 1:
        raise RuntimeError(
            f"unexpected fallow protocol_version in {cwd}: {report.get('protocol_version')!r}"
        )
    return report


def extract_findings(report, allowed_rules):
    seen = set()
    rows = []
    for f in report.get("findings", []):
        rule = f.get("rule")
        if rule not in allowed_rules:
            continue
        details = f.get("details") or {}
        loc = f.get("location") or {}
        path = details.get("path") or loc.get("path") or ""
        if rule in ("unused-export", "unused-type"):
            symbol = details.get("export_name") or ""
        elif rule in ("unused-dependency", "unused-dev-dependency"):
            symbol = details.get("package_name") or ""
        else:
            symbol = ""
        key = (rule, path, symbol)
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "rule": rule,
                "path": path,
                "symbol": symbol,
                "finding_id": f.get("finding_id", ""),
                "line": loc.get("line") or details.get("line") or "",
                "is_re_export": bool(details.get("is_re_export", False)),
            }
        )
    return rows


def detect_installer(wt):
    if os.path.isfile(os.path.join(wt, "pnpm-lock.yaml")):
        return "pnpm-lock.yaml", ["pnpm", "install", "--frozen-lockfile", "--ignore-scripts"]
    if os.path.isfile(os.path.join(wt, "package-lock.json")):
        return "package-lock.json", ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
    if os.path.isfile(os.path.join(wt, "yarn.lock")):
        if os.path.isfile(os.path.join(wt, ".yarnrc.yml")):
            if os.path.isfile(resolve_bin("corepack")):
                return "yarn.lock", ["corepack", "yarn", "install", "--immutable", "--mode=skip-build"]
            return "yarn.lock", ["yarn", "install", "--immutable", "--mode=skip-build"]
        return "yarn.lock", ["yarn", "install", "--frozen-lockfile", "--ignore-scripts"]
    if os.path.isfile(os.path.join(wt, "bun.lock")) or os.path.isfile(os.path.join(wt, "bun.lockb")):
        lf = "bun.lock" if os.path.isfile(os.path.join(wt, "bun.lock")) else "bun.lockb"
        return lf, ["bun", "install", "--frozen-lockfile", "--ignore-scripts"]
    return None, None


def sanitize_note(msg, work_dir):
    out = msg.replace(work_dir, "<work_dir>")
    home = os.path.expanduser("~")
    if home and home != "~":
        out = out.replace(home, "<home>")
    return out


def try_install(wt, work_dir):
    lockfile, cmd = detect_installer(wt)
    if not cmd:
        return True, "no_lockfile"
    real_bin = resolve_bin(cmd[0])
    if not os.path.isfile(real_bin):
        return False, f"missing_bin:{cmd[0]}"
    full_cmd = [real_bin, *cmd[1:]]
    env = dict(os.environ)
    env["COREPACK_ENABLE_DOWNLOAD_PROMPT"] = "0"
    env["CI"] = "true"
    try:
        subprocess.run(
            full_cmd,
            cwd=wt,
            env=env,
            capture_output=True,
            text=True,
            timeout=INSTALL_TIMEOUT,
            check=True,
        )
        return True, lockfile
    except subprocess.TimeoutExpired:
        return False, f"timeout:{cmd[0]}"
    except subprocess.CalledProcessError as e:
        lines = (e.stderr or e.stdout or "").strip().splitlines()
        msg = lines[-1][:160] if lines else f"exit_{e.returncode}"
        return False, sanitize_note(f"{cmd[0]}_failed:{msg}", work_dir)


def clean_node_modules(wt):
    sh(["git", "clean", "-q", "-fdx"], cwd=wt)


def get_renames(repo_dir, t0, t1, unlimited=False):
    cmd = ["git", "diff", "--name-status", "--find-renames", "-M"]
    if unlimited:
        cmd.append("-l0")
    cmd.extend([t0, t1])
    r = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd[:5]} exited {r.returncode}: {r.stderr[-400:]}")
    if r.stderr.strip():
        sys.stderr.write(f"git diff rename warning ({os.path.basename(repo_dir)}): {r.stderr.strip()}\n")
    renames = {}
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0].startswith("R"):
            renames[parts[1]] = parts[2]
    return renames


def export_exists_in_text(text, symbol):
    if not symbol:
        return False
    if symbol == "default":
        return bool(
            re.search(r"\bexport\s+default\b", text)
            or re.search(r"\bas\s+default\b", text)
            or re.search(r"\bmodule\.exports\s*=", text)
        )
    esc = re.escape(symbol)
    patterns = [
        rf"\bexport\s+(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?(?:function\*?|const|let|var|class|type|interface|enum|namespace)\s+{esc}\b",
        rf"\bexport\s+(?:type\s+)?\{{[^}}]*\b{esc}\b[^}}]*\}}",
        rf"\bexport\s+\*\s+as\s+{esc}\b",
        rf"\bexport\s+(?:const|let|var)\s*[\{{\[][^\n=\}}\]]*\b{esc}\b",
        rf"\b(?:module\.)?exports\.{esc}\s*=",
    ]
    return any(re.search(p, text, re.MULTILINE) for p in patterns)


def dep_exists_in_pkg(wt, pkg_rel_path, package_name, section="dependencies"):
    full = os.path.join(wt, pkg_rel_path)
    if not os.path.isfile(full):
        return False
    try:
        with open(full, encoding="utf-8") as fh:
            pkg = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return False
    return package_name in (pkg.get(section) or {})


def find_external_reference(wt, rule, rel_path, symbol):
    if rule == "unused-file":
        stem = os.path.basename(rel_path)
        stem_no_ext = stem.rsplit(".", 1)[0]
        if stem_no_ext == "index":
            needle = os.path.basename(os.path.dirname(rel_path))
        else:
            needle = stem_no_ext
    else:
        needle = symbol
    if not needle or needle == "default":
        needle = os.path.basename(rel_path).rsplit(".", 1)[0]
    if not needle:
        return ""
    try:
        r = subprocess.run(
            [
                "git",
                "grep",
                "-n",
                "-F",
                "--",
                needle,
                ":(exclude)pnpm-lock.yaml",
                ":(exclude)package-lock.json",
                ":(exclude)yarn.lock",
                ":(exclude)bun.lock",
                f":(exclude){rel_path}",
            ],
            cwd=wt,
            capture_output=True,
            text=True,
            timeout=15,
        )
        for line in r.stdout.splitlines():
            if line.strip():
                return line.replace("\u2014", "-")[:220]
    except Exception:
        return ""
    return ""


def normalize_pkg_dir(pkg_json_rel):
    d = os.path.dirname(pkg_json_rel).replace("\\", "/")
    return "." if d in ("", ".") else d


def strip_jsonc(text):
    """Strip // and /* */ comments and trailing commas from JSONC (e.g. bun.lock)."""
    out = []
    i = 0
    n = len(text)
    in_str = False
    esc = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
        else:
            if ch == '"':
                in_str = True
                out.append(ch)
                i += 1
            elif ch == "/" and i + 1 < n and text[i + 1] == "/":
                i += 2
                while i < n and text[i] != "\n":
                    i += 1
            elif ch == "/" and i + 1 < n and text[i + 1] == "*":
                i += 2
                while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                    i += 1
                i += 2
            else:
                out.append(ch)
                i += 1
    no_comments = "".join(out)
    # Remove trailing commas outside strings
    res = []
    in_str = False
    esc = False
    n = len(no_comments)
    i = 0
    while i < n:
        ch = no_comments[i]
        if in_str:
            res.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
        else:
            if ch == '"':
                in_str = True
                res.append(ch)
                i += 1
            elif ch == ",":
                j = i + 1
                while j < n and no_comments[j] in " \t\r\n":
                    j += 1
                if j < n and no_comments[j] in "}]":
                    i += 1
                    continue
                res.append(ch)
                i += 1
            else:
                res.append(ch)
                i += 1
    return "".join(res)


def split_bun_pkg_segments(key):
    """Split a bun.lock package key like '@scope/a/b/@s/c' into ['@scope/a', 'b', '@s/c']."""
    parts = key.split("/")
    segs = []
    i = 0
    while i < len(parts):
        if parts[i].startswith("@") and i + 1 < len(parts):
            segs.append(f"{parts[i]}/{parts[i + 1]}")
            i += 2
        else:
            segs.append(parts[i])
            i += 1
    return segs


def parse_bun_lock(path):
    """Parse bun.lock (JSONC) workspaces and packages graph.

    Returns (importers_map, graph) where:
      importers_map: {importer_dir: {pkg_name: pkg_id}}
      graph: {pkg_id: {"name": name, "ver": ver, "deps": [child_pkg_ids], "bun_keys": [keys]}}
    """
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
        data = json.loads(strip_jsonc(raw))
    except (OSError, json.JSONDecodeError):
        return {}, {}

    packages = data.get("packages") or {}
    workspaces = data.get("workspaces") or {}

    key_to_id = {}
    graph = {}
    for key, val in packages.items():
        if not isinstance(val, list) or not val:
            continue
        ident = str(val[0])
        if "@" not in ident[1:]:
            continue
        idx = ident.rfind("@")
        name = ident[:idx]
        ver = ident[idx + 1 :]
        if not name or not ver or ver.startswith("workspace:") or ver.startswith("link:"):
            continue
        pid = f"{name}@{ver}"
        key_to_id[key] = pid
        if pid not in graph:
            graph[pid] = {"name": name, "ver": ver, "deps": [], "bun_keys": []}
        if key not in graph[pid]["bun_keys"]:
            graph[pid]["bun_keys"].append(key)

    def resolve_from_key(base_key, dep_name):
        segs = split_bun_pkg_segments(base_key) if base_key else []
        for i in range(len(segs), -1, -1):
            cand = "/".join(segs[:i] + [dep_name])
            if cand in key_to_id:
                return key_to_id[cand]
        return None

    for key, val in packages.items():
        if key not in key_to_id or not isinstance(val, list) or len(val) < 3:
            continue
        pid = key_to_id[key]
        meta = val[2] if isinstance(val[2], dict) else {}
        dep_names = list((meta.get("dependencies") or {}).keys()) + list(
            (meta.get("optionalDependencies") or {}).keys()
        )
        for d in dep_names:
            child = resolve_from_key(key, d)
            if child and child not in graph[pid]["deps"]:
                graph[pid]["deps"].append(child)

    importers = {}
    for ws_key, ws_meta in workspaces.items():
        if not isinstance(ws_meta, dict):
            continue
        imp = "." if ws_key in ("", ".") else ws_key.rstrip("/")
        ws_name = ws_meta.get("name") or ""
        imp_deps = {}
        for sec in ("dependencies", "devDependencies", "optionalDependencies"):
            for dep_name, spec in (ws_meta.get(sec) or {}).items():
                if isinstance(spec, str) and (spec.startswith("workspace:") or spec.startswith("link:")):
                    continue
                resolved = (
                    (key_to_id.get(f"{ws_name}/{dep_name}") if ws_name else None)
                    or (key_to_id.get(f"{ws_key}/{dep_name}") if ws_key else None)
                    or key_to_id.get(dep_name)
                )
                if resolved:
                    imp_deps[dep_name] = resolved
        importers[imp] = imp_deps
    return importers, graph


def parse_yarn_lock(path, lock_root):
    """Parse Yarn Berry (YAML) or Yarn Classic v1 yarn.lock with workspace package.json importers."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return {}, {}

    def strip_quotes(s):
        s = s.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
            return s[1:-1]
        return s

    def split_descriptor_header(header):
        # Yarn Berry quotes the entire comma-separated list as one YAML scalar:
        #   "pkg@npm:^1.0.0, pkg@npm:^2.0.0"
        # Yarn Classic quotes each descriptor individually:
        #   "pkg@^1.0.0", "pkg@^2.0.0"
        h = header.strip()
        if len(h) >= 2 and h[0] == h[-1] and h[0] in ('"', "'"):
            # Unwrap outer quote only if it closes at the very end (not two separate quoted items)
            q = h[0]
            closed_early = False
            esc = False
            for idx in range(1, len(h) - 1):
                c = h[idx]
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == q:
                    closed_early = True
                    break
            if not closed_early:
                h = h[1:-1]
        items = []
        buf = []
        in_q = None
        for ch in h:
            if in_q:
                if ch == in_q:
                    in_q = None
                buf.append(ch)
            elif ch in ('"', "'"):
                in_q = ch
                buf.append(ch)
            elif ch == ",":
                items.append(strip_quotes("".join(buf)))
                buf = []
            else:
                buf.append(ch)
        if buf:
            items.append(strip_quotes("".join(buf)))
        return [x for x in items if x]

    def parse_desc(desc):
        # e.g. "@scope/pkg@npm:^1.0.0" or "lodash@^4.17.21"
        if "@" not in desc[1:]:
            return desc, ""
        idx = desc.find("@", 1)
        name = desc[:idx]
        spec = desc[idx + 1 :]
        return name, spec

    entries = []
    cur = None
    in_deps = False
    for line in lines:
        if not line or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if indent == 0:
            if stripped.startswith("__metadata:"):
                cur = None
                in_deps = False
                continue
            if stripped.endswith(":"):
                descs = split_descriptor_header(stripped[:-1])
                cur = {"descs": descs, "version": "", "deps": []}
                entries.append(cur)
                in_deps = False
            continue
        if cur is None:
            continue
        if indent == 2:
            if stripped.startswith("version:") or stripped.startswith("version "):
                if ":" in stripped:
                    cur["version"] = strip_quotes(stripped.split(":", 1)[1])
                else:
                    cur["version"] = strip_quotes(stripped.split(None, 1)[1])
                in_deps = False
            elif stripped in ("dependencies:", "optionalDependencies:"):
                in_deps = True
            else:
                in_deps = False
        elif indent == 4 and in_deps:
            if ":" in stripped:
                dn, dv = stripped.split(":", 1)
            else:
                parts = stripped.split(None, 1)
                if len(parts) != 2:
                    continue
                dn, dv = parts
            cur["deps"].append((strip_quotes(dn), strip_quotes(dv)))

    # Index descriptors -> pid
    desc_to_pid = {}
    name_to_pids = {}
    graph = {}
    for e in entries:
        ver = e["version"]
        if not ver or ver.startswith("0.0.0-use.local"):
            continue
        for desc in e["descs"]:
            name, spec = parse_desc(desc)
            if not name or spec.startswith("workspace:") or spec.startswith("portal:") or spec.startswith("link:"):
                continue
            pid = f"{name}@{ver}"
            desc_to_pid[(name, spec)] = pid
            if spec.startswith("npm:"):
                desc_to_pid[(name, spec[4:])] = pid
            name_to_pids.setdefault(name, set()).add(pid)
            if pid not in graph:
                graph[pid] = {"name": name, "ver": ver, "deps": []}

    def resolve_desc(dep_name, dep_range):
        if dep_range.startswith("workspace:") or dep_range.startswith("link:") or dep_range.startswith("portal:"):
            return None
        for cand in (dep_range, f"npm:{dep_range}", dep_range[4:] if dep_range.startswith("npm:") else dep_range):
            pid = desc_to_pid.get((dep_name, cand))
            if pid:
                return pid
        pids = name_to_pids.get(dep_name)
        if pids and len(pids) == 1:
            return next(iter(pids))
        return None

    for e in entries:
        ver = e["version"]
        if not ver or ver.startswith("0.0.0-use.local"):
            continue
        names = {parse_desc(d)[0] for d in e["descs"] if "@" in d[1:]}
        for name in names:
            pid = f"{name}@{ver}"
            if pid not in graph:
                continue
            for dn, dr in e["deps"]:
                child = resolve_desc(dn, dr)
                if child and child not in graph[pid]["deps"]:
                    graph[pid]["deps"].append(child)

    # Discover workspace package.json importers under lock_root
    importers = {}
    pkg_files = [os.path.join(lock_root, "package.json")]
    root_pkg_path = os.path.join(lock_root, "package.json")
    if os.path.isfile(root_pkg_path):
        try:
            with open(root_pkg_path, encoding="utf-8") as fh:
                root_pkg = json.load(fh)
            ws_cfg = root_pkg.get("workspaces") or []
            if isinstance(ws_cfg, dict):
                ws_cfg = ws_cfg.get("packages") or []
            for pat in ws_cfg:
                if not isinstance(pat, str) or pat.startswith("!"):
                    continue
                for match in glob.glob(os.path.join(lock_root, pat, "package.json")):
                    if "node_modules" not in match.split(os.sep):
                        pkg_files.append(match)
        except (OSError, json.JSONDecodeError):
            pass

    for pf in sorted(set(pkg_files)):
        if not os.path.isfile(pf):
            continue
        try:
            with open(pf, encoding="utf-8") as fh:
                pkg = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        rel = os.path.relpath(pf, lock_root)
        imp = normalize_pkg_dir(rel)
        imp_deps = {}
        for sec in ("dependencies", "devDependencies", "optionalDependencies"):
            for dn, dr in (pkg.get(sec) or {}).items():
                if not isinstance(dr, str):
                    continue
                pid = resolve_desc(dn, dr)
                if pid:
                    imp_deps[dn] = pid
        importers[imp] = imp_deps

    return importers, graph


def parse_package_lock_v2(path):
    """Parse package-lock.json v2/v3 with exact node_modules path resolution."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}, {}
    packages = data.get("packages") or {}

    path_to_id = {}
    graph = {}
    for key, meta in packages.items():
        if not key or "node_modules/" not in key:
            continue
        if meta.get("link"):
            continue
        parts = key.split("node_modules/")
        pkg_name = parts[-1]
        ver = meta.get("version", "")
        if not pkg_name or not ver:
            continue
        pid = f"{pkg_name}@{ver}"
        path_to_id[key] = pid
        if pid not in graph:
            graph[pid] = {"name": pkg_name, "ver": ver, "deps": [], "rel_dirs": []}
        if key not in graph[pid]["rel_dirs"]:
            graph[pid]["rel_dirs"].append(key)

    def resolve_from_base(base_key, dep_name):
        cur = base_key
        while True:
            cand = f"{cur}/node_modules/{dep_name}" if cur else f"node_modules/{dep_name}"
            if cand in path_to_id:
                return path_to_id[cand]
            if not cur:
                return None
            if "/" in cur:
                cur = cur.rsplit("/", 1)[0]
            else:
                cur = ""

    for key, meta in packages.items():
        if key not in path_to_id:
            continue
        pid = path_to_id[key]
        dep_names = list((meta.get("dependencies") or {}).keys()) + list(
            (meta.get("optionalDependencies") or {}).keys()
        )
        for d in dep_names:
            child = resolve_from_base(key, d)
            if child and child not in graph[pid]["deps"]:
                graph[pid]["deps"].append(child)

    importers = {}
    for key, meta in packages.items():
        if "node_modules/" in key:
            continue
        imp = "." if key == "" else key.rstrip("/")
        imp_deps = {}
        for sec in ("dependencies", "devDependencies", "optionalDependencies"):
            for d in (meta.get(sec) or {}).keys():
                resolved = resolve_from_base(key, d)
                if resolved:
                    imp_deps[d] = resolved
        importers[imp] = imp_deps
    return importers, graph


def parse_pnpm_lock(path):
    """Parse pnpm-lock.yaml v6/v9 importers and snapshots/packages accurately."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return {}, {}

    def strip_quotes(s):
        s = s.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
            return s[1:-1]
        return s

    def split_pkg_key(raw):
        k = strip_quotes(raw)
        if k.startswith("/"):
            k = k[1:]
        base = k.split("(", 1)[0]
        if "@" in base[1:]:
            idx = base.rfind("@")
            return base[:idx], base[idx + 1 :]
        if "/" in base:
            parts = base.split("/")
            if base.startswith("@") and len(parts) >= 3:
                return f"{parts[0]}/{parts[1]}", parts[2]
            if len(parts) >= 2:
                return parts[0], parts[1]
        return base, ""

    importers = {}
    graph = {}
    section = None
    cur_importer = None
    cur_imp_sec = None
    cur_imp_dep = None
    cur_pkg_id = None
    in_deps = False

    for line in lines:
        if not line or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if indent == 0:
            if stripped.startswith("importers:"):
                section = "importers"
            elif stripped.startswith("snapshots:"):
                section = "snapshots"
            elif stripped.startswith("packages:"):
                section = "packages"
            else:
                section = None
            cur_importer = None
            cur_imp_sec = None
            cur_imp_dep = None
            cur_pkg_id = None
            in_deps = False
            continue

        if section == "importers":
            if indent == 2 and stripped.endswith(":"):
                cur_importer = strip_quotes(stripped[:-1])
                importers.setdefault(cur_importer, {})
                cur_imp_sec = None
                cur_imp_dep = None
            elif indent == 4 and cur_importer is not None and stripped.endswith(":"):
                sec_name = strip_quotes(stripped[:-1])
                cur_imp_sec = (
                    sec_name
                    if sec_name in ("dependencies", "devDependencies", "optionalDependencies")
                    else None
                )
                cur_imp_dep = None
            elif indent == 6 and cur_importer is not None and cur_imp_sec is not None:
                if stripped.endswith(":"):
                    cur_imp_dep = strip_quotes(stripped[:-1])
                elif ":" in stripped:
                    dep_name, dep_val = stripped.split(":", 1)
                    dep_name = strip_quotes(dep_name)
                    ver = strip_quotes(dep_val).split("(", 1)[0]
                    if ver and not ver.startswith("link:") and not ver.startswith("workspace:"):
                        importers[cur_importer][dep_name] = f"{dep_name}@{ver}"
                    cur_imp_dep = None
            elif indent == 8 and cur_importer is not None and cur_imp_dep is not None:
                if stripped.startswith("version:"):
                    ver = strip_quotes(stripped.split(":", 1)[1]).split("(", 1)[0]
                    if ver and not ver.startswith("link:") and not ver.startswith("workspace:"):
                        if "@" in ver[1:]:
                            n, v = split_pkg_key(ver)
                            importers[cur_importer][cur_imp_dep] = f"{n}@{v}"
                        else:
                            importers[cur_importer][cur_imp_dep] = f"{cur_imp_dep}@{ver}"

        elif section in ("snapshots", "packages"):
            if indent == 2 and stripped.endswith(":"):
                raw_key = strip_quotes(stripped[:-1])
                name, ver = split_pkg_key(raw_key)
                if not name or not ver:
                    cur_pkg_id = None
                    in_deps = False
                    continue
                cur_pkg_id = f"{name}@{ver}"
                if cur_pkg_id not in graph:
                    graph[cur_pkg_id] = {"name": name, "ver": ver, "deps": [], "pnpm_keys": []}
                if raw_key not in graph[cur_pkg_id]["pnpm_keys"]:
                    graph[cur_pkg_id]["pnpm_keys"].append(raw_key)
                in_deps = False
            elif indent == 4 and cur_pkg_id:
                in_deps = stripped in ("dependencies:", "optionalDependencies:")
            elif indent == 6 and cur_pkg_id and in_deps and ":" in stripped:
                dep_name, dep_val = stripped.split(":", 1)
                dep_name = strip_quotes(dep_name)
                dep_ver = strip_quotes(dep_val).split("(", 1)[0]
                if not dep_name or not dep_ver or dep_ver.startswith("link:"):
                    continue
                if "@" in dep_ver[1:]:
                    cn, cv = split_pkg_key(dep_ver)
                    child_id = f"{cn}@{cv}"
                else:
                    child_id = f"{dep_name}@{dep_ver}"
                if child_id not in graph[cur_pkg_id]["deps"]:
                    graph[cur_pkg_id]["deps"].append(child_id)

    return importers, graph


def dir_size_bytes(path):
    total = 0
    if not os.path.isdir(path):
        return 0
    for root, dirs, files in os.walk(path):
        # Do not double-count nested node_modules inside a hoisted package directory
        dirs[:] = [d for d in dirs if d != "node_modules"]
        for f in files:
            fp = os.path.join(root, f)
            try:
                if not os.path.islink(fp):
                    total += os.path.getsize(fp)
            except OSError:
                pass
    return total


def reachable_nodes(graph, starts):
    vis = set()
    q = deque(starts)
    while q:
        cur = q.popleft()
        if cur in vis:
            continue
        vis.add(cur)
        entry = graph.get(cur)
        if not entry:
            continue
        for nxt in entry["deps"]:
            if nxt not in vis:
                q.append(nxt)
    return vis


def build_bun_store_index(lock_root):
    """Map 'name@ver' -> unique real directory paths inside node_modules/.bun."""
    store = os.path.join(lock_root, "node_modules", ".bun")
    index = {}
    if not os.path.isdir(store):
        return index
    try:
        entries = os.listdir(store)
    except OSError:
        return index
    for entry in entries:
        if entry.startswith(".") or entry == "node_modules":
            continue
        # bun store dir format: @scope+pkg@ver[+hash] or pkg@ver[+hash]
        if "@" not in entry[1:]:
            continue
        idx = entry.rfind("@")
        raw_name = entry[:idx]
        ver = entry[idx + 1 :].split("+", 1)[0]
        pkg_name = raw_name.replace("+", "/", 1) if raw_name.startswith("@") else raw_name
        pkg_dir = os.path.join(store, entry, "node_modules", pkg_name)
        if os.path.isdir(pkg_dir):
            pid = f"{pkg_name}@{ver}"
            index.setdefault(pid, []).append(os.path.realpath(pkg_dir))
    return index


def is_workspace_dep(wt, pkg_rel_path, pkg_name):
    """Return True if pkg_name is declared as workspace:/link:/file: or symlinks inside wt."""
    full = os.path.join(wt, pkg_rel_path)
    try:
        with open(full, encoding="utf-8") as fh:
            pkg = json.load(fh)
        for sec in ("dependencies", "devDependencies", "optionalDependencies"):
            spec = (pkg.get(sec) or {}).get(pkg_name)
            if isinstance(spec, str) and spec.startswith(("workspace:", "link:", "file:")):
                return True
    except (OSError, json.JSONDecodeError):
        pass
    wt_real = os.path.realpath(wt)
    pkg_dir = os.path.dirname(full)
    for cand in (
        os.path.join(pkg_dir, "node_modules", pkg_name),
        os.path.join(wt, "node_modules", pkg_name),
    ):
        if os.path.islink(cand):
            target = os.path.realpath(cand)
            if target.startswith(wt_real + os.sep) and (os.sep + "node_modules" + os.sep) not in target:
                return True
    return False


def build_pnpm_store_index(lock_root):
    """Map 'name@ver' -> unique real directory paths inside node_modules/.pnpm."""
    store = os.path.join(lock_root, "node_modules", ".pnpm")
    index = {}
    if not os.path.isdir(store):
        return index
    try:
        entries = os.listdir(store)
    except OSError:
        return index
    for entry in entries:
        if entry.startswith(".") or entry == "node_modules":
            continue
        base = entry.split("_", 1)[0]
        if "@" not in base[1:]:
            continue
        idx = base.rfind("@")
        raw_name = base[:idx]
        ver = base[idx + 1 :]
        pkg_name = raw_name.replace("+", "/", 1) if raw_name.startswith("@") else raw_name
        pkg_dir = os.path.join(store, entry, "node_modules", pkg_name)
        if os.path.isdir(pkg_dir):
            pid = f"{pkg_name}@{ver}"
            index.setdefault(pid, []).append(os.path.realpath(pkg_dir))
    return index


def build_flat_node_modules_index(lock_root, importers):
    """Index installed packages in flat/nested node_modules (for Yarn / Bun / npm fallback)."""
    index = {}
    roots = [os.path.join(lock_root, "node_modules")]
    for imp in importers:
        if imp and imp != ".":
            cand = os.path.join(lock_root, imp, "node_modules")
            if os.path.isdir(cand):
                roots.append(cand)

    def scan_nm(nm_dir, depth=0):
        if not os.path.isdir(nm_dir) or depth > 3:
            return
        try:
            items = os.listdir(nm_dir)
        except OSError:
            return
        for item in items:
            if item.startswith("."):
                continue
            full = os.path.join(nm_dir, item)
            if not os.path.isdir(full) or os.path.islink(full):
                continue
            if item.startswith("@"):
                try:
                    sub_items = os.listdir(full)
                except OSError:
                    continue
                for sub in sub_items:
                    pkg_dir = os.path.join(full, sub)
                    if not os.path.isdir(pkg_dir) or os.path.islink(pkg_dir):
                        continue
                    record_pkg(pkg_dir, f"{item}/{sub}", depth)
            else:
                record_pkg(full, item, depth)

    def record_pkg(pkg_dir, expected_name, depth):
        pjson = os.path.join(pkg_dir, "package.json")
        if os.path.isfile(pjson):
            try:
                with open(pjson, encoding="utf-8") as fh:
                    meta = json.load(fh)
                name = meta.get("name") or expected_name
                ver = meta.get("version") or ""
                if name and ver:
                    pid = f"{name}@{ver}"
                    real = os.path.realpath(pkg_dir)
                    paths = index.setdefault(pid, [])
                    if real not in paths:
                        paths.append(real)
            except (OSError, json.JSONDecodeError):
                pass
        nested = os.path.join(pkg_dir, "node_modules")
        if os.path.isdir(nested):
            scan_nm(nested, depth + 1)

    for r in roots:
        scan_nm(r, 0)
    return index


def find_nearest_lockfile(wt, pkg_rel_path):
    cur = os.path.dirname(os.path.join(wt, pkg_rel_path))
    wt_real = os.path.realpath(wt)
    while True:
        for lf, kind in (
            ("pnpm-lock.yaml", "pnpm"),
            ("package-lock.json", "npm"),
            ("yarn.lock", "yarn"),
            ("bun.lock", "bun"),
        ):
            cand = os.path.join(cur, lf)
            if os.path.isfile(cand):
                return cur, kind, cand
        if os.path.realpath(cur) == wt_real or cur == os.path.dirname(cur):
            return wt, "none", None
        cur = os.path.dirname(cur)


def resolve_pkg_version_from_node_modules(wt, pkg_rel_path, pkg_name):
    pkg_dir = os.path.dirname(os.path.join(wt, pkg_rel_path))
    candidates = [
        os.path.join(pkg_dir, "node_modules", pkg_name, "package.json"),
        os.path.join(wt, "node_modules", pkg_name, "package.json"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            try:
                with open(c, encoding="utf-8") as fh:
                    return json.load(fh).get("version", "")
            except (OSError, json.JSONDecodeError):
                pass
    return ""


def osv_post(url, payload):
    last_err = None
    for _attempt in range(2):
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "fallow-rs-evals/03"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
    raise RuntimeError(f"OSV batch query failed after 2 attempts: {last_err}")


def osv_get_vuln_severity(vuln_id):
    last_err = None
    for _attempt in range(2):
        req = urllib.request.Request(
            f"https://api.osv.dev/v1/vulns/{vuln_id}",
            headers={"User-Agent": "fallow-rs-evals/03"},
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            db_sev = (data.get("database_specific") or {}).get("severity")
            if db_sev:
                return str(db_sev).upper()
            for s in data.get("severity") or []:
                if s.get("score"):
                    return f"{s.get('type', 'CVSS')}:{s['score']}"
            return "UNSPECIFIED"
        except Exception as e:
            last_err = e
    raise RuntimeError(f"OSV severity fetch failed for {vuln_id} after 2 attempts: {last_err}")


def query_osv_batch(pkg_versions):
    """Query OSV.dev batch API for unique (name, version) pairs. Fails loudly on error or truncation."""
    unique = sorted({(n, v) for n, v in pkg_versions if n and v})
    results = {}
    if not unique:
        return results, {}
    chunk_size = 500
    all_vuln_ids = set()
    for i in range(0, len(unique), chunk_size):
        chunk = unique[i : i + chunk_size]
        pending = [
            (n, v, {"package": {"name": n, "ecosystem": "npm"}, "version": v})
            for n, v in chunk
        ]
        while pending:
            payload = {"queries": [q for _, _, q in pending]}
            body = osv_post("https://api.osv.dev/v1/querybatch", payload)
            res_list = body.get("results")
            if not isinstance(res_list, list) or len(res_list) != len(pending):
                raise RuntimeError(
                    f"OSV batch response length mismatch: expected {len(pending)}, got {len(res_list) if isinstance(res_list, list) else type(res_list).__name__}"
                )
            next_pending = []
            for (n, v, q), res in zip(pending, res_list):
                vulns = {x.get("id", "") for x in res.get("vulns", []) if x.get("id")}
                existing = set(results.get((n, v), []))
                merged = sorted(existing | vulns)
                results[(n, v)] = merged
                all_vuln_ids.update(vulns)
                if res.get("next_page_token"):
                    next_q = dict(q)
                    next_q["page_token"] = res["next_page_token"]
                    next_pending.append((n, v, next_q))
            pending = next_pending
    severities = {vid: osv_get_vuln_severity(vid) for vid in sorted(all_vuln_ids)}
    return results, severities


def measure_q3_deps(wt, project_name, install_mode, q3_findings, skip_osv=False):
    """Compute importer-accurate exclusive transitive packages, disk sizes, and OSV exposure at T1."""
    if not q3_findings:
        return [], {}

    by_lock = {}
    for f in q3_findings:
        lock_root, lock_kind, lock_path = find_nearest_lockfile(wt, f["path"])
        by_lock.setdefault((lock_root, lock_kind, lock_path), []).append(f)

    rows = []
    all_osv_pairs = []
    pkg_disk_sizes = {}

    for (lock_root, lock_kind, lock_path), findings in by_lock.items():
        pnpm_store = {}
        bun_store = {}
        flat_index = {}
        lock_installed = install_mode == "installed" and os.path.isdir(
            os.path.join(lock_root, "node_modules")
        )
        if lock_kind == "pnpm":
            importers, graph = parse_pnpm_lock(lock_path)
            if lock_installed:
                pnpm_store = build_pnpm_store_index(lock_root)
                flat_index = build_flat_node_modules_index(lock_root, importers)
        elif lock_kind == "npm":
            importers, graph = parse_package_lock_v2(lock_path)
        elif lock_kind == "yarn":
            importers, graph = parse_yarn_lock(lock_path, lock_root)
            if lock_installed:
                flat_index = build_flat_node_modules_index(lock_root, importers)
        elif lock_kind == "bun":
            importers, graph = parse_bun_lock(lock_path)
            if lock_installed:
                bun_store = build_bun_store_index(lock_root)
                flat_index = build_flat_node_modules_index(lock_root, importers)
        else:
            importers, graph = {}, {}

        unused_by_imp = {}
        for f in findings:
            rel_to_lock = os.path.relpath(os.path.join(wt, f["path"]), lock_root)
            imp = normalize_pkg_dir(rel_to_lock)
            unused_by_imp.setdefault(imp, set()).add(f["symbol"])

        used_starts = set()
        for imp, dep_map in importers.items():
            unused_here = unused_by_imp.get(imp, set())
            for dep_name, pid in dep_map.items():
                if dep_name not in unused_here:
                    used_starts.add(pid)

        used_reach = reachable_nodes(graph, used_starts) if graph else set()

        def measure_pid_disk(pid):
            if pid in pkg_disk_sizes:
                return pkg_disk_sizes[pid]
            if not lock_installed:
                return None
            total_b = 0
            seen_dirs = set()
            if lock_kind == "pnpm":
                dirs = pnpm_store.get(pid, [])[:1] or flat_index.get(pid, [])[:1]
                for d in dirs:
                    if d not in seen_dirs:
                        seen_dirs.add(d)
                        total_b += dir_size_bytes(d)
            elif lock_kind == "npm" and pid in graph:
                for rel_d in graph[pid]["rel_dirs"]:
                    full_d = os.path.join(lock_root, rel_d)
                    if os.path.isdir(full_d):
                        real = os.path.realpath(full_d)
                        if real not in seen_dirs:
                            seen_dirs.add(real)
                            total_b += dir_size_bytes(real)
            elif lock_kind == "bun":
                dirs = bun_store.get(pid, [])[:1] or flat_index.get(pid, [])[:1]
                for d in dirs:
                    if d not in seen_dirs:
                        seen_dirs.add(d)
                        total_b += dir_size_bytes(d)
            elif lock_kind == "yarn":
                for d in flat_index.get(pid, [])[:1]:
                    if d not in seen_dirs:
                        seen_dirs.add(d)
                        total_b += dir_size_bytes(d)
            pkg_disk_sizes[pid] = total_b
            return total_b

        for f in findings:
            pkg = f["symbol"]
            rel_to_lock = os.path.relpath(os.path.join(wt, f["path"]), lock_root)
            imp = normalize_pkg_dir(rel_to_lock)
            if is_workspace_dep(wt, f["path"], pkg):
                rows.append(
                    {
                        "project": project_name,
                        "rule": f["rule"],
                        "path": f["path"],
                        "package_name": pkg,
                        "resolved_version": "workspace",
                        "lock_kind": lock_kind,
                        "install_mode": install_mode,
                        "direct_exclusive": 0,
                        "exclusive_packages_count": 0,
                        "exclusive_disk_bytes": 0 if lock_installed else "",
                        "exclusive_pkg_ids": "",
                        "_excl_pairs": [],
                    }
                )
                continue
            pid = (importers.get(imp) or {}).get(pkg)
            if pid and "@" in pid[1:]:
                ver = pid.rsplit("@", 1)[1]
            else:
                ver = resolve_pkg_version_from_node_modules(wt, f["path"], pkg)
                pid = f"{pkg}@{ver}" if ver else ""

            if graph and pid and pid in graph:
                reach = reachable_nodes(graph, [pid])
                excl_ids = sorted(reach - used_reach)
            elif graph and pid:
                excl_ids = [] if pid in used_reach else [pid]
            else:
                excl_ids = []

            excl_pairs = []
            for eid in excl_ids:
                if eid in graph:
                    excl_pairs.append((graph[eid]["name"], graph[eid]["ver"]))
                elif "@" in eid[1:]:
                    idx = eid.rfind("@")
                    excl_pairs.append((eid[:idx], eid[idx + 1 :]))

            direct_exclusive = int(bool(pid and pid in excl_ids))
            if ver:
                all_osv_pairs.append((pkg, ver))
            all_osv_pairs.extend(excl_pairs)

            disk_bytes = ""
            if lock_installed:
                disk_bytes = sum(measure_pid_disk(eid) or 0 for eid in excl_ids)

            rows.append(
                {
                    "project": project_name,
                    "rule": f["rule"],
                    "path": f["path"],
                    "package_name": pkg,
                    "resolved_version": ver,
                    "lock_kind": lock_kind,
                    "install_mode": install_mode,
                    "direct_exclusive": direct_exclusive,
                    "exclusive_packages_count": len(excl_ids),
                    "exclusive_disk_bytes": disk_bytes,
                    "exclusive_pkg_ids": ";".join(excl_ids),
                    "_excl_pairs": excl_pairs,
                }
            )

    if skip_osv:
        osv_map, severities = {}, {}
    else:
        osv_map, severities = query_osv_batch(all_osv_pairs)
    for row in rows:
        pkg, ver = row["package_name"], row["resolved_version"]
        direct_vulns = osv_map.get((pkg, ver), []) if ver else []
        excl_details = []
        excl_vuln_ids = set()
        for en, ev in row["_excl_pairs"]:
            for vid in osv_map.get((en, ev), []):
                excl_vuln_ids.add(vid)
                excl_details.append(f"{en}@{ev}:{vid}({severities.get(vid, 'UNKNOWN')})")
        row["direct_osv_count"] = len(direct_vulns)
        row["direct_osv_ids"] = ";".join(
            f"{vid}({severities.get(vid, 'UNKNOWN')})" for vid in direct_vulns
        )
        row["exclusive_osv_count"] = len(excl_vuln_ids)
        row["exclusive_osv_details"] = ";".join(sorted(set(excl_details)))
        del row["_excl_pairs"]
    return rows, pkg_disk_sizes


def ensure_repo(work_dir, name, url, t1_sha):
    repo_dir = os.path.join(work_dir, "repos", name)
    if not os.path.isdir(repo_dir):
        os.makedirs(os.path.dirname(repo_dir), exist_ok=True)
        sh(
            ["git", "clone", "-q", "--filter=blob:none", "--no-checkout", url, repo_dir],
            timeout=600,
        )
    r = subprocess.run(
        ["git", "cat-file", "-e", f"{t1_sha}^{{commit}}"], cwd=repo_dir, capture_output=True
    )
    if r.returncode != 0:
        sh(["git", "fetch", "-q", "origin", t1_sha], cwd=repo_dir, timeout=600)
    return repo_dir


def prepare_worktree(repo_dir, wt, sha, reuse_worktrees):
    if reuse_worktrees and os.path.isdir(wt):
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=wt, capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip() == sha:
            return True
    if os.path.isdir(wt):
        sh(["git", "worktree", "remove", "--force", wt], cwd=repo_dir)
    os.makedirs(os.path.dirname(wt), exist_ok=True)
    sh(["git", "worktree", "add", "-q", "--detach", wt, sha], cwd=repo_dir, timeout=600)
    return False


def measure_project(
    work_dir, fallow_bin, expected_ver, name, entry, reuse_worktrees=False, skip_osv=False
):
    t1_sha = entry["commit"]
    source_url = entry["source"]
    clone_url = source_url if source_url.endswith(".git") or os.path.isdir(source_url) else source_url + ".git"
    repo_dir = ensure_repo(work_dir, name, clone_url, t1_sha)
    t1_epoch = int(sh(["git", "show", "-s", "--format=%ct", t1_sha], cwd=repo_dir).strip())
    cutoff = t1_epoch - DAYS_180
    t0_sha = sh(
        ["git", "rev-list", "--first-parent", "-n", "1", f"--before={cutoff}", t1_sha],
        cwd=repo_dir,
    ).strip()
    if not t0_sha:
        return (
            {
                "project": name,
                "repo": entry["source"],
                "t0_sha": "",
                "t1_sha": t1_sha,
                "t0_epoch": "",
                "t1_epoch": t1_epoch,
                "days_between": "",
                "install_mode": "excluded_no_t0",
                "install_note": "no first-parent commit >= 180 days before T1",
                "t0_findings": 0,
                "t1_findings": 0,
            },
            [],
            [],
            {},
        )
    t0_epoch = int(sh(["git", "show", "-s", "--format=%ct", t0_sha], cwd=repo_dir).strip())
    days_between = round((t1_epoch - t0_epoch) / 86400.0, 1)

    wt_base = os.path.join(work_dir, "wt", name)
    wt_t0 = os.path.join(wt_base, "t0")
    wt_t1 = os.path.join(wt_base, "t1")
    reused_t0 = prepare_worktree(repo_dir, wt_t0, t0_sha, reuse_worktrees)
    reused_t1 = prepare_worktree(repo_dir, wt_t1, t1_sha, reuse_worktrees)

    if (
        reused_t0
        and reused_t1
        and os.path.isdir(os.path.join(wt_t0, "node_modules"))
        and os.path.isdir(os.path.join(wt_t1, "node_modules"))
    ):
        lock_t0, _ = detect_installer(wt_t0)
        lock_t1, _ = detect_installer(wt_t1)
        install_mode = "installed"
        install_note = f"t0={lock_t0 or 'reused'};t1={lock_t1 or 'reused'}"
    else:
        ok_t0, note_t0 = try_install(wt_t0, work_dir)
        ok_t1, note_t1 = try_install(wt_t1, work_dir) if ok_t0 else (False, "skipped_after_t0_fail")
        if ok_t0 and ok_t1:
            install_mode = "installed"
            install_note = f"t0={note_t0};t1={note_t1}"
        else:
            install_mode = "no_node_modules"
            install_note = sanitize_note(f"t0={note_t0};t1={note_t1}", work_dir)
            clean_node_modules(wt_t0)
            clean_node_modules(wt_t1)

    rep_t0 = run_fallow_dead_code(fallow_bin, expected_ver, wt_t0)
    rep_t1 = run_fallow_dead_code(fallow_bin, expected_ver, wt_t1)

    f_t0 = extract_findings(rep_t0, CONFIRMATORY_RULES)
    f_t1 = extract_findings(rep_t1, CONFIRMATORY_RULES)
    t1_keys = {(x["rule"], x["path"], x["symbol"]) for x in f_t1}
    renames = get_renames(repo_dir, t0_sha, t1_sha)

    text_cache = {}
    lifecycle_rows = []
    for item in f_t0:
        rule, rel_path, sym = item["rule"], item["path"], item["symbol"]
        key = (rule, rel_path, sym)
        renamed_to = ""
        ext_ref = ""
        if key in t1_keys:
            status = "still_dead"
        else:
            full_t1 = os.path.join(wt_t1, rel_path)
            if not os.path.isfile(full_t1):
                if rel_path in renames:
                    status = "renamed_or_moved"
                    renamed_to = renames[rel_path]
                else:
                    status = "deleted"
            elif rule == "unused-file":
                status = "resurrected_candidate"
                ext_ref = find_external_reference(wt_t1, rule, rel_path, sym)
            elif rule == "unused-dependency":
                if dep_exists_in_pkg(wt_t1, rel_path, sym, "dependencies"):
                    status = "resurrected_candidate"
                    ext_ref = find_external_reference(wt_t1, rule, rel_path, sym)
                else:
                    status = "deleted"
            else:
                if rel_path not in text_cache:
                    try:
                        with open(full_t1, encoding="utf-8", errors="replace") as fh:
                            text_cache[rel_path] = fh.read()
                    except OSError:
                        text_cache[rel_path] = ""
                if export_exists_in_text(text_cache[rel_path], sym):
                    status = "resurrected_candidate"
                    ext_ref = find_external_reference(wt_t1, rule, rel_path, sym)
                else:
                    status = "deleted"

        lifecycle_rows.append(
            {
                "project": name,
                "install_mode": install_mode,
                "rule": rule,
                "path": rel_path,
                "symbol": sym,
                "finding_id": item["finding_id"],
                "t0_line": item["line"],
                "is_re_export": int(item["is_re_export"]),
                "status": status,
                "renamed_to": renamed_to,
                "t1_external_ref": ext_ref,
            }
        )

    q3_findings = extract_findings(rep_t1, Q3_RULES)
    dep_rows, pkg_sizes = measure_q3_deps(wt_t1, name, install_mode, q3_findings, skip_osv=skip_osv)

    summary = {
        "project": name,
        "repo": entry["source"],
        "t0_sha": t0_sha,
        "t1_sha": t1_sha,
        "t0_epoch": t0_epoch,
        "t1_epoch": t1_epoch,
        "days_between": days_between,
        "install_mode": install_mode,
        "install_note": install_note,
        "t0_findings": len(f_t0),
        "t1_findings": len(f_t1),
    }
    return summary, lifecycle_rows, dep_rows, pkg_sizes


def write_csv(path, fieldnames, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", default=os.path.join(REPO_ROOT, "work", "study03"))
    ap.add_argument("--fallow-bin", default="fallow")
    ap.add_argument("--expected-version", default=PINNED_FALLOW_VERSION)
    ap.add_argument("--study-meta", default=STUDY_META_PATH)
    ap.add_argument("--corpus", default=CORPUS_PATH)
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--repos", nargs="*", help="Optional subset of study corpora keys")
    ap.add_argument("--reuse-worktrees", action="store_true", help="Reuse existing worktrees at matching SHA")
    ap.add_argument("--skip-osv", action="store_true", help="Skip OSV network queries (for offline smoke tests)")
    args = ap.parse_args()

    work_dir = os.path.abspath(args.work_dir)
    fallow_bin = resolve_bin(args.fallow_bin)
    got_ver = fallow_version(fallow_bin)
    if args.expected_version and got_ver != args.expected_version:
        raise RuntimeError(
            f"fallow binary version mismatch: expected {args.expected_version}, got {got_ver}"
        )
    print(f"Fallow binary: {fallow_bin} (version {got_ver})", flush=True)

    with open(args.corpus, encoding="utf-8") as fh:
        corpus = json.load(fh)["entries"]

    with open(args.study_meta, encoding="utf-8") as fh:
        study_corpora = json.load(fh)["corpora"]

    targets = []
    for key in study_corpora:
        entry = corpus.get(key)
        if not entry:
            raise RuntimeError(f"study corpus key {key!r} missing from {args.corpus}")
        if entry.get("kind") != "repository" or entry.get("role") != "held_out":
            raise RuntimeError(f"study corpus key {key!r} must be a held_out repository")
        targets.append((key, entry))

    if args.repos:
        wanted = set(args.repos)
        targets = [(k, v) for k, v in targets if k in wanted]

    summaries = []
    all_lifecycle = []
    all_deps = []
    all_pkg_sizes = []
    for name, entry in targets:
        print(f"Measuring {name}...", flush=True)
        summary, lc, deps, pkg_sizes = measure_project(
            work_dir,
            fallow_bin,
            got_ver,
            name,
            entry,
            reuse_worktrees=args.reuse_worktrees,
            skip_osv=args.skip_osv,
        )
        summaries.append(summary)
        all_lifecycle.extend(lc)
        all_deps.extend(deps)
        for pid, b in sorted(pkg_sizes.items()):
            all_pkg_sizes.append({"project": name, "pkg_id": pid, "disk_bytes": b})
        print(
            f"  {name}: mode={summary['install_mode']} days={summary['days_between']} "
            f"t0={summary['t0_findings']} t1={summary['t1_findings']} deps={len(deps)}",
            flush=True,
        )

    write_csv(
        os.path.join(args.out_dir, "projects.csv"),
        [
            "project",
            "repo",
            "t0_sha",
            "t1_sha",
            "t0_epoch",
            "t1_epoch",
            "days_between",
            "install_mode",
            "install_note",
            "t0_findings",
            "t1_findings",
        ],
        summaries,
    )
    write_csv(
        os.path.join(args.out_dir, "lifecycle.csv"),
        [
            "project",
            "install_mode",
            "rule",
            "path",
            "symbol",
            "finding_id",
            "t0_line",
            "is_re_export",
            "status",
            "renamed_to",
            "t1_external_ref",
        ],
        all_lifecycle,
    )
    write_csv(
        os.path.join(args.out_dir, "dependencies_t1.csv"),
        [
            "project",
            "rule",
            "path",
            "package_name",
            "resolved_version",
            "lock_kind",
            "install_mode",
            "direct_exclusive",
            "exclusive_packages_count",
            "exclusive_disk_bytes",
            "exclusive_pkg_ids",
            "direct_osv_count",
            "direct_osv_ids",
            "exclusive_osv_count",
            "exclusive_osv_details",
        ],
        all_deps,
    )
    write_csv(
        os.path.join(args.out_dir, "package_disk_sizes_t1.csv"),
        ["project", "pkg_id", "disk_bytes"],
        all_pkg_sizes,
    )
    print(f"Wrote tables to {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
