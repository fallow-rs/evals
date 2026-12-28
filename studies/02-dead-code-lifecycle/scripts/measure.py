#!/usr/bin/env python3
"""Measure 180-day dead-code lifecycle and dependency hygiene on held-out repos.

See studies/02-dead-code-lifecycle/PREREGISTRATION.md for the exact protocol.

Usage:
  python3 studies/02-dead-code-lifecycle/scripts/measure.py --work-dir work/study02
  python3 studies/02-dead-code-lifecycle/scripts/measure.py --work-dir work/study02 --repos react-hook-form
"""

import argparse
import csv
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
CORPUS_PATH = os.path.join(REPO_ROOT, "ledger", "corpus.json")
DATA_DIR = os.path.join(STUDY_DIR, "data")

CONFIRMATORY_RULES = ("unused-export", "unused-type", "unused-file", "unused-dependency")
Q3_RULES = ("unused-dependency", "unused-dev-dependency")
DAYS_180 = 180 * 86400
INSTALL_TIMEOUT = 300
FALLOW_TIMEOUT = 300
PINNED_FALLOW_VERSION = "4.0.1"

INSTALLERS = [
    ("pnpm-lock.yaml", ["pnpm", "install", "--frozen-lockfile", "--ignore-scripts"]),
    ("package-lock.json", ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]),
    ("yarn.lock", ["yarn", "install", "--immutable", "--mode=skip-build"]),
    ("bun.lock", ["bun", "install", "--frozen-lockfile", "--ignore-scripts"]),
]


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
        if r.returncode == 0 and r.stdout.strip() and os.path.isfile(r.stdout.strip()):
            return r.stdout.strip()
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
    for lockfile, cmd in INSTALLERS:
        if os.path.isfile(os.path.join(wt, lockfile)):
            return lockfile, cmd
    return None, None


def try_install(wt):
    lockfile, cmd = detect_installer(wt)
    if not cmd:
        return True, "no_lockfile"
    real_bin = resolve_bin(cmd[0])
    if not os.path.isfile(real_bin):
        return False, f"missing_bin:{cmd[0]}"
    full_cmd = [real_bin, *cmd[1:]]
    try:
        subprocess.run(
            full_cmd,
            cwd=wt,
            capture_output=True,
            text=True,
            timeout=INSTALL_TIMEOUT,
            check=True,
        )
        return True, lockfile
    except subprocess.TimeoutExpired:
        return False, f"timeout:{cmd[0]}"
    except subprocess.CalledProcessError as e:
        tail = (e.stderr or e.stdout or "").strip().splitlines()[-1:]
        msg = tail[0][:160] if tail else f"exit_{e.returncode}"
        return False, f"{cmd[0]}_failed:{msg}"


def clean_node_modules(wt):
    sh(["git", "clean", "-q", "-fdx"], cwd=wt)


def get_renames(repo_dir, t0, t1):
    out = sh(
        ["git", "diff", "--name-status", "--find-renames", "-M", t0, t1],
        cwd=repo_dir,
    )
    renames = {}
    for line in out.splitlines():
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
                f":(exclude){rel_path}",
            ],
            cwd=wt,
            capture_output=True,
            text=True,
            timeout=15,
        )
        for line in r.stdout.splitlines():
            if line.strip():
                return line[:220]
    except Exception:
        return ""
    return ""


def normalize_pkg_dir(pkg_json_rel):
    d = os.path.dirname(pkg_json_rel).replace("\\", "/")
    return "." if d in ("", ".") else d


def parse_package_lock_v2(path):
    """Parse package-lock.json v2/v3 with exact node_modules path resolution.

    Returns (importers_map, graph) where:
      importers_map: {importer_dir: {pkg_name: pkg_id}}
      graph: {pkg_id: {"name": name, "ver": ver, "deps": [child_pkg_ids], "rel_dirs": [node_modules paths]}}
    """
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}, {}
    packages = data.get("packages") or {}

    # Build lookup by exact package path in lockfile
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
        # Walk up nested node_modules paths to root node_modules/<dep_name>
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

    # Populate edges for each installed package entry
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

    # Populate importers (root "" and any workspace directory entries)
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
    """Parse pnpm-lock.yaml v6/v9 importers and snapshots/packages accurately.

    Returns (importers_map, graph) where:
      importers_map: {importer_dir: {pkg_name: pkg_id}}
      graph: {pkg_id: {"name": name, "ver": ver, "deps": [child_pkg_ids], "pnpm_keys": [raw_keys]}}
    """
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
                    # Inline v6 form: pkg: 1.2.3(...)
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
                        # Handle npm alias like npm:other@1.2.3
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
    for root, _dirs, files in os.walk(path):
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
        # pnpm store dir format: @scope+pkg@ver_peers or pkg@ver_peers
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


