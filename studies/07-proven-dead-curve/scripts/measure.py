#!/usr/bin/env python3
"""Containerized measurement harness for Study 07 (07-proven-dead-curve).

Runs real open-source Node.js server applications (and the synthetic verification
fixture) inside clean Docker containers instrumented with @fallow-cli/beacon@0.19.0
(transport: "fs", NODE_V8_COVERAGE), executes strictly separated boot, normal,
and held-out rare-path (admin, error, cron, shutdown) phases, joins runtime
observations with pinned fallow 4.1.0 static dead-code findings, and writes
derived CSVs to --data-dir.
"""

from __future__ import annotations

import argparse
import csv
import glob
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PRELOAD_PATH = os.path.join(SCRIPT_DIR, "beacon-preload.mjs")

EXPECTED_FALLOW_VERSION = "4.1.0"
EXPECTED_FALLOW_PROTOCOL = 1
EXPECTED_BEACON_VERSION = "0.19.0"

TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:__tests__|tests?|specs?|__mocks__|fixtures|__fixtures__)/"
    r"|\.(?:test|spec)\.[cm]?[jt]sx?$"
)


# ---------------------------------------------------------------------------
# Pinned tool resolution (bypasses mise shims)
# ---------------------------------------------------------------------------

def resolve_fallow_binary() -> str:
    env_bin = os.environ.get("FALLOW_BIN")
    candidates: List[str] = []
    if env_bin:
        candidates.append(env_bin)

    home = os.path.expanduser("~")
    mise_glob = os.path.join(
        home,
        ".local",
        "share",
        "mise",
        "installs",
        "node",
        "*",
        "lib",
        "node_modules",
        "fallow",
        "node_modules",
        "@fallow-cli",
        "*",
        "fallow",
    )
    candidates.extend(sorted(glob.glob(mise_glob), reverse=True))

    for path_dir in os.environ.get("PATH", "").split(os.pathsep):
        if not path_dir or "mise/shims" in path_dir:
            continue
        cand = os.path.join(path_dir, "fallow")
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            candidates.append(cand)

    for cand in candidates:
        if not (os.path.isfile(cand) and os.access(cand, os.X_OK)):
            continue
        r = subprocess.run([cand, "--version"], capture_output=True, text=True)
        out = (r.stdout + r.stderr).strip()
        if r.returncode == 0 and f"fallow {EXPECTED_FALLOW_VERSION}" in out:
            return os.path.realpath(cand)

    raise RuntimeError(
        f"Could not resolve pinned fallow {EXPECTED_FALLOW_VERSION} binary outside mise shims. "
        f"Set FALLOW_BIN to the exact binary."
    )


def run_fallow_dead_code(fallow_bin: str, root_dir: str, production: bool) -> Dict[str, Any]:
    cmd = [
        fallow_bin,
        "dead-code",
        "--root",
        root_dir,
        "--format",
        "json",
        "--quiet",
        "--no-cache",
    ]
    if production:
        cmd.append("--production")
    env = dict(os.environ)
    env["FALLOW_TELEMETRY"] = "off"
    env["FALLOW_TELEMETRY_DISABLED"] = "1"
    env["DO_NOT_TRACK"] = "1"
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    # fallow exits 0 (no findings) or 1 (findings found); >=2 is a tool error.
    if r.returncode not in (0, 1):
        raise RuntimeError(
            f"fallow dead-code failed (rc={r.returncode}): {r.stderr.strip()[:500]}"
        )
    data = json.loads(r.stdout)
    if data.get("version") != EXPECTED_FALLOW_VERSION:
        raise RuntimeError(
            f"Unexpected fallow version: {data.get('version')!r} != {EXPECTED_FALLOW_VERSION!r}"
        )
    if data.get("protocol_version") != EXPECTED_FALLOW_PROTOCOL:
        raise RuntimeError(
            f"Unexpected fallow protocol_version: {data.get('protocol_version')!r}"
        )
    return data


# ---------------------------------------------------------------------------
# Minimal VLQ source-map decoder (stdlib only)
# ---------------------------------------------------------------------------

_B64_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_B64_MAP = {ch: idx for idx, ch in enumerate(_B64_CHARS)}


def _decode_vlq_segment(segment: str) -> List[int]:
    values: List[int] = []
    i = 0
    n = len(segment)
    while i < n:
        result = 0
        shift = 0
        while True:
            digit = _B64_MAP[segment[i]]
            i += 1
            continuation = digit & 32
            result += (digit & 31) << shift
            shift += 5
            if not continuation:
                break
        is_neg = result & 1
        result >>= 1
        values.append(-result if is_neg else result)
    return values


class SourceMapResolver:
    """Maps generated (rel_path, 1-based line) -> (original_rel_path, 1-based line)."""

    def __init__(self, map_root: Optional[str], strip_prefix: str = "") -> None:
        self.map_root = map_root
        self.strip_prefix = strip_prefix
        self._cache: Dict[str, Optional[Dict[int, Tuple[str, int]]]] = {}
        self.remapped_hits = 0
        self.fallback_hits = 0

    def _load_map(self, rel_path: str) -> Optional[Dict[int, Tuple[str, int]]]:
        if rel_path in self._cache:
            return self._cache[rel_path]
        if not self.map_root:
            self._cache[rel_path] = None
            return None
        map_file = os.path.join(self.map_root, rel_path + ".map")
        if not os.path.isfile(map_file):
            self._cache[rel_path] = None
            return None
        try:
            with open(map_file, encoding="utf-8") as fh:
                sm = json.load(fh)
            sources = sm.get("sources") or []
            mappings = sm.get("mappings") or ""
            gen_dir = os.path.dirname(rel_path)
            line_map: Dict[int, Tuple[str, int]] = {}
            src_idx = 0
            src_line = 0
            for gen_line_idx, group in enumerate(mappings.split(";")):
                if not group:
                    continue
                for seg in group.split(","):
                    if not seg:
                        continue
                    fields = _decode_vlq_segment(seg)
                    if len(fields) >= 4:
                        src_idx += fields[1]
                        src_line += fields[2]
                        if (gen_line_idx + 1) not in line_map and 0 <= src_idx < len(sources):
                            orig_rel = os.path.normpath(
                                os.path.join(gen_dir, sources[src_idx])
                            ).replace("\\", "/")
                            while orig_rel.startswith("../"):
                                orig_rel = orig_rel[3:]
                            line_map[gen_line_idx + 1] = (orig_rel, src_line + 1)
            self._cache[rel_path] = line_map
            return line_map
        except Exception:
            self._cache[rel_path] = None
            return None

    def resolve(self, rel_path: str, line: int) -> Tuple[str, int]:
        line_map = self._load_map(rel_path)
        if line_map is not None:
            if line in line_map:
                self.remapped_hits += 1
                return line_map[line]
            # Nearest preceding mapped line within 3 lines
            for delta in (1, -1, 2, -2, 3):
                if (line + delta) in line_map:
                    self.remapped_hits += 1
                    return line_map[line + delta]
        if self.strip_prefix and rel_path.startswith(self.strip_prefix):
            self.fallback_hits += 1
            return (rel_path[len(self.strip_prefix):], line)
        return (rel_path, line)


# ---------------------------------------------------------------------------
# Static findings indexing and matching
# ---------------------------------------------------------------------------

@dataclass
class StaticIndex:
    dead_files: Set[str] = field(default_factory=set)
    # rel_path -> list of (symbol_name, line_or_None, rule)
    unused_symbols: Dict[str, List[Tuple[str, Optional[int], str]]] = field(default_factory=dict)


def build_static_index(fallow_report: Dict[str, Any]) -> StaticIndex:
    idx = StaticIndex()
    for finding in fallow_report.get("findings", []):
        rule = finding.get("rule", "")
        details = finding.get("details") or {}
        loc = finding.get("location") or {}
        rel = (details.get("path") or loc.get("path") or "").replace("\\", "/").lstrip("./")
        if not rel:
            continue
        if rule == "unused-file":
            idx.dead_files.add(rel)
        elif rule == "unused-export":
            if details.get("is_type_only"):
                continue
            name = details.get("export_name") or ""
            line = details.get("line") if details.get("line") is not None else loc.get("line")
            if name:
                idx.unused_symbols.setdefault(rel, []).append((name, line, rule))
        elif rule == "unused-class-member":
            name = details.get("member_name") or details.get("export_name") or details.get("name") or ""
            line = details.get("line") if details.get("line") is not None else loc.get("line")
            if name:
                idx.unused_symbols.setdefault(rel, []).append((name, line, rule))
    return idx


def match_static_status(
    rel_path: str,
    function_name: str,
    line: int,
    name_count_in_file: int,
    idx: StaticIndex,
    strict_exact_line: bool = False,
) -> Tuple[bool, str]:
    if rel_path in idx.dead_files:
        return (True, "unused-file")
    candidates = idx.unused_symbols.get(rel_path)
    if not candidates or not function_name:
        return (False, "")
    for sym_name, sym_line, rule in candidates:
        if sym_name != function_name:
            continue
        if strict_exact_line:
            if sym_line is not None and int(sym_line) == line:
                return (True, rule)
        else:
            if sym_line is not None and abs(int(sym_line) - line) <= 2:
                return (True, rule)
            if name_count_in_file == 1:
                return (True, rule)
    return (False, "")


