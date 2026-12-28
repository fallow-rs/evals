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


def fallow_version(fallow_bin):
    return sh([fallow_bin, "--version"]).strip().splitlines()[0]


def run_fallow_dead_code(fallow_bin, cwd):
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
    return json.loads(out)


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
    if shutil.which(cmd[0]) is None:
        return False, f"missing_bin:{cmd[0]}"
    try:
        subprocess.run(
            cmd,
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
        # export [declare] [abstract] [async] (function|const|let|var|class|type|interface|enum|namespace) NAME
        rf"\bexport\s+(?:declare\s+)?(?:abstract\s+)?(?:async\s+)?(?:function\*?|const|let|var|class|type|interface|enum|namespace)\s+{esc}\b",
        # export { ..., NAME, ... } or export { ..., Foo as NAME, ... }
        rf"\bexport\s+(?:type\s+)?\{{[^}}]*\b{esc}\b[^}}]*\}}",
        # export * as NAME from ...
        rf"\bexport\s+\*\s+as\s+{esc}\b",
        # destructuring export: export const { NAME } = ... or export const [NAME] = ...
        rf"\bexport\s+(?:const|let|var)\s*[\{{\[][^\n=\}}\]]*\b{esc}\b",
        # CommonJS exports.NAME = / module.exports.NAME =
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
    """Best-effort fast external grep outside rel_path to aid audit."""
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


def parse_package_lock_v2(path):
    """Return {pkg_name: (version, [dep_names])} for root packages in package-lock.json."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}, {}
    packages = data.get("packages") or {}
    # Map node_modules/<name> -> (version, deps_list)
    versions = {}
    graph = {}
    for key, meta in packages.items():
        if not key or not key.startswith("node_modules/"):
            continue
        # Only use top-level or last node_modules segment for canonical package name
        parts = key.split("node_modules/")
        pkg_name = parts[-1]
        ver = meta.get("version", "")
        deps = list((meta.get("dependencies") or {}).keys()) + list(
            (meta.get("optionalDependencies") or {}).keys()
        )
        if pkg_name not in versions or key == f"node_modules/{pkg_name}":
            versions[pkg_name] = ver
            graph[pkg_name] = deps
    return versions, graph


def parse_pnpm_lock(path):
    """Lightweight parser for pnpm-lock.yaml v6/v9 snapshots & importers.

    Returns (direct_versions, dep_graph) where:
      direct_versions: {pkg_name: version}
      dep_graph: {pkg_id: (pkg_name, version, [child_pkg_ids])}
    """
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return {}, {}

    direct_versions = {}
    graph = {}
    section = None
    in_deps = False
    cur_pkg_id = None
    cur_pkg_name = None
    cur_pkg_ver = None

    def split_pkg_key(raw):
        k = raw.strip().strip("'\"")
        if k.startswith("/"):
            k = k[1:]
        # Strip peer suffix (...)
        k = k.split("(", 1)[0]
        # Format: @scope/name@ver or name@ver (v9) or @scope/name/ver (v6)
        if "@" in k[1:]:
            idx = k.rfind("@")
            return k[:idx], k[idx + 1 :]
        if "/" in k:
            parts = k.split("/")
            if k.startswith("@") and len(parts) >= 3:
                return f"{parts[0]}/{parts[1]}", parts[2]
            if len(parts) >= 2:
                return parts[0], parts[1]
        return k, ""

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
            in_deps = False
            cur_pkg_id = None
            continue

        if section in ("snapshots", "packages"):
            if indent == 2 and stripped.endswith(":"):
                raw_key = stripped[:-1]
                name, ver = split_pkg_key(raw_key)
                cur_pkg_id = f"{name}@{ver}" if ver else name
                cur_pkg_name, cur_pkg_ver = name, ver
                if cur_pkg_id not in graph:
                    graph[cur_pkg_id] = [name, ver, []]
                if name and ver and name not in direct_versions:
                    direct_versions[name] = ver
                in_deps = False
            elif indent == 4 and cur_pkg_id:
                in_deps = stripped in ("dependencies:", "optionalDependencies:")
            elif indent == 6 and cur_pkg_id and in_deps and ":" in stripped:
                dep_name, dep_val = stripped.split(":", 1)
                dep_name = dep_name.strip().strip("'\"")
                dep_ver = dep_val.strip().strip("'\"").split("(", 1)[0]
                if dep_name and dep_ver:
                    child_id = f"{dep_name}@{dep_ver}"
                    graph[cur_pkg_id][2].append(child_id)

    return direct_versions, graph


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
        deps = entry[2] if isinstance(entry, list) else entry
        for nxt in deps:
            if nxt not in vis:
                q.append(nxt)
    return vis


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


def query_osv_batch(pkg_versions):
    """Query OSV.dev batch API for unique (name, version) pairs."""
    unique = sorted({(n, v) for n, v in pkg_versions if n and v})
    results = {}
    if not unique:
        return results
    chunk_size = 500
    for i in range(0, len(unique), chunk_size):
        chunk = unique[i : i + chunk_size]
        payload = {
            "queries": [
                {"package": {"name": n, "ecosystem": "npm"}, "version": v}
                for n, v in chunk
            ]
        }
        req = urllib.request.Request(
            "https://api.osv.dev/v1/querybatch",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "fallow-rs-evals/02"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            for (n, v), res in zip(chunk, body.get("results", [])):
                vulns = [x.get("id", "") for x in res.get("vulns", []) if x.get("id")]
                results[(n, v)] = sorted(set(vulns))
        except Exception as e:
            sys.stderr.write(f"WARN: OSV query failed: {e}\n")
            for pair in chunk:
                results[pair] = []
    return results


def measure_q3_deps(wt, project_name, install_mode, q3_findings):
    """Compute exclusive transitive packages, disk size, and OSV exposure at T1."""
    if not q3_findings:
        return []

    lock_kind = "none"
    direct_versions = {}
    pnpm_graph = {}
    npm_graph = {}

    if os.path.isfile(os.path.join(wt, "pnpm-lock.yaml")):
        lock_kind = "pnpm"
        direct_versions, pnpm_graph = parse_pnpm_lock(os.path.join(wt, "pnpm-lock.yaml"))
    elif os.path.isfile(os.path.join(wt, "package-lock.json")):
        lock_kind = "npm"
        direct_versions, npm_graph = parse_package_lock_v2(os.path.join(wt, "package-lock.json"))

    # Collect all declared packages across every package.json in the findings' directories + root
    all_pkg_jsons = set()
    for f in q3_findings:
        if f["path"]:
            all_pkg_jsons.add(f["path"])
    if os.path.isfile(os.path.join(wt, "package.json")):
        all_pkg_jsons.add("package.json")

    unused_names = {f["symbol"] for f in q3_findings}
    used_direct = set()
    for pjson in all_pkg_jsons:
        full = os.path.join(wt, pjson)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        for sec in ("dependencies", "devDependencies", "optionalDependencies"):
            for dep in (data.get(sec) or {}).keys():
                if dep not in unused_names:
                    used_direct.add(dep)

    if lock_kind == "pnpm":
        used_starts = [f"{d}@{direct_versions[d]}" for d in used_direct if d in direct_versions]
        used_reach = reachable_nodes(pnpm_graph, used_starts)
    elif lock_kind == "npm":
        used_reach = reachable_nodes(npm_graph, list(used_direct))
    else:
        used_reach = set()

    rows = []
    osv_pairs = []
    for f in q3_findings:
        pkg = f["symbol"]
        ver = resolve_pkg_version_from_node_modules(wt, f["path"], pkg) or direct_versions.get(pkg, "")
        exclusive_pairs = []
        if lock_kind == "pnpm" and pkg in direct_versions:
            start = f"{pkg}@{direct_versions[pkg]}"
            reach = reachable_nodes(pnpm_graph, [start])
            excl = reach - used_reach
            for node in excl:
                if node in pnpm_graph:
                    n, v, _ = pnpm_graph[node]
                    exclusive_pairs.append((n, v))
                elif "@" in node[1:]:
                    idx = node.rfind("@")
                    exclusive_pairs.append((node[:idx], node[idx + 1 :]))
        elif lock_kind == "npm" and pkg in npm_graph:
            reach = reachable_nodes(npm_graph, [pkg])
            excl = reach - used_reach
            for n in excl:
                exclusive_pairs.append((n, direct_versions.get(n, "")))
        else:
            if pkg:
                exclusive_pairs.append((pkg, ver))

        if (pkg, ver) not in exclusive_pairs and pkg:
            exclusive_pairs.append((pkg, ver))

        disk_bytes = ""
        if install_mode == "installed":
            seen_dirs = set()
            total_b = 0
            for n, _v in exclusive_pairs:
                for base in (os.path.dirname(os.path.join(wt, f["path"])), wt):
                    cand = os.path.join(base, "node_modules", n)
                    if os.path.isdir(cand):
                        real = os.path.realpath(cand)
                        if real not in seen_dirs:
                            seen_dirs.add(real)
                            total_b += dir_size_bytes(real)
                        break
            disk_bytes = total_b

        osv_pairs.extend(exclusive_pairs)
        rows.append(
            {
                "project": project_name,
                "rule": f["rule"],
                "path": f["path"],
                "package_name": pkg,
                "resolved_version": ver,
                "lock_kind": lock_kind,
                "install_mode": install_mode,
                "exclusive_packages_count": len({n for n, _ in exclusive_pairs}),
                "exclusive_disk_bytes": disk_bytes,
                "_exclusive_pairs": exclusive_pairs,
            }
        )

    osv_map = query_osv_batch(osv_pairs)
    for row in rows:
        direct_vulns = osv_map.get((row["package_name"], row["resolved_version"]), [])
        excl_vulns = sorted(
            {v for pair in row["_exclusive_pairs"] for v in osv_map.get(pair, [])}
        )
        row["direct_osv_count"] = len(direct_vulns)
        row["exclusive_osv_count"] = len(excl_vulns)
        row["osv_ids"] = ";".join(excl_vulns)
        del row["_exclusive_pairs"]
    return rows


def ensure_repo(work_dir, name, url, t1_sha):
    repo_dir = os.path.join(work_dir, "repos", name)
    if not os.path.isdir(repo_dir):
        os.makedirs(os.path.dirname(repo_dir), exist_ok=True)
        sh(
            ["git", "clone", "-q", "--filter=blob:none", "--no-checkout", url, repo_dir],
            timeout=600,
        )
    # Ensure T1 commit exists locally
    r = subprocess.run(
        ["git", "cat-file", "-e", f"{t1_sha}^{{commit}}"], cwd=repo_dir, capture_output=True
    )
    if r.returncode != 0:
        sh(["git", "fetch", "-q", "origin", t1_sha], cwd=repo_dir, timeout=600)
    return repo_dir


def measure_project(work_dir, fallow_bin, name, entry):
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
        )
    t0_epoch = int(sh(["git", "show", "-s", "--format=%ct", t0_sha], cwd=repo_dir).strip())
    days_between = round((t1_epoch - t0_epoch) / 86400.0, 1)

    wt_base = os.path.join(work_dir, "wt", name)
    wt_t0 = os.path.join(wt_base, "t0")
    wt_t1 = os.path.join(wt_base, "t1")
    for wt, sha in ((wt_t0, t0_sha), (wt_t1, t1_sha)):
        if os.path.isdir(wt):
            sh(["git", "worktree", "remove", "--force", wt], cwd=repo_dir)
        os.makedirs(wt_base, exist_ok=True)
        sh(["git", "worktree", "add", "-q", "--detach", wt, sha], cwd=repo_dir, timeout=600)

    ok_t0, note_t0 = try_install(wt_t0)
    ok_t1, note_t1 = try_install(wt_t1) if ok_t0 else (False, "skipped_after_t0_fail")
    if ok_t0 and ok_t1:
        install_mode = "installed"
        install_note = f"t0={note_t0};t1={note_t1}"
    else:
        install_mode = "no_node_modules"
        install_note = f"t0={note_t0};t1={note_t1}"
        clean_node_modules(wt_t0)
        clean_node_modules(wt_t1)

    rep_t0 = run_fallow_dead_code(fallow_bin, wt_t0)
    rep_t1 = run_fallow_dead_code(fallow_bin, wt_t1)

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
    dep_rows = measure_q3_deps(wt_t1, name, install_mode, q3_findings)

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
    return summary, lifecycle_rows, dep_rows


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
    ap.add_argument("--corpus", default=CORPUS_PATH)
    ap.add_argument("--out-dir", default=DATA_DIR)
    ap.add_argument("--repos", nargs="*", help="Optional subset of corpus keys")
    args = ap.parse_args()

    print(f"Fallow binary: {fallow_version(args.fallow_bin)}", flush=True)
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
    for name, entry in targets:
        print(f"Measuring {name}...", flush=True)
        summary, lc, deps = measure_project(args.work_dir, args.fallow_bin, name, entry)
        summaries.append(summary)
        all_lifecycle.extend(lc)
        all_deps.extend(deps)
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
            "exclusive_packages_count",
            "exclusive_disk_bytes",
            "direct_osv_count",
            "exclusive_osv_count",
            "osv_ids",
        ],
        all_deps,
    )
    print(f"Wrote tables to {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