def find_nearest_lockfile(wt, pkg_rel_path):
    cur = os.path.dirname(os.path.join(wt, pkg_rel_path))
    wt_real = os.path.realpath(wt)
    while True:
        for lf, kind in (("pnpm-lock.yaml", "pnpm"), ("package-lock.json", "npm")):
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
            headers={"Content-Type": "application/json", "User-Agent": "fallow-rs-evals/02"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
    raise RuntimeError(f"OSV batch query failed after 2 attempts: {last_err}")


def osv_get_vuln_severity(vuln_id):
    req = urllib.request.Request(
        f"https://api.osv.dev/v1/vulns/{vuln_id}",
        headers={"User-Agent": "fallow-rs-evals/02"},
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
        return "UNKNOWN"
    except Exception:
        return "UNKNOWN"


def query_osv_batch(pkg_versions):
    """Query OSV.dev batch API for unique (name, version) pairs. Fails loudly on network error."""
    unique = sorted({(n, v) for n, v in pkg_versions if n and v})
    results = {}
    if not unique:
        return results, {}
    chunk_size = 500
    all_vuln_ids = set()
    for i in range(0, len(unique), chunk_size):
        chunk = unique[i : i + chunk_size]
        payload = {
            "queries": [
                {"package": {"name": n, "ecosystem": "npm"}, "version": v}
                for n, v in chunk
            ]
        }
        body = osv_post("https://api.osv.dev/v1/querybatch", payload)
        for (n, v), res in zip(chunk, body.get("results", [])):
            vulns = sorted({x.get("id", "") for x in res.get("vulns", []) if x.get("id")})
            results[(n, v)] = vulns
            all_vuln_ids.update(vulns)
    severities = {vid: osv_get_vuln_severity(vid) for vid in sorted(all_vuln_ids)}
    return results, severities


def measure_q3_deps(wt, project_name, install_mode, q3_findings):
    """Compute importer-accurate exclusive transitive packages, disk sizes, and OSV exposure at T1.

    Uses per-lockfile importer resolution, never re-adds shared dependencies to exclusive sets,
    and records exact exclusive package IDs and sizes so analyze.py deduplicates repo totals.
    """
    if not q3_findings:
        return [], {}

    # Group findings by their nearest lockfile root (handles nested lockfiles like react-hook-form/app)
    by_lock = {}
    for f in q3_findings:
        lock_root, lock_kind, lock_path = find_nearest_lockfile(wt, f["path"])
        by_lock.setdefault((lock_root, lock_kind, lock_path), []).append(f)

    rows = []
    all_osv_pairs = []
    pkg_disk_sizes = {}

    for (lock_root, lock_kind, lock_path), findings in by_lock.items():
        if lock_kind == "pnpm":
            importers, graph = parse_pnpm_lock(lock_path)
            pnpm_store = build_pnpm_store_index(lock_root) if install_mode == "installed" else {}
        elif lock_kind == "npm":
            importers, graph = parse_package_lock_v2(lock_path)
            pnpm_store = {}
        else:
            importers, graph, pnpm_store = {}, {}, {}

        # Track unused (importer, pkg_name) per rule and combined across Q3 rules
        unused_by_imp = {}
        for f in findings:
            rel_to_lock = os.path.relpath(os.path.join(wt, f["path"]), lock_root)
            imp = normalize_pkg_dir(rel_to_lock)
            unused_by_imp.setdefault(imp, set()).add(f["symbol"])

        # Build used roots from every importer in the lockfile, excluding only findings in that importer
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
            if install_mode != "installed":
                return None
            total_b = 0
            seen_dirs = set()
            if lock_kind == "pnpm":
                # Pick first canonical store entry for this exact name@ver (duplicates are same version with peer sets)
                for d in pnpm_store.get(pid, [])[:1]:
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
            pkg_disk_sizes[pid] = total_b
            return total_b

        for f in findings:
            pkg = f["symbol"]
            rel_to_lock = os.path.relpath(os.path.join(wt, f["path"]), lock_root)
            imp = normalize_pkg_dir(rel_to_lock)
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
                # Direct package resolved in importer but has no snapshot entry (leaf)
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
            if install_mode == "installed":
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


def measure_project(work_dir, fallow_bin, expected_ver, name, entry, reuse_worktrees=False):
    t1_sha = entry["commit"]
    repo_dir = ensure_repo(work_dir, name, entry["source"] + ".git", t1_sha)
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

    if reused_t0 and reused_t1 and os.path.isdir(os.path.join(wt_t0, "node_modules")) and os.path.isdir(os.path.join(wt_t1, "node_modules")):
        lock_t0, _ = detect_installer(wt_t0)
        lock_t1, _ = detect_installer(wt_t1)
        install_mode = "installed"
        install_note = f"t0={lock_t0 or 'reused'};t1={lock_t1 or 'reused'}"
    else:
        ok_t0, note_t0 = try_install(wt_t0)
        ok_t1, note_t1 = try_install(wt_t1) if ok_t0 else (False, "skipped_after_t0_fail")
        if ok_t0 and ok_t1:
            install_mode = "installed"
            install_note = f"t0={note_t0};t1={note_t1}"
        else:
            install_mode = "no_node_modules"
            install_note = f"t0={note_t0};t1={note_t1}".replace(work_dir, "<work_dir>")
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
    dep_rows, pkg_sizes = measure_q3_deps(wt_t1, name, install_mode, q3_findings)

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
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", default=os.path.join(REPO_ROOT, "work", "study02"))
    ap.add_argument("--fallow-bin", default="fallow")
    ap.add_argument("--expected-version", default=PINNED_FALLOW_VERSION)
    ap.add_argument("--corpus", default=CORPUS_PATH)
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--repos", nargs="*", help="Optional subset of corpus keys")
    ap.add_argument("--reuse-worktrees", action="store_true", help="Reuse existing worktrees at matching SHA")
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

    targets = [
        (k, v)
        for k, v in corpus.items()
        if v.get("kind") == "repository" and v.get("role") == "held_out"
    ]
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
            work_dir, fallow_bin, got_ver, name, entry, reuse_worktrees=args.reuse_worktrees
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