# ---------------------------------------------------------------------------
# Beacon payload parsing
# ---------------------------------------------------------------------------

def normalize_runtime_path(
    raw_path: str,
    container_root: str = "/app",
    allow_workspace_node_modules: bool = False,
) -> Optional[str]:
    p = raw_path.strip()
    if not p:
        return None
    if p.startswith("file://"):
        p = urllib.parse.unquote(p[len("file://"):])
    if p.startswith("node:") or p.startswith("internal/"):
        return None
    if p.startswith("/opt/fallow-beacon"):
        return None
    prefix = container_root.rstrip("/") + "/"
    if p.startswith(prefix):
        rel = p[len(prefix):]
    elif p.startswith("/"):
        # Outside /app (system libs, /tmp, etc.)
        return None
    else:
        rel = p
    rel = os.path.normpath(rel).replace("\\", "/")
    if rel.startswith("../") or rel == ".":
        return None
    if allow_workspace_node_modules:
        if rel.startswith("node_modules/") or rel == "node_modules":
            return None
        # Allow first-party workspace packages under packages/node_modules/{@node-red,node-red}/
        # but reject nested third-party node_modules inside them.
        if "/node_modules/" in rel:
            if not (
                rel.startswith("packages/node_modules/@node-red/")
                or rel.startswith("packages/node_modules/node-red/")
            ):
                return None
            tail = rel.split("packages/node_modules/", 1)[1]
            if "/node_modules/" in tail:
                return None
    else:
        if "node_modules/" in rel or rel.startswith("node_modules"):
            return None
    if TEST_PATH_RE.search(rel):
        return None
    return rel


def parse_beacon_files(
    file_paths: Sequence[str],
    container_root: str = "/app",
    resolver: Optional[SourceMapResolver] = None,
    allow_workspace_node_modules: bool = False,
) -> Tuple[Dict[Tuple[str, str, int], int], Set[Tuple[str, str, int]], int]:
    """Parse real @fallow-cli/beacon transport:'fs' JSON batch files.

    Returns (hits_by_fn, observed_fns, raw_fn_records).
    """
    hits: Dict[Tuple[str, str, int], int] = {}
    observed: Set[Tuple[str, str, int]] = set()
    raw_records = 0

    for fp in file_paths:
        with open(fp, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and "batch" in data:
            payloads = data["batch"]
        elif isinstance(data, dict) and "payloads" in data:
            payloads = data["payloads"]
        else:
            payloads = [data]
        for payload in payloads:
            if not isinstance(payload, dict):
                continue
            fns = payload.get("functions") or []
            for fn in fns:
                raw_records += 1
                raw_path = str(fn.get("filePath") or "")
                rel = normalize_runtime_path(
                    raw_path,
                    container_root=container_root,
                    allow_workspace_node_modules=allow_workspace_node_modules,
                )
                if rel is None:
                    continue
                name = str(fn.get("functionName") or "")
                prefix_uri = "file://" + container_root.rstrip("/") + "/"
                if prefix_uri in name:
                    name = name.replace(prefix_uri, "")
                raw_line = fn.get("lineNumber")
                if raw_line is None:
                    raw_line = fn.get("line")
                line = int(raw_line or 0)
                if resolver is not None:
                    rel, line = resolver.resolve(rel, line)
                    # Re-check exclusion after source-map resolution
                    if (not allow_workspace_node_modules and "node_modules/" in rel) or TEST_PATH_RE.search(rel):
                        continue
                hc = int(fn.get("hitCount") or 0)
                key = (rel, name, line)
                observed.add(key)
                hits[key] = hits.get(key, 0) + hc
    return hits, observed, raw_records


# ---------------------------------------------------------------------------
# Docker & HTTP helpers
# ---------------------------------------------------------------------------

def run_cmd(cmd: Sequence[str], timeout: Optional[int] = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout, check=check)


def http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    body: Optional[Any] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: float = 15.0,
) -> Tuple[int, str, Dict[str, str]]:
    hdrs = dict(headers or {})
    payload_bytes: Optional[bytes] = None
    if body is not None:
        if isinstance(body, (dict, list)):
            payload_bytes = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            payload_bytes = body.encode("utf-8")
        else:
            payload_bytes = bytes(body)
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, path, body=payload_bytes, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, raw, resp_hdrs
    except Exception as exc:
        return 0, str(exc), {}
    finally:
        conn.close()


def wait_http_ready(
    host: str,
    port: int,
    path: str = "/",
    expected_statuses: Tuple[int, ...] = (200, 301, 302, 401),
    timeout_s: float = 90.0,
) -> None:
    deadline = time.time() + timeout_s
    last_status = 0
    last_body = ""
    while time.time() < deadline:
        status, body, _ = http_req(host, port, "GET", path, timeout=5.0)
        last_status, last_body = status, body[:200]
        if status in expected_statuses:
            return
        time.sleep(0.5)
    raise RuntimeError(
        f"Server http://{host}:{port}{path} did not become ready within {timeout_s}s "
        f"(last status={last_status}, body={last_body!r})"
    )


class ContainerBeaconSession:
    """Manages one Docker container and tracks per-phase @fallow-cli/beacon files."""

    def __init__(self, container_name: str, beacon_out_dir: str) -> None:
        self.container_name = container_name
        self.beacon_out_dir = beacon_out_dir
        self.seen_files: Set[str] = set()
        self.ack_seq = 0
        self.flush_log: List[Dict[str, Any]] = []

    def _list_payload_files(self) -> Set[str]:
        out: Set[str] = set()
        if not os.path.isdir(self.beacon_out_dir):
            return out
        for name in os.listdir(self.beacon_out_dir):
            if name.startswith(".") or not name.endswith(".json"):
                continue
            out.add(os.path.join(self.beacon_out_dir, name))
        return out

    def flush_phase(self, phase: str, timeout_s: float = 25.0) -> List[str]:
        target_seq = self.ack_seq + 1
        req_path = os.path.join(self.beacon_out_dir, f".flush-req-{target_seq}")
        ack_path = os.path.join(self.beacon_out_dir, f".flush-ack-{target_seq}.json")
        with open(req_path, "w", encoding="utf-8") as fh:
            fh.write(phase)
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if os.path.isfile(ack_path):
                break
            time.sleep(0.1)
        if not os.path.isfile(ack_path):
            raise RuntimeError(
                f"Beacon flush ack {ack_path} did not appear within {timeout_s}s for phase {phase}"
            )
        self.ack_seq = target_seq
        now_files = self._list_payload_files()
        new_files = sorted(now_files - self.seen_files)
        self.seen_files = now_files
        self.flush_log.append(
            {
                "phase": phase,
                "ack_seq": target_seq,
                "file_count": len(new_files),
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        return new_files

    def shutdown_phase(self, timeout_s: float = 12.0) -> List[str]:
        run_cmd(["docker", "kill", "-s", "TERM", self.container_name], timeout=15, check=False)
        exited = False
        try:
            r = run_cmd(["docker", "wait", self.container_name], timeout=int(timeout_s), check=False)
            exited = r.returncode == 0
        except subprocess.TimeoutExpired:
            exited = False
        prekill_files: List[str] = []
        if not exited:
            # App handled SIGTERM without exiting (for example, keep-alive sockets or child process).
            # Trigger one explicit beacon flush to capture executed SIGTERM handlers before SIGKILL.
            try:
                prekill_files = self.flush_phase("heldout_shutdown_prekill", timeout_s=10.0)
            except Exception:
                pass
            run_cmd(["docker", "kill", self.container_name], timeout=10, check=False)
        time.sleep(0.3)
        now_files = self._list_payload_files()
        new_files = sorted(set(prekill_files) | (now_files - self.seen_files))
        self.seen_files = now_files
        self.flush_log.append(
            {
                "phase": "heldout_shutdown",
                "ack_seq": self.ack_seq + 1,
                "file_count": len(new_files),
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        return new_files


# ---------------------------------------------------------------------------
# App specifications and live traffic drivers
# ---------------------------------------------------------------------------

def _docker_cleanup(container_name: str) -> None:
    subprocess.run(["docker", "rm", "-f", container_name], capture_output=True)


def _free_local_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _write_beacon_install_snippet() -> str:
    return (
        "RUN mkdir -p /opt/fallow-beacon /data/v8-coverage /data/beacon-out && \\\n"
        f"    npm --prefix /opt/fallow-beacon install --no-audit --no-fund @fallow-cli/beacon@{EXPECTED_BEACON_VERSION} && \\\n"
        f"    node -e \"const v=require('/opt/fallow-beacon/node_modules/@fallow-cli/beacon/package.json').version; "
        f"if (v !== '{EXPECTED_BEACON_VERSION}') throw new Error('beacon version mismatch: ' + v);\"\n"
        "COPY beacon-preload.mjs /opt/fallow-beacon/preload.mjs\n"
    )


def _copy_app_tree_from_image(image_tag: str, dest_dir: str) -> None:
    if os.path.exists(dest_dir):
        shutil.rmtree(dest_dir)
    os.makedirs(os.path.dirname(dest_dir), exist_ok=True)
    cid = run_cmd(["docker", "create", image_tag], timeout=30).stdout.strip()
    try:
        run_cmd(["docker", "cp", f"{cid}:/app", dest_dir], timeout=180)
    finally:
        run_cmd(["docker", "rm", "-f", cid], timeout=30, check=False)


def _aggregate_phase_into_records(
    app: str,
    phase_files: Dict[str, List[str]],
    normal_categories: Sequence[str],
    static_prod: StaticIndex,
    static_default: StaticIndex,
    resolver: Optional[SourceMapResolver],
    allow_workspace_node_modules: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Join parsed beacon files across phases with static indices into CSV rows."""
    parsed: Dict[str, Tuple[Dict[Tuple[str, str, int], int], Set[Tuple[str, str, int]], int]] = {}
    all_keys: Set[Tuple[str, str, int]] = set()
    for phase, files in phase_files.items():
        h_map, obs_set, raw_n = parse_beacon_files(
            files,
            container_root="/app",
            resolver=resolver,
            allow_workspace_node_modules=allow_workspace_node_modules,
        )
        parsed[phase] = (h_map, obs_set, raw_n)
        all_keys.update(obs_set)

    # Count distinct function names per file for unique-name CommonJS export matching.
    names_by_file: Dict[str, Dict[str, int]] = {}
    for rel, name, _line in all_keys:
        if not name:
            continue
        names_by_file.setdefault(rel, {})
        names_by_file[rel][name] = names_by_file[rel].get(name, 0) + 1

    boot_hits, boot_obs, _ = parsed.get("boot", ({}, set(), 0))
    warmup_hits, warmup_obs, _ = parsed.get("normal_warmup", ({}, set(), 0))
    admin_hits, _, _ = parsed.get("heldout_admin", ({}, set(), 0))
    error_hits, _, _ = parsed.get("heldout_error", ({}, set(), 0))
    cron_hits, _, _ = parsed.get("heldout_cron", ({}, set(), 0))
    shutdown_hits, _, _ = parsed.get("heldout_shutdown", ({}, set(), 0))

    func_rows: List[Dict[str, Any]] = []
    episode_rows: List[Dict[str, Any]] = []

    for key in sorted(all_keys):
        rel, name, line = key
        name_cnt = names_by_file.get(rel, {}).get(name, 0)
        sp_unused, sp_kind = match_static_status(rel, name, line, name_cnt, static_prod, strict_exact_line=False)
        sp_strict, _ = match_static_status(rel, name, line, name_cnt, static_prod, strict_exact_line=True)
        sd_unused, _ = match_static_status(rel, name, line, name_cnt, static_default, strict_exact_line=False)

        norm_live_obs = key in warmup_obs
        norm_live_h = warmup_hits.get(key, 0)
        for cat in normal_categories:
            ch, co, _ = parsed.get(f"normal_{cat}", ({}, set(), 0))
            if key in co:
                norm_live_obs = True
            h_cat = ch.get(key, 0)
            norm_live_h += h_cat
            if (key in co) or h_cat > 0:
                episode_rows.append(
                    {
                        "app": app,
                        "category": cat,
                        "rel_path": rel,
                        "function_name": name,
                        "line": line,
                        "observed": "true" if (key in co or h_cat > 0) else "false",
                        "hit_count": h_cat,
                    }
                )

        func_rows.append(
            {
                "app": app,
                "rel_path": rel,
                "function_name": name,
                "line": line,
                "static_prod_unused": "true" if sp_unused else "false",
                "static_prod_strict_unused": "true" if sp_strict else "false",
                "static_default_unused": "true" if sd_unused else "false",
                "static_prod_kind": sp_kind,
                "boot_observed": "true" if key in boot_obs else "false",
                "boot_hits": boot_hits.get(key, 0),
                "normal_live_observed": "true" if norm_live_obs else "false",
                "normal_live_hits": norm_live_h,
                "heldout_admin_hits": admin_hits.get(key, 0),
                "heldout_error_hits": error_hits.get(key, 0),
                "heldout_cron_hits": cron_hits.get(key, 0),
                "heldout_shutdown_hits": shutdown_hits.get(key, 0),
            }
        )

    flush_summary: List[Dict[str, Any]] = []
    for phase, files in phase_files.items():
        h_map, obs_set, raw_n = parsed[phase]
        flush_summary.append(
            {
                "app": app,
                "phase": phase,
                "payload_files": len(files),
                "raw_function_records": raw_n,
                "app_functions_observed": len(obs_set),
                "app_calls_sum": sum(h_map.values()),
            }
        )
    return func_rows, episode_rows, flush_summary


# ---------------------------------------------------------------------------
# App 1: node-red (Apache-2.0, Node 24, pure JS source, zero external DB)
# ---------------------------------------------------------------------------

def run_node_red(work_dir: str, fallow_bin: str) -> Dict[str, Any]:
    app = "node-red"
    repo = "https://github.com/node-red/node-red.git"
    sha = "3d7a7c4b7432a52189bce4fc53fbdd8b8e281252"
    build_dir = os.path.join(work_dir, "builds", app)
    os.makedirs(build_dir, exist_ok=True)
    shutil.copy2(PRELOAD_PATH, os.path.join(build_dir, "beacon-preload.mjs"))

    # Minimal settings.js enabling context storage, diagnostics, and open admin API on localhost
    settings_js = """module.exports = {
  uiPort: 1880,
  uiHost: "0.0.0.0",
  flowFile: "flows.json",
  flowFilePretty: true,
  userDir: "/data/nodered-user",
  diagnostics: { enabled: true, ui: true },
  logging: { console: { level: "warn", metrics: false, audit: false } },
  contextStorage: {
    default: { module: "localfilesystem", config: { flushInterval: 2 } }
  },
  editorTheme: { tours: false }
};
"""
    with open(os.path.join(build_dir, "settings.js"), "w", encoding="utf-8") as fh:
        fh.write(settings_js)

    # Seeded normal flows: 6 real HTTP-in/out normal workflow routes + 1 rare-path error route
    seed_flows = [
        {"id": "tab-normal", "type": "tab", "label": "Normal Flows"},
        # cat 1: health ping
        {"id": "in-health", "type": "http in", "z": "tab-normal", "name": "ep-health", "url": "/app/health", "method": "get", "x": 100, "y": 60, "wires": [["tpl-health"]]},
        {"id": "tpl-health", "type": "template", "z": "tab-normal", "name": "ep-health-tpl", "field": "payload", "format": "json", "template": "{\"ok\":true,\"service\":\"node-red\"}", "output": "json", "x": 300, "y": 60, "wires": [["out-health"]]},
        {"id": "out-health", "type": "http response", "z": "tab-normal", "name": "ep-out-health", "statusCode": "200", "x": 500, "y": 60, "wires": []},
        # cat 2: echo json parser
        {"id": "in-echo", "type": "http in", "z": "tab-normal", "name": "ep-echo", "url": "/app/echo", "method": "post", "x": 100, "y": 120, "wires": [["chg-echo"]]},
        {"id": "chg-echo", "type": "change", "z": "tab-normal", "name": "ep-tag-echo", "rules": [{"t": "set", "p": "payload.echoed", "pt": "msg", "to": "true", "tot": "bool"}], "x": 300, "y": 120, "wires": [["out-echo"]]},
        {"id": "out-echo", "type": "http response", "z": "tab-normal", "name": "ep-out-echo", "statusCode": "200", "x": 500, "y": 120, "wires": []},
        # cat 3: switch router
        {"id": "in-route", "type": "http in", "z": "tab-normal", "name": "ep-route", "url": "/app/route", "method": "get", "x": 100, "y": 180, "wires": [["sw-route"]]},
        {"id": "sw-route", "type": "switch", "z": "tab-normal", "name": "ep-tier", "property": "req.query.tier", "propertyType": "msg", "rules": [{"t": "eq", "v": "pro", "vt": "str"}, {"t": "else"}], "outputs": 2, "x": 300, "y": 180, "wires": [["chg-pro"], ["chg-std"]]},
        {"id": "chg-pro", "type": "change", "z": "tab-normal", "name": "ep-pro", "rules": [{"t": "set", "p": "payload", "pt": "msg", "to": "{\"tier\":\"pro\"}", "tot": "json"}], "x": 480, "y": 160, "wires": [["out-route"]]},
        {"id": "chg-std", "type": "change", "z": "tab-normal", "name": "ep-std", "rules": [{"t": "set", "p": "payload", "pt": "msg", "to": "{\"tier\":\"std\"}", "tot": "json"}], "x": 480, "y": 200, "wires": [["out-route"]]},
        {"id": "out-route", "type": "http response", "z": "tab-normal", "name": "ep-out-route", "statusCode": "200", "x": 660, "y": 180, "wires": []},
        # cat 4: json stringify/parse transform
        {"id": "in-json", "type": "http in", "z": "tab-normal", "name": "ep-json", "url": "/app/json", "method": "post", "x": 100, "y": 260, "wires": [["node-json"]]},
        {"id": "node-json", "type": "json", "z": "tab-normal", "name": "ep-json-node", "action": "str", "property": "payload", "x": 300, "y": 260, "wires": [["out-json"]]},
        {"id": "out-json", "type": "http response", "z": "tab-normal", "name": "ep-out-json", "statusCode": "200", "x": 500, "y": 260, "wires": []},
        # cat 5: split/join batch
        {"id": "in-batch", "type": "http in", "z": "tab-normal", "name": "ep-batch", "url": "/app/batch", "method": "post", "x": 100, "y": 320, "wires": [["node-split"]]},
        {"id": "node-split", "type": "split", "z": "tab-normal", "name": "ep-split", "splt": "\\n", "spltType": "str", "arraySplt": 1, "arraySpltType": "len", "x": 280, "y": 320, "wires": [["node-join"]]},
        {"id": "node-join", "type": "join", "z": "tab-normal", "name": "ep-join", "mode": "auto", "x": 440, "y": 320, "wires": [["out-batch"]]},
        {"id": "out-batch", "type": "http response", "z": "tab-normal", "name": "ep-out-batch", "statusCode": "200", "x": 600, "y": 320, "wires": []},
        # cat 6: function node computation + flow context write
        {"id": "in-calc", "type": "http in", "z": "tab-normal", "name": "ep-calc", "url": "/app/calc", "method": "post", "x": 100, "y": 380, "wires": [["fn-calc"]]},
        {"id": "fn-calc", "type": "function", "z": "tab-normal", "name": "ep-calc-fn", "func": "const n = Number(msg.payload && msg.payload.n || 1); flow.set('lastN', n); msg.payload = { doubled: n * 2 }; return msg;", "outputs": 1, "x": 300, "y": 380, "wires": [["out-calc"]]},
        {"id": "out-calc", "type": "http response", "z": "tab-normal", "name": "ep-out-calc", "statusCode": "200", "x": 500, "y": 380, "wires": []},
        # Rare-path error flow (not called during normal traffic)
        {"id": "in-err", "type": "http in", "z": "tab-normal", "name": "ep-err", "url": "/app/boom", "method": "get", "x": 100, "y": 460, "wires": [["fn-err"]]},
        {"id": "fn-err", "type": "function", "z": "tab-normal", "name": "ep-boom", "func": "node.error('intentional eval error', msg); return null;", "outputs": 1, "x": 300, "y": 460, "wires": [[]]},
        {"id": "catch-err", "type": "catch", "z": "tab-normal", "name": "ep-catch-all", "scope": None, "uncaught": False, "x": 100, "y": 520, "wires": [["chg-err"]]},
        {"id": "chg-err", "type": "change", "z": "tab-normal", "name": "ep-chg-err", "rules": [{"t": "set", "p": "payload", "pt": "msg", "to": "{\"caught\":true}", "tot": "json"}], "x": 300, "y": 520, "wires": [["out-err"]]},
        {"id": "out-err", "type": "http response", "z": "tab-normal", "name": "ep-out-err", "statusCode": "500", "x": 500, "y": 520, "wires": []},
    ]
    with open(os.path.join(build_dir, "flows.json"), "w", encoding="utf-8") as fh:
        json.dump(seed_flows, fh, indent=2)

    dockerfile = f"""FROM node:24-bookworm
WORKDIR /app
RUN git init . && git remote add origin {repo} && \\
    git fetch --depth 1 origin {sha} && git checkout --detach FETCH_HEAD && \\
    npm ci --no-audit --no-fund && npm run build
{_write_beacon_install_snippet()}
RUN mkdir -p /data/nodered-user
COPY settings.js /data/nodered-user/settings.js
COPY flows.json /data/nodered-user/flows.json
ENV NODE_V8_COVERAGE=/data/v8-coverage
ENV NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs"
ENV FALLOW_BEACON_OUT_DIR=/data/beacon-out
ENV FALLOW_PROJECT_ID={app}
ENV FALLOW_COMMIT_SHA={sha}
ENV FALLOW_ALLOW_WORKSPACE_NODE_MODULES=1
EXPOSE 1880
CMD ["node", "packages/node_modules/node-red/red.js", "--settings", "/data/nodered-user/settings.js", "--userDir", "/data/nodered-user"]
"""
    with open(os.path.join(build_dir, "Dockerfile"), "w", encoding="utf-8") as fh:
        fh.write(dockerfile)

    image_tag = f"fallow-eval-07-{app}:pinned"
    run_cmd(["docker", "build", "-t", image_tag, build_dir], timeout=600)

    # Extract /app for pinned fallow 4.1.0 static analysis
    app_tree = os.path.join(work_dir, "app_tree", app)
    _copy_app_tree_from_image(image_tag, app_tree)
    static_prod = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=True))
    static_default = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=False))

    beacon_out = os.path.join(work_dir, "beacon_out", app)
    if os.path.exists(beacon_out):
        shutil.rmtree(beacon_out)
    os.makedirs(beacon_out, exist_ok=True)

    port = _free_local_port()
    cname = f"fallow-eval-07-{app}-{os.getpid()}"
    _docker_cleanup(cname)
    run_cmd(
        [
            "docker",
            "run",
            "-d",
            "--name",
            cname,
            "-p",
            f"127.0.0.1:{port}:1880",
            "-v",
            f"{beacon_out}:/data/beacon-out",
            image_tag,
        ],
        timeout=60,
    )
    session = ContainerBeaconSession(cname, beacon_out)
    phase_files: Dict[str, List[str]] = {}
    categories = ["health", "echo", "route", "json_transform", "batch_split_join", "calc_context"]

    def drive_cat(cat: str, reps: int) -> None:
        for i in range(reps):
            if cat == "health":
                http_req("127.0.0.1", port, "GET", "/app/health")
            elif cat == "echo":
                http_req("127.0.0.1", port, "POST", "/app/echo", {"seq": i, "msg": "hello"})
            elif cat == "route":
                tier = "pro" if (i % 2 == 0) else "std"
                http_req("127.0.0.1", port, "GET", f"/app/route?tier={tier}")
            elif cat == "json_transform":
                http_req("127.0.0.1", port, "POST", "/app/json", {"a": i, "b": ["x", "y"]})
            elif cat == "batch_split_join":
                http_req("127.0.0.1", port, "POST", "/app/batch", [1, 2, 3, i])
            elif cat == "calc_context":
                http_req("127.0.0.1", port, "POST", "/app/calc", {"n": i + 1})

    try:
        wait_http_ready("127.0.0.1", port, "/app/health", expected_statuses=(200,), timeout_s=90.0)
        time.sleep(1.0)
        phase_files["boot"] = session.flush_phase("boot")

        # Pass 1: warmup all normal categories
        for cat in categories:
            drive_cat(cat, reps=5)
        phase_files["normal_warmup"] = session.flush_phase("normal_warmup")

        # Pass 2: isolated per-category steady-state capture
        for cat in categories:
            drive_cat(cat, reps=10)
            phase_files[f"normal_{cat}"] = session.flush_phase(f"normal_{cat}")

        # Phase 2a: held-out ADMIN paths (admin settings, diagnostics, nodes, plugins, library, context, flows reload)
        http_req("127.0.0.1", port, "GET", "/settings")
        http_req("127.0.0.1", port, "GET", "/diagnostics")
        http_req("127.0.0.1", port, "GET", "/nodes", headers={"Accept": "application/json"})
        http_req("127.0.0.1", port, "GET", "/plugins", headers={"Accept": "application/json"})
        http_req("127.0.0.1", port, "GET", "/flows", headers={"Node-RED-API-Version": "v2"})
        http_req("127.0.0.1", port, "GET", "/context/flow/tab-normal")
        http_req("127.0.0.1", port, "GET", "/library/local/flows/")
        http_req(
            "127.0.0.1",
            port,
            "POST",
            "/library/local/flows/eval-saved",
            {"flow": [{"id": "n1", "type": "debug"}]},
        )
        http_req("127.0.0.1", port, "GET", "/library/local/flows/eval-saved")
        phase_files["heldout_admin"] = session.flush_phase("heldout_admin")

        # Phase 2b: held-out ERROR paths (404, 400 malformed deploy, runtime catch/error flow)
        http_req("127.0.0.1", port, "GET", "/app/nonexistent-404")
        http_req("127.0.0.1", port, "GET", "/nodes/nonexistent-module")
        http_req(
            "127.0.0.1",
            port,
            "POST",
            "/flows",
            "{invalid json",
            headers={"Content-Type": "application/json"},
        )
        http_req("127.0.0.1", port, "GET", "/app/boom")
        phase_files["heldout_error"] = session.flush_phase("heldout_error")

        # Phase 2c: held-out CRON / scheduled paths (deploy an inject cron/repeat node + wait for fires & context flush)
        cron_flows = list(seed_flows) + [
            {
                "id": "inj-cron",
                "type": "inject",
                "z": "tab-normal",
                "name": "periodic-job",
                "props": [{"p": "payload"}],
                "repeat": "1",
                "crontab": "",
                "once": True,
                "onceDelay": 0.2,
                "payload": "tick",
                "payloadType": "str",
                "x": 100,
                "y": 600,
                "wires": [["dbg-cron"]],
            },
            {
                "id": "dbg-cron",
                "type": "debug",
                "z": "tab-normal",
                "name": "cron-sink",
                "active": True,
                "tosidebar": False,
                "console": False,
                "tostatus": False,
                "complete": "payload",
                "targetType": "msg",
                "x": 320,
                "y": 600,
                "wires": [],
            },
        ]
        http_req(
            "127.0.0.1",
            port,
            "POST",
            "/flows",
            {"flows": cron_flows},
            headers={"Node-RED-API-Version": "v2", "Node-RED-Deployment-Type": "full"},
        )
        time.sleep(3.5)
        phase_files["heldout_cron"] = session.flush_phase("heldout_cron")

        # Phase 2d: held-out SHUTDOWN (SIGTERM)
        phase_files["heldout_shutdown"] = session.shutdown_phase()
    finally:
        _docker_cleanup(cname)

    func_rows, ep_rows, flushes = _aggregate_phase_into_records(
        app,
        phase_files,
        categories,
        static_prod,
        static_default,
        resolver=None,
        allow_workspace_node_modules=True,
    )
    return {
        "app_meta": {
            "app": app,
            "repo": "node-red/node-red",
            "commit": sha,
            "status": "completed",
            "fallow_version": EXPECTED_FALLOW_VERSION,
            "beacon_version": EXPECTED_BEACON_VERSION,
            "normal_categories": len(categories),
            "total_functions": len(func_rows),
            "notes": "Node 24 pure JS server; 6 normal HTTP flows + admin/error/cron/SIGTERM.",
        },
        "functions": func_rows,
        "episodes": ep_rows,
        "flushes": flushes,
    }


# ---------------------------------------------------------------------------
# App 2: audiobookshelf (GPL-3.0, Node 24, Express + Socket.io + SQLite)
# ---------------------------------------------------------------------------

def run_audiobookshelf(work_dir: str, fallow_bin: str) -> Dict[str, Any]:
    app = "audiobookshelf"
    repo = "https://github.com/audiobookshelf/audiobookshelf.git"
    sha = "d590a580e83909a1098dfd51d804e191274686a6"
    build_dir = os.path.join(work_dir, "builds", app)
    os.makedirs(build_dir, exist_ok=True)
    shutil.copy2(PRELOAD_PATH, os.path.join(build_dir, "beacon-preload.mjs"))

    dockerfile = f"""FROM node:24-bookworm
WORKDIR /app
RUN git init . && git remote add origin {repo} && \\
    git fetch --depth 1 origin {sha} && git checkout --detach FETCH_HEAD && \\
    npm ci --no-audit --no-fund && \\
    npx tsc -p tsconfig.server.json --sourceMap
{_write_beacon_install_snippet()}
RUN mkdir -p /data/abs-config /data/abs-metadata /data/abs-backups /data/abs-client /data/abs-books/AuthorOne/BookOne && \\
    printf 'dummy audio placeholder' > /data/abs-books/AuthorOne/BookOne/metadata.txt && \\
    node scripts/fetch-client-react-runtime.js --out /data/abs-client
ENV NODE_ENV=production
ENV PORT=13378
ENV CONFIG_PATH=/data/abs-config
ENV METADATA_PATH=/data/abs-metadata
ENV BACKUP_PATH=/data/abs-backups
ENV REACT_CLIENT_PATH=/data/abs-client
ENV ROUTER_BASE_PATH=""
ENV FFMPEG_PATH=/usr/bin/true
ENV FFPROBE_PATH=/usr/bin/true
ENV SKIP_BINARIES_CHECK=1
ENV NODE_V8_COVERAGE=/data/v8-coverage
ENV NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs"
ENV FALLOW_BEACON_OUT_DIR=/data/beacon-out
ENV FALLOW_PROJECT_ID={app}
ENV FALLOW_COMMIT_SHA={sha}
EXPOSE 13378
CMD ["node", "dist-server/index.js"]
"""
    with open(os.path.join(build_dir, "Dockerfile"), "w", encoding="utf-8") as fh:
        fh.write(dockerfile)

    image_tag = f"fallow-eval-07-{app}:pinned"
    run_cmd(["docker", "build", "-t", image_tag, build_dir], timeout=600)

    # Extract /app, separate dist-server for source maps, then run fallow 4.1.0 on original source
    app_tree = os.path.join(work_dir, "app_tree", app)
    _copy_app_tree_from_image(image_tag, app_tree)
    sm_dir = os.path.join(work_dir, "sourcemaps", app)
    if os.path.exists(sm_dir):
        shutil.rmtree(sm_dir)
    os.makedirs(sm_dir, exist_ok=True)
    dist_src = os.path.join(app_tree, "dist-server")
    if os.path.isdir(dist_src):
        shutil.move(dist_src, os.path.join(sm_dir, "dist-server"))
    resolver = SourceMapResolver(sm_dir, strip_prefix="dist-server/")

    static_prod = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=True))
    static_default = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=False))

    beacon_out = os.path.join(work_dir, "beacon_out", app)
    if os.path.exists(beacon_out):
        shutil.rmtree(beacon_out)
    os.makedirs(beacon_out, exist_ok=True)

    port = _free_local_port()
    cname = f"fallow-eval-07-{app}-{os.getpid()}"
    _docker_cleanup(cname)
    run_cmd(
        [
            "docker",
            "run",
            "-d",
            "--name",
            cname,
            "-p",
            f"127.0.0.1:{port}:13378",
            "-v",
            f"{beacon_out}:/data/beacon-out",
            image_tag,
        ],
        timeout=60,
    )
    session = ContainerBeaconSession(cname, beacon_out)
    phase_files: Dict[str, List[str]] = {}
    categories = [
        "health_status",
        "list_libraries",
        "library_items",
        "library_search",
        "me_profile",
        "collections_playlists",
    ]

    try:
        wait_http_ready("127.0.0.1", port, "/healthcheck", expected_statuses=(200,), timeout_s=90.0)
        # Seed initial root user + 1 library so normal authenticated API routes work cleanly
        st, body, _ = http_req(
            "127.0.0.1",
            port,
            "POST",
            "/init",
            {"newRoot": {"username": "root", "password": "EvalPassword123!"}},
        )
        st_login, login_body, _ = http_req(
            "127.0.0.1",
            port,
            "POST",
            "/login",
            {"username": "root", "password": "EvalPassword123!"},
        )
        token = ""
        if st_login == 200:
            parsed_login = json.loads(login_body)
            user_obj = parsed_login.get("user") or {}
            token = (
                user_obj.get("accessToken")
                or user_obj.get("token")
                or parsed_login.get("accessToken")
                or parsed_login.get("token")
                or ""
            )
        auth_hdr = {"Authorization": f"Bearer {token}"} if token else {}

        # Create one seeded library during boot setup
        st_lib, lib_body, _ = http_req(
            "127.0.0.1",
            port,
            "POST",
            "/api/libraries",
            {
                "name": "Eval Books",
                "folders": [{"fullPath": "/data/abs-books"}],
                "mediaType": "book",
                "provider": "google",
            },
            headers=auth_hdr,
        )
        lib_id = ""
        if st_lib in (200, 201):
            lib_id = json.loads(lib_body).get("id") or ""
        if not lib_id:
            st_l, body_l, _ = http_req("127.0.0.1", port, "GET", "/api/libraries", headers=auth_hdr)
            if st_l == 200:
                libs = json.loads(body_l).get("libraries") or []
                if libs:
                    lib_id = libs[0].get("id") or ""

        time.sleep(0.5)
        phase_files["boot"] = session.flush_phase("boot")

        def drive_cat(cat: str, reps: int) -> None:
            for _ in range(reps):
                if cat == "health_status":
                    http_req("127.0.0.1", port, "GET", "/healthcheck")
                    http_req("127.0.0.1", port, "GET", "/status")
                elif cat == "list_libraries":
                    http_req("127.0.0.1", port, "GET", "/api/libraries", headers=auth_hdr)
                elif cat == "library_items":
                    if lib_id:
                        http_req("127.0.0.1", port, "GET", f"/api/libraries/{lib_id}/items?limit=10", headers=auth_hdr)
                        http_req("127.0.0.1", port, "GET", f"/api/libraries/{lib_id}/personalized", headers=auth_hdr)
                elif cat == "library_search":
                    if lib_id:
                        http_req("127.0.0.1", port, "GET", f"/api/libraries/{lib_id}/search?q=Book", headers=auth_hdr)
                        http_req("127.0.0.1", port, "GET", f"/api/libraries/{lib_id}/authors", headers=auth_hdr)
                elif cat == "me_profile":
                    http_req("127.0.0.1", port, "GET", "/api/me", headers=auth_hdr)
                    http_req("127.0.0.1", port, "GET", "/api/me/listening-stats", headers=auth_hdr)
                elif cat == "collections_playlists":
                    http_req("127.0.0.1", port, "GET", "/api/collections", headers=auth_hdr)
                    http_req("127.0.0.1", port, "GET", "/api/playlists", headers=auth_hdr)

        # Pass 1: warmup
        for cat in categories:
            drive_cat(cat, reps=3)
        phase_files["normal_warmup"] = session.flush_phase("normal_warmup")

        # Pass 2: isolated per-category steady-state capture
        for cat in categories:
            drive_cat(cat, reps=6)
            phase_files[f"normal_{cat}"] = session.flush_phase(f"normal_{cat}")

        # Phase 2a: held-out ADMIN paths (users CRUD, settings update, backups list, notifications, email settings, rss-feeds, api-keys)
        http_req("127.0.0.1", port, "GET", "/api/users", headers=auth_hdr)
        st_u, body_u, _ = http_req(
            "127.0.0.1",
            port,
            "POST",
            "/api/users",
            {"username": "evalguest", "password": "GuestPassword123!", "type": "user", "isActive": True},
            headers=auth_hdr,
        )
        guest_id = ""
        if st_u in (200, 201):
            guest_id = (json.loads(body_u).get("user") or {}).get("id") or ""
        if guest_id:
            http_req("127.0.0.1", port, "DELETE", f"/api/users/{guest_id}", headers=auth_hdr)
        http_req("127.0.0.1", port, "PATCH", "/api/settings", {"logLevel": 2}, headers=auth_hdr)
        http_req("127.0.0.1", port, "GET", "/api/backups", headers=auth_hdr)
        http_req("127.0.0.1", port, "GET", "/api/notifications", headers=auth_hdr)
        http_req("127.0.0.1", port, "GET", "/api/emails/settings", headers=auth_hdr)
        http_req("127.0.0.1", port, "GET", "/api/feeds", headers=auth_hdr)
        http_req("127.0.0.1", port, "GET", "/api/tasks", headers=auth_hdr)
        phase_files["heldout_admin"] = session.flush_phase("heldout_admin")

        # Phase 2b: held-out ERROR paths (401 bad token, 404 unknown item/library, 400 invalid user/payload)
        http_req("127.0.0.1", port, "GET", "/api/users", headers={"Authorization": "Bearer invalid-token"})
        http_req("127.0.0.1", port, "POST", "/login", {"username": "root", "password": "wrong-password"})
        http_req("127.0.0.1", port, "GET", "/api/items/nonexistent-item-id", headers=auth_hdr)
        http_req("127.0.0.1", port, "GET", "/api/libraries/nonexistent-lib-id", headers=auth_hdr)
        http_req("127.0.0.1", port, "POST", "/api/users", "{bad-json", headers={**auth_hdr, "Content-Type": "application/json"})
        phase_files["heldout_error"] = session.flush_phase("heldout_error")

        # Phase 2c: held-out CRON / scheduled background tasks (trigger backup creation, cache purge, library scan)
        http_req("127.0.0.1", port, "POST", "/api/backups", {}, headers=auth_hdr)
        http_req("127.0.0.1", port, "POST", "/api/cache/purge", {}, headers=auth_hdr)
        if lib_id:
            http_req("127.0.0.1", port, "POST", f"/api/libraries/{lib_id}/scan", {}, headers=auth_hdr)
        time.sleep(2.5)
        phase_files["heldout_cron"] = session.flush_phase("heldout_cron")

        # Phase 2d: held-out SHUTDOWN (SIGTERM)
        phase_files["heldout_shutdown"] = session.shutdown_phase()
    finally:
        _docker_cleanup(cname)

    func_rows, ep_rows, flushes = _aggregate_phase_into_records(
        app, phase_files, categories, static_prod, static_default, resolver=resolver
    )
    return {
        "app_meta": {
            "app": app,
            "repo": "audiobookshelf/audiobookshelf",
            "commit": sha,
            "status": "completed",
            "fallow_version": EXPECTED_FALLOW_VERSION,
            "beacon_version": EXPECTED_BEACON_VERSION,
            "normal_categories": len(categories),
            "total_functions": len(func_rows),
            "notes": (
                f"Node 24 tsc+sourceMap server (remapped={resolver.remapped_hits}, "
                f"fallback={resolver.fallback_hits}); 6 normal API categories + admin/error/cron/SIGTERM."
            ),
        },
        "functions": func_rows,
        "episodes": ep_rows,
        "flushes": flushes,
    }


# ---------------------------------------------------------------------------
# App 3: uptime-kuma (MIT, Node 26, Express + Socket.io + SQLite)
# ---------------------------------------------------------------------------

def run_uptime_kuma(work_dir: str, fallow_bin: str) -> Dict[str, Any]:
    app = "uptime-kuma"
    repo = "https://github.com/louislam/uptime-kuma.git"
    sha = "d35c3fafa1da1fe42d86de55e60632255fd9a225"
    build_dir = os.path.join(work_dir, "builds", app)
    os.makedirs(build_dir, exist_ok=True)
    shutil.copy2(PRELOAD_PATH, os.path.join(build_dir, "beacon-preload.mjs"))

    # Small in-container Socket.io client driver (uses socket.io-client if installed or engine.io HTTP)
    # Wait: uptime-kuma itself includes socket.io-client in devDependencies/dependencies!
    # We keep the workload script outside /app at /opt/fallow-beacon/kuma-driver.mjs so it never enters /app static analysis.
    dockerfile = f"""FROM node:26-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends git python3 make g++ ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN git init . && git remote add origin {repo} && \\
    git fetch --depth 1 origin {sha} && git checkout --detach FETCH_HEAD && \\
    PUPPETEER_SKIP_CHROMIUM_DOWNLOAD=1 npm ci --no-audit --no-fund
{_write_beacon_install_snippet()}
RUN mkdir -p /data/kuma-data /app/dist && \\
    printf '<!doctype html><html><body>kuma</body></html>' > /app/dist/index.html
ENV NODE_ENV=production
ENV DATA_DIR=/data/kuma-data/
ENV UPTIME_KUMA_DB_TYPE=sqlite
ENV UPTIME_KUMA_PORT=3001
ENV NODE_V8_COVERAGE=/data/v8-coverage
ENV NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs"
ENV FALLOW_BEACON_OUT_DIR=/data/beacon-out
ENV FALLOW_PROJECT_ID={app}
ENV FALLOW_COMMIT_SHA={sha}
EXPOSE 3001
CMD ["node", "--import=tsx", "server/server.js"]
"""
    with open(os.path.join(build_dir, "Dockerfile"), "w", encoding="utf-8") as fh:
        fh.write(dockerfile)

    image_tag = f"fallow-eval-07-{app}:pinned"
    run_cmd(["docker", "build", "-t", image_tag, build_dir], timeout=600)

    # Extract /app for pinned fallow 4.1.0 static analysis
    app_tree = os.path.join(work_dir, "app_tree", app)
    _copy_app_tree_from_image(image_tag, app_tree)
    static_prod = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=True))
    static_default = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=False))

    beacon_out = os.path.join(work_dir, "beacon_out", app)
    if os.path.exists(beacon_out):
        shutil.rmtree(beacon_out)
    os.makedirs(beacon_out, exist_ok=True)

    port = _free_local_port()
    cname = f"fallow-eval-07-{app}-{os.getpid()}"
    _docker_cleanup(cname)
    run_cmd(
        [
            "docker",
            "run",
            "-d",
            "--name",
            cname,
            "-p",
            f"127.0.0.1:{port}:3001",
            "-v",
            f"{beacon_out}:/data/beacon-out",
            image_tag,
        ],
        timeout=60,
    )
    session = ContainerBeaconSession(cname, beacon_out)
    phase_files: Dict[str, List[str]] = {}
    categories = [
        "entry_page",
        "root_spa",
        "status_page_manifest",
        "badge_status",
        "badge_uptime",
        "metrics_scrape",
    ]

    # Helper to run socket.io commands from inside the container via node using uptime-kuma's own socket.io-client
    def kuma_socket_action(js_body: str) -> str:
        # Execute without preload or V8 coverage so the client script never pollutes server coverage!
        r = run_cmd(
            [
                "docker",
                "exec",
                "-e",
                "NODE_OPTIONS=",
                "-e",
                "NODE_V8_COVERAGE=",
                cname,
                "node",
                "-e",
                js_body,
            ],
            timeout=30,
            check=False,
        )
        return r.stdout + "\n" + r.stderr

    try:
        wait_http_ready("127.0.0.1", port, "/api/entry-page", expected_statuses=(200,), timeout_s=90.0)
        # Bootstrap initial admin user + 1 status page + 1 passive push monitor via Socket.io so normal routes have data
        kuma_socket_action(
            """
const { io } = require('socket.io-client');
const sock = io('http://127.0.0.1:3001', { transports: ['websocket'] });
const emit = (ev, ...args) => new Promise((res) => sock.emit(ev, ...args, (r) => res(r)));
sock.on('connect', async () => {
  try {
    await emit('setup', 'admin', 'EvalPassword123!');
    await emit('login', { username: 'admin', password: 'EvalPassword123!', token: '' });
    await emit('addStatusPage', 'Eval Status', 'default');
    await emit('add', {
      type: 'push', name: 'Eval Push', interval: 60, retryInterval: 60, maxretries: 0,
      accepted_statuscodes: ['200-299'], active: true, pushToken: 'evaltoken01'
    });
  } catch (e) { console.error(e); }
  sock.close();
  process.exit(0);
});
setTimeout(() => process.exit(0), 15000);
"""
        )
        time.sleep(1.0)
        phase_files["boot"] = session.flush_phase("boot")

        import base64

        basic_auth = "Basic " + base64.b64encode(b"admin:EvalPassword123!").decode("ascii")

        def drive_cat(cat: str, reps: int) -> None:
            for _ in range(reps):
                if cat == "entry_page":
                    http_req("127.0.0.1", port, "GET", "/api/entry-page")
                elif cat == "root_spa":
                    http_req("127.0.0.1", port, "GET", "/")
                    http_req("127.0.0.1", port, "GET", "/status/default")
                elif cat == "status_page_manifest":
                    http_req("127.0.0.1", port, "GET", "/api/status-page/default")
                    http_req("127.0.0.1", port, "GET", "/api/status-page/heartbeat/default")
                    http_req("127.0.0.1", port, "GET", "/api/status-page/default/manifest.json")
                elif cat == "badge_status":
                    http_req("127.0.0.1", port, "GET", "/api/badge/1/status")
                    http_req("127.0.0.1", port, "GET", "/api/badge/1/ping")
                elif cat == "badge_uptime":
                    http_req("127.0.0.1", port, "GET", "/api/badge/1/uptime/24")
                    http_req("127.0.0.1", port, "GET", "/api/badge/1/avg-response/24")
                elif cat == "metrics_scrape":
                    http_req("127.0.0.1", port, "GET", "/metrics", headers={"Authorization": basic_auth})
                    http_req("127.0.0.1", port, "GET", "/api/push/evaltoken01?status=up&msg=OK&ping=12")

        # Pass 1: warmup
        for cat in categories:
            drive_cat(cat, reps=3)
        phase_files["normal_warmup"] = session.flush_phase("normal_warmup")

        # Pass 2: isolated per-category steady-state capture
        for cat in categories:
            drive_cat(cat, reps=6)
            phase_files[f"normal_{cat}"] = session.flush_phase(f"normal_{cat}")

        # Phase 2a: held-out ADMIN paths (settings update, tags CRUD, maintenance CRUD, API key, database size, export)
        kuma_socket_action(
            """
const { io } = require('socket.io-client');
const sock = io('http://127.0.0.1:3001', { transports: ['websocket'] });
const emit = (ev, ...args) => new Promise((res) => sock.emit(ev, ...args, (r) => res(r)));
sock.on('connect', async () => {
  try {
    await emit('login', { username: 'admin', password: 'EvalPassword123!', token: '' });
    await emit('getSettings');
    await emit('setSettings', { checkUpdate: false, keepDataPeriodDays: 30 }, 'EvalPassword123!');
    const tagRes = await emit('addTag', { name: 'prod', color: '#10b981' });
    await emit('getTags');
    if (tagRes && tagRes.tag && tagRes.tag.id) await emit('deleteTag', tagRes.tag.id);
    await emit('getAPIKeyList');
    await emit('getDatabaseSize');
    await emit('getMaintenanceList');
    await emit('getDockerHostList');
    await emit('getProxyList');
  } catch (e) { console.error(e); }
  sock.close();
  process.exit(0);
});
setTimeout(() => process.exit(0), 15000);
"""
        )
        phase_files["heldout_admin"] = session.flush_phase("heldout_admin")

        # Phase 2b: held-out ERROR paths (401 metrics, 404 unknown status page/badge, invalid push token, bad login)
        http_req("127.0.0.1", port, "GET", "/metrics")
        http_req("127.0.0.1", port, "GET", "/api/status-page/nonexistent-slug")
        http_req("127.0.0.1", port, "GET", "/api/badge/99999/status")
        http_req("127.0.0.1", port, "GET", "/api/push/invalid-token-xyz")
        http_req("127.0.0.1", port, "GET", "/api/does-not-exist-404")
        kuma_socket_action(
            """
const { io } = require('socket.io-client');
const sock = io('http://127.0.0.1:3001', { transports: ['websocket'] });
const emit = (ev, ...args) => new Promise((res) => sock.emit(ev, ...args, (r) => res(r)));
sock.on('connect', async () => {
  try {
    await emit('login', { username: 'admin', password: 'WrongPassword!', token: '' });
    await emit('getMonitor', 99999);
  } catch (e) {}
  sock.close();
  process.exit(0);
});
setTimeout(() => process.exit(0), 10000);
"""
        )
        phase_files["heldout_error"] = session.flush_phase("heldout_error")

        # Phase 2c: held-out CRON / scheduled background paths (active HTTP monitor check + clearEvents/shrinkDatabase)
        kuma_socket_action(
            """
const { io } = require('socket.io-client');
const sock = io('http://127.0.0.1:3001', { transports: ['websocket'] });
const emit = (ev, ...args) => new Promise((res) => sock.emit(ev, ...args, (r) => res(r)));
sock.on('connect', async () => {
  try {
    await emit('login', { username: 'admin', password: 'EvalPassword123!', token: '' });
    await emit('add', {
      type: 'http', name: 'Local Self Check', url: 'http://127.0.0.1:3001/api/entry-page',
      method: 'GET', interval: 20, retryInterval: 20, maxretries: 0,
      accepted_statuscodes: ['200-299'], active: true
    });
    await emit('shrinkDatabase');
  } catch (e) { console.error(e); }
  sock.close();
  process.exit(0);
});
setTimeout(() => process.exit(0), 15000);
"""
        )
        time.sleep(3.5)
        phase_files["heldout_cron"] = session.flush_phase("heldout_cron")

        # Phase 2d: held-out SHUTDOWN (SIGTERM)
        phase_files["heldout_shutdown"] = session.shutdown_phase()
    finally:
        _docker_cleanup(cname)

    func_rows, ep_rows, flushes = _aggregate_phase_into_records(
        app,
        phase_files,
        categories,
        static_prod,
        static_default,
        resolver=None,
        allow_workspace_node_modules=False,
    )
    return {
        "app_meta": {
            "app": app,
            "repo": "louislam/uptime-kuma",
            "commit": sha,
            "status": "completed",
            "fallow_version": EXPECTED_FALLOW_VERSION,
            "beacon_version": EXPECTED_BEACON_VERSION,
            "normal_categories": len(categories),
            "total_functions": len(func_rows),
            "notes": "Node 26 tsx server; 6 normal HTTP categories + admin/error/cron/SIGTERM.",
        },
        "functions": func_rows,
        "episodes": ep_rows,
        "flushes": flushes,
    }


# ---------------------------------------------------------------------------
# Fallback App: etherpad (Apache-2.0, Node 24, zero native deps)
# ---------------------------------------------------------------------------

def run_etherpad(work_dir: str, fallow_bin: str) -> Dict[str, Any]:
    app = "etherpad"
    repo = "https://github.com/ether/etherpad.git"
    sha = "5332cc988ed32f35415ab9ad83a05b220db7324e"
    build_dir = os.path.join(work_dir, "builds", app)
    os.makedirs(build_dir, exist_ok=True)
    shutil.copy2(PRELOAD_PATH, os.path.join(build_dir, "beacon-preload.mjs"))

    dockerfile = f"""FROM node:24-bookworm
RUN npm install -g pnpm@12.4.2
WORKDIR /app
RUN git init . && git remote add origin {repo} && \\
    git fetch --depth 1 origin {sha} && git checkout --detach FETCH_HEAD && \\
    pnpm install --frozen-lockfile && pnpm run build:ui
{_write_beacon_install_snippet()}
RUN printf 'eval-api-key-01' > /app/APIKEY.txt
ENV NODE_ENV=production
ENV NODE_V8_COVERAGE=/data/v8-coverage
ENV NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs"
ENV FALLOW_BEACON_OUT_DIR=/data/beacon-out
ENV FALLOW_PROJECT_ID={app}
ENV FALLOW_COMMIT_SHA={sha}
EXPOSE 9001
WORKDIR /app/src
CMD ["node", "--require", "tsx/cjs", "node/server.ts"]
"""
    with open(os.path.join(build_dir, "Dockerfile"), "w", encoding="utf-8") as fh:
        fh.write(dockerfile)

    image_tag = f"fallow-eval-07-{app}:pinned"
    run_cmd(["docker", "build", "-t", image_tag, build_dir], timeout=600)

    app_tree = os.path.join(work_dir, "app_tree", app)
    _copy_app_tree_from_image(image_tag, app_tree)
    static_prod = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=True))
    static_default = build_static_index(run_fallow_dead_code(fallow_bin, app_tree, production=False))

    beacon_out = os.path.join(work_dir, "beacon_out", app)
    if os.path.exists(beacon_out):
        shutil.rmtree(beacon_out)
    os.makedirs(beacon_out, exist_ok=True)

    port = _free_local_port()
    cname = f"fallow-eval-07-{app}-{os.getpid()}"
    _docker_cleanup(cname)
    run_cmd(
        [
            "docker",
            "run",
            "-d",
            "--name",
            cname,
            "-p",
            f"127.0.0.1:{port}:9001",
            "-v",
            f"{beacon_out}:/data/beacon-out",
            image_tag,
        ],
        timeout=60,
    )
    session = ContainerBeaconSession(cname, beacon_out)
    phase_files: Dict[str, List[str]] = {}
    categories = ["health", "create_pad", "get_text", "set_text", "list_pads", "revisions"]
    api_key = "eval-api-key-01"

    try:
        wait_http_ready("127.0.0.1", port, "/health", expected_statuses=(200,), timeout_s=90.0)
        http_req("127.0.0.1", port, "GET", f"/api/1.2.15/createPad?apikey={api_key}&padID=seedpad&text=hello")
        phase_files["boot"] = session.flush_phase("boot")

        def drive_cat(cat: str, reps: int) -> None:
            for i in range(reps):
                if cat == "health":
                    http_req("127.0.0.1", port, "GET", "/health")
                    http_req("127.0.0.1", port, "GET", "/api")
                elif cat == "create_pad":
                    http_req("127.0.0.1", port, "GET", f"/api/1.2.15/createPad?apikey={api_key}&padID=pad{i}&text=init")
                elif cat == "get_text":
                    http_req("127.0.0.1", port, "GET", f"/api/1.2.15/getText?apikey={api_key}&padID=seedpad")
                elif cat == "set_text":
                    http_req("127.0.0.1", port, "GET", f"/api/1.2.15/setText?apikey={api_key}&padID=seedpad&text=v{i}")
                elif cat == "list_pads":
                    http_req("127.0.0.1", port, "GET", f"/api/1.2.15/listAllPads?apikey={api_key}")
                elif cat == "revisions":
                    http_req("127.0.0.1", port, "GET", f"/api/1.2.15/getRevisionsCount?apikey={api_key}&padID=seedpad")

        for cat in categories:
            drive_cat(cat, reps=3)
        phase_files["normal_warmup"] = session.flush_phase("normal_warmup")
        for cat in categories:
            drive_cat(cat, reps=5)
            phase_files[f"normal_{cat}"] = session.flush_phase(f"normal_{cat}")

        http_req("127.0.0.1", port, "GET", f"/api/1.2.15/getStats?apikey={api_key}")
        http_req("127.0.0.1", port, "GET", f"/api/1.2.15/checkToken?apikey={api_key}")
        http_req("127.0.0.1", port, "GET", f"/api/1.2.15/deletePad?apikey={api_key}&padID=pad0")
        phase_files["heldout_admin"] = session.flush_phase("heldout_admin")

        http_req("127.0.0.1", port, "GET", "/api/1.2.15/getText?apikey=wrongkey&padID=seedpad")
        http_req("127.0.0.1", port, "GET", f"/api/1.2.15/getText?apikey={api_key}&padID=missing-pad")
        http_req("127.0.0.1", port, "GET", "/nonexistent-404")
        phase_files["heldout_error"] = session.flush_phase("heldout_error")

        time.sleep(3.0)
        phase_files["heldout_cron"] = session.flush_phase("heldout_cron")
        phase_files["heldout_shutdown"] = session.shutdown_phase()
    finally:
        _docker_cleanup(cname)

    func_rows, ep_rows, flushes = _aggregate_phase_into_records(
        app,
        phase_files,
        categories,
        static_prod,
        static_default,
        resolver=None,
        allow_workspace_node_modules=False,
    )
    return {
        "app_meta": {
            "app": app,
            "repo": "ether/etherpad",
            "commit": sha,
            "status": "completed",
            "fallow_version": EXPECTED_FALLOW_VERSION,
            "beacon_version": EXPECTED_BEACON_VERSION,
            "normal_categories": len(categories),
            "total_functions": len(func_rows),
            "notes": "Node 24 fallback app; 6 normal API categories + admin/error/cron/SIGTERM.",
        },
        "functions": func_rows,
        "episodes": ep_rows,
        "flushes": flushes,
    }


APP_RUNNERS: Dict[str, Callable[[str, str], Dict[str, Any]]] = {
    "node-red": run_node_red,
    "audiobookshelf": run_audiobookshelf,
    "uptime-kuma": run_uptime_kuma,
    "etherpad": run_etherpad,
}


def write_dataset(data_dir: str, results: Sequence[Dict[str, Any]]) -> None:
    os.makedirs(data_dir, exist_ok=True)
    app_fields = [
        "app",
        "repo",
        "commit",
        "status",
        "fallow_version",
        "beacon_version",
        "normal_categories",
        "total_functions",
        "notes",
    ]
    func_fields = [
        "app",
        "rel_path",
        "function_name",
        "line",
        "static_prod_unused",
        "static_prod_strict_unused",
        "static_default_unused",
        "static_prod_kind",
        "boot_observed",
        "boot_hits",
        "normal_live_observed",
        "normal_live_hits",
        "heldout_admin_hits",
        "heldout_error_hits",
        "heldout_cron_hits",
        "heldout_shutdown_hits",
    ]
    ep_fields = ["app", "category", "rel_path", "function_name", "line", "observed", "hit_count"]
    flush_fields = [
        "app",
        "phase",
        "payload_files",
        "raw_function_records",
        "app_functions_observed",
        "app_calls_sum",
    ]

    with open(os.path.join(data_dir, "apps.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=app_fields)
        w.writeheader()
        for res in results:
            w.writerow(res["app_meta"])

    with open(os.path.join(data_dir, "functions.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=func_fields)
        w.writeheader()
        for res in results:
            w.writerows(res["functions"])

    with open(os.path.join(data_dir, "episodes.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ep_fields)
        w.writeheader()
        for res in results:
            w.writerows(res["episodes"])

    with open(os.path.join(data_dir, "beacon_flushes.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=flush_fields)
        w.writeheader()
        for res in results:
            w.writerows(res["flushes"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Study 07 containerized measurements.")
    parser.add_argument(
        "--apps",
        default="uptime-kuma,audiobookshelf,node-red",
        help="Comma-separated primary apps to measure.",
    )
    parser.add_argument("--work-dir", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--allow-fallback", action="store_true")
    args = parser.parse_args()

    fallow_bin = resolve_fallow_binary()
    print(f"Resolved pinned fallow {EXPECTED_FALLOW_VERSION}: {os.path.basename(fallow_bin)}")

    requested = [a.strip() for a in args.apps.split(",") if a.strip()]
    results: List[Dict[str, Any]] = []
    completed = 0

    for app in requested:
        if app not in APP_RUNNERS:
            raise ValueError(f"Unknown app: {app}")
        print(f"=== Measuring {app} ===")
        try:
            res = APP_RUNNERS[app](args.work_dir, fallow_bin)
            if res["app_meta"]["total_functions"] == 0:
                raise RuntimeError(f"Beacon captured zero app functions for {app}")
            if not res["episodes"]:
                raise RuntimeError(f"Beacon captured zero normal episode observations for {app}")
            results.append(res)
            completed += 1
            print(
                f"OK {app}: {res['app_meta']['total_functions']} functions, "
                f"{len(res['flushes'])} phases"
            )
        except Exception as exc:
            print(f"FAIL {app}: {exc}", file=sys.stderr)
            results.append(
                {
                    "app_meta": {
                        "app": app,
                        "repo": app,
                        "commit": "",
                        "status": "failed",
                        "fallow_version": EXPECTED_FALLOW_VERSION,
                        "beacon_version": EXPECTED_BEACON_VERSION,
                        "normal_categories": 0,
                        "total_functions": 0,
                        "notes": str(exc)[:300],
                    },
                    "functions": [],
                    "episodes": [],
                    "flushes": [],
                }
            )

    if args.allow_fallback and completed < 3 and "etherpad" not in requested:
        print("=== Running pre-registered fallback: etherpad ===")
        try:
            res = APP_RUNNERS["etherpad"](args.work_dir, fallow_bin)
            results.append(res)
            completed += 1
            print(f"OK etherpad: {res['app_meta']['total_functions']} functions")
        except Exception as exc:
            print(f"FAIL etherpad: {exc}", file=sys.stderr)
            results.append(
                {
                    "app_meta": {
                        "app": "etherpad",
                        "repo": "ether/etherpad",
                        "commit": "5332cc988ed32f35415ab9ad83a05b220db7324e",
                        "status": "failed",
                        "fallow_version": EXPECTED_FALLOW_VERSION,
                        "beacon_version": EXPECTED_BEACON_VERSION,
                        "normal_categories": 0,
                        "total_functions": 0,
                        "notes": str(exc)[:300],
                    },
                    "functions": [],
                    "episodes": [],
                    "flushes": [],
                }
            )

    write_dataset(args.data_dir, results)
    print(f"Wrote dataset to {args.data_dir} ({completed} completed apps)")
    return 0 if completed >= 2 else 1


if __name__ == "__main__":
    sys.exit(main())
