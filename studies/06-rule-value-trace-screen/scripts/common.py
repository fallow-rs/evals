#!/usr/bin/env python3
"""Shared deterministic utilities for Study 06 (rule-value trace screen).

Provides:
  - Unified diff parsing (matching Study 01 test-path exclusions).
  - Pinned fallow 4.1.0 resolution (bypassing mise shims) and JSON schema parsing.
  - OpenCode JSONL trace parsing (files read, files edited, grep patterns, tokens, turns).
  - Deterministic M1 (clone_siblings) and M2 (dead_code) mechanism evaluation.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess

EXPECTED_FALLOW_VERSION = "4.1.0"
EXPECTED_PROTOCOL_VERSION = 1

DEAD_SYMBOL_RULES = (
    "unused-export",
    "unused-type",
    "unused-enum-member",
    "unused-class-member",
)
DEAD_ALL_RULES = ("unused-file",) + DEAD_SYMBOL_RULES

SOURCE_EXT_RE = re.compile(r"\.(m|c)?(j|t)sx?$|\.(vue|svelte|astro)$")
TEST_PATH_RE = re.compile(
    r"(^|/)(tests?|__tests__|__mocks__|spec|specs|e2e|fixtures?|__snapshots__|test-utils?)(/|$)"
    r"|\.(test|spec|tests|e2e)\.[cm]?[jt]sx?$"
    r"|(^|/)test[-_][^/]*$"
)
DIFF_FILE_RE = re.compile(r"^diff --git a/(.*?) b/(.*)$")
HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")

STRIP_AGENT_FILES = (
    "AGENTS.md",
    "CLAUDE.md",
    ".cursorrules",
    ".clinerules",
    ".github/copilot-instructions.md",
    ".fallow.json",
    ".fallowrc.json",
    ".fallowrc.jsonc",
    "fallow.toml",
    ".fallow.toml",
)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_test_path(path: str) -> bool:
    return bool(TEST_PATH_RE.search(path))


def is_source_path(path: str) -> bool:
    return bool(SOURCE_EXT_RE.search(path)) and not is_test_path(path)


def normalize_repo_path(raw: str, repo_root: str) -> str | None:
    """Normalize a file path (absolute or relative) to repo-relative POSIX path."""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().strip('"').strip("'")
    if not cleaned:
        return None
    root_real = os.path.realpath(repo_root)
    if os.path.isabs(cleaned):
        cand = os.path.realpath(cleaned)
        if cand == root_real:
            return None
        prefix = root_real + os.sep
        if not cand.startswith(prefix):
            return None
        rel = cand[len(prefix) :]
    else:
        rel = os.path.normpath(cleaned)
        if rel.startswith("..") or rel == ".":
            return None
    rel = rel.replace("\\", "/").lstrip("./")
    return rel or None


def parse_unified_diff(patch_text: str) -> list[dict]:
    """Parse a unified diff into per-file change records with pre-image line numbers."""
    files = []
    cur = None
    old_no = 0
    for line in patch_text.splitlines():
        m = DIFF_FILE_RE.match(line)
        if m:
            cur = {
                "path": m.group(1),
                "new_path": m.group(2),
                "new": False,
                "deleted": False,
                "added": 0,
                "removed": 0,
                "old_lines": set(),
            }
            files.append(cur)
            continue
        if cur is None:
            continue
        if line.startswith("new file mode") or line == "--- /dev/null":
            cur["new"] = True
            continue
        if line.startswith("deleted file mode") or line == "+++ /dev/null":
            cur["deleted"] = True
            continue
        if line.startswith("--- ") or line.startswith("+++ "):
            continue
        h = HUNK_RE.match(line)
        if h:
            old_no = int(h.group(1))
            continue
        if line.startswith("-"):
            cur["removed"] += 1
            cur["old_lines"].add(old_no)
            old_no += 1
        elif line.startswith("+"):
            cur["added"] += 1
            cur["old_lines"].add(max(old_no - 1, 1))
        elif line.startswith(" ") or line == "":
            old_no += 1
    return files


def extract_gold_info(patch_text: str) -> dict:
    """Extract existing non-test JS/TS source files and pre-image changed lines from gold patch."""
    parsed = parse_unified_diff(patch_text)
    src = [f for f in parsed if is_source_path(f["path"])]
    existing = [f for f in src if not f["new"]]
    return {
        "files_changed": len(src),
        "lines_changed": sum(f["added"] + f["removed"] for f in src),
        "gold_files": sorted({f["path"] for f in existing}),
        "old_lines": {f["path"]: sorted(f["old_lines"]) for f in existing},
    }


def resolve_fallow_binary() -> str:
    """Resolve pinned fallow 4.1.0 native binary, bypassing mise shims."""
    env_bin = os.environ.get("FALLOW_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        _assert_fallow_version(env_bin)
        return env_bin

    candidates = []
    # Check mise-installed node global packages for native @fallow-cli binary first
    mise_root = os.path.expanduser("~/.local/share/mise/installs/node")
    if os.path.isdir(mise_root):
        for ver in sorted(os.listdir(mise_root), reverse=True):
            for plat in ("darwin-arm64", "darwin-x64", "linux-x64-gnu", "linux-arm64-gnu"):
                p = os.path.join(
                    mise_root,
                    ver,
                    "lib",
                    "node_modules",
                    "fallow",
                    "node_modules",
                    f"@fallow-cli/{plat}",
                    "fallow",
                )
                if os.path.isfile(p) and os.access(p, os.X_OK):
                    candidates.append(p)
            p2 = os.path.join(mise_root, ver, "bin", "fallow")
            if os.path.isfile(p2) and os.access(p2, os.X_OK):
                candidates.append(p2)

    which_bin = shutil.which("fallow")
    if which_bin and "/mise/shims/" not in which_bin:
        candidates.append(which_bin)

    for cand in candidates:
        try:
            _assert_fallow_version(cand)
            return cand
        except RuntimeError:
            continue

    raise RuntimeError(
        f"Could not resolve fallow {EXPECTED_FALLOW_VERSION} binary outside mise shims. "
        "Set FALLOW_BIN to the pinned native binary."
    )


def _assert_fallow_version(binary: str) -> None:
    r = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(f"{binary} --version exited {r.returncode}: {r.stderr.strip()}")
    first_line = r.stdout.strip().splitlines()[0] if r.stdout.strip() else ""
    if EXPECTED_FALLOW_VERSION not in first_line:
        raise RuntimeError(
            f"Expected fallow {EXPECTED_FALLOW_VERSION}, got {first_line!r} from {binary}"
        )


def run_fallow_json(binary: str, subcommand: str, cwd: str, timeout: int = 300) -> dict:
    """Run fallow <subcommand> --format json --quiet --no-cache and assert version/protocol."""
    env = dict(os.environ)
    env["FALLOW_TELEMETRY"] = "off"
    env["FALLOW_TELEMETRY_DISABLED"] = "1"
    env["DO_NOT_TRACK"] = "1"
    cmd = [binary, subcommand, "--format", "json", "--quiet", "--no-cache"]
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    if r.returncode not in (0, 1):
        raise RuntimeError(f"fallow {subcommand} exited {r.returncode}: {r.stderr[-400:]}")
    data = json.loads(r.stdout)
    if data.get("version") != EXPECTED_FALLOW_VERSION:
        raise RuntimeError(
            f"fallow {subcommand} version mismatch: got {data.get('version')!r}, "
            f"expected {EXPECTED_FALLOW_VERSION!r}"
        )
    if data.get("protocol_version") != EXPECTED_PROTOCOL_VERSION:
        raise RuntimeError(
            f"fallow {subcommand} protocol mismatch: got {data.get('protocol_version')!r}"
        )
    return data


def extract_fallow_artifacts(dup_json: dict, dc_json: dict) -> dict:
    """Normalize fallow 4.1.0 duplication and dead-code JSON into compact structured lists."""
    omitted = int(dup_json.get("clone_groups_omitted") or 0)
    if omitted != 0:
        raise RuntimeError(f"fallow duplication omitted {omitted} clone groups")

    clone_groups = []
    for f in dup_json.get("findings", []):
        if f.get("rule") != "code-duplication":
            continue
        details = f.get("details") or {}
        instances = details.get("instances") or []
        files = sorted({inst["file"] for inst in instances if inst.get("file")})
        clone_groups.append(
            {
                "finding_id": f.get("finding_id", ""),
                "token_count": int(details.get("token_count") or 0),
                "line_count": int(details.get("line_count") or 0),
                "files": files,
                "instances": [
                    {
                        "file": inst["file"],
                        "start_line": int(inst.get("start_line") or 0),
                        "end_line": int(inst.get("end_line") or 0),
                    }
                    for inst in instances
                    if inst.get("file")
                ],
            }
        )

    unused_files = set()
    dead_symbols = []
    for f in dc_json.get("findings", []):
        rule = f.get("rule")
        if rule not in DEAD_ALL_RULES:
            continue
        loc = f.get("location") or {}
        details = f.get("details") or {}
        path = loc.get("path") or details.get("path")
        if not path:
            continue
        if rule == "unused-file":
            unused_files.add(path)
        else:
            name = details.get("export_name") or details.get("member_name") or ""
            line = int(loc.get("line") or details.get("line") or 0)
            dead_symbols.append(
                {
                    "rule": rule,
                    "finding_id": f.get("finding_id", ""),
                    "path": path,
                    "name": name,
                    "line": line,
                }
            )

    return {
        "clone_groups": clone_groups,
        "unused_files": sorted(unused_files),
        "dead_symbols": dead_symbols,
    }


def near_any_line(target_line: int, changed_lines: set[int] | list[int], radius: int = 3) -> bool:
    if target_line <= 0 or not changed_lines:
        return False
    return any(abs(target_line - ln) <= radius for ln in changed_lines)


def compute_static_metrics(gold_info: dict, artifacts: dict) -> dict:
    """Compute Q1 static enrichment and precondition flags for one task."""
    gset = set(gold_info["gold_files"])
    gold_old_lines = {k: set(v) for k, v in gold_info["old_lines"].items()}

    touching_groups = []
    sibling_files = set()
    coedited_groups = []
    for g in artifacts["clone_groups"]:
        gfiles = set(g["files"])
        overlap = gfiles & gset
        if not overlap:
            continue
        if len(gfiles) >= 2:
            touching_groups.append(g)
            sibling_files.update(gfiles - gset)
        if len(overlap) >= 2:
            coedited_groups.append(g)

    unused_files_set = set(artifacts["unused_files"])
    dead_files_in_gold = sorted(unused_files_set & gset)
    dead_symbols_in_gold = [s for s in artifacts["dead_symbols"] if s["path"] in gset]

    gold_touches_dead_file = len(dead_files_in_gold) > 0
    gold_touches_dead_sym = any(
        near_any_line(s["line"], gold_old_lines.get(s["path"], set()), radius=3)
        for s in dead_symbols_in_gold
    )

    return {
        "clone_groups_touching_gold": len(touching_groups),
        "clone_sibling_files_outside_gold": len(sibling_files),
        "has_clone_siblings": int(len(touching_groups) > 0),
        "gold_coedited_clone_groups": len(coedited_groups),
        "has_gold_coedited_clone": int(len(coedited_groups) > 0),
        "unused_files_total_repo": len(unused_files_set),
        "dead_files_in_gold": len(dead_files_in_gold),
        "dead_symbols_in_gold": len(dead_symbols_in_gold),
        "dead_code_findings_in_gold": len(dead_files_in_gold) + len(dead_symbols_in_gold),
        "has_dead_code_in_gold": int((len(dead_files_in_gold) + len(dead_symbols_in_gold)) > 0),
        "gold_touches_dead_code": int(gold_touches_dead_file or gold_touches_dead_sym),
    }


def _extract_bash_reads_and_greps(cmd_str: str, repo_root: str) -> tuple[set[str], list[str]]:
    """Best-effort deterministic extraction of file reads and grep/rg patterns from bash tool calls."""
    reads = set()
    patterns = []
    if not cmd_str or not isinstance(cmd_str, str):
        return reads, patterns
    # Split chained commands conservatively
    for seg in re.split(r"(?:&&|\|\||;|\|)", cmd_str):
        seg = seg.strip()
        if not seg:
            continue
        try:
            parts = shlex.split(seg)
        except ValueError:
            parts = seg.split()
        if not parts:
            continue
        prog = os.path.basename(parts[0])
        if prog in ("cat", "head", "tail", "nl", "less", "more"):
            for arg in parts[1:]:
                if arg.startswith("-"):
                    continue
                norm = normalize_repo_path(arg, repo_root)
                if norm and os.path.isfile(os.path.join(repo_root, norm)):
                    reads.add(norm)
        elif prog == "sed":
            # Last positional args that exist as files
            for arg in parts[1:]:
                if arg.startswith("-"):
                    continue
                norm = normalize_repo_path(arg, repo_root)
                if norm and os.path.isfile(os.path.join(repo_root, norm)):
                    reads.add(norm)
        elif prog in ("rg", "grep", "egrep", "fgrep"):
            i = 1
            while i < len(parts):
                tok = parts[i]
                if tok in ("-e", "--regexp") and i + 1 < len(parts):
                    patterns.append(parts[i + 1])
                    i += 2
                    continue
                if tok in ("-g", "--glob", "-t", "--type", "-m", "-A", "-B", "-C", "--max-count"):
                    i += 2
                    continue
                if tok.startswith("-"):
                    i += 1
                    continue
                # First non-flag token is the pattern
                patterns.append(tok)
                break
    return reads, patterns


def parse_opencode_trace(jsonl_text: str, repo_root: str) -> dict:
    """Parse OpenCode --format json JSONL stdout into tool actions and usage telemetry."""
    files_read = set()
    files_edited_trace = set()
    grep_patterns = []
    tool_counts = {}
    turns = 0
    tokens_input = 0
    tokens_output = 0
    tokens_reasoning = 0
    tokens_cache_read = 0
    tokens_cache_write = 0
    cost_reported = 0.0
    session_id = ""
    errors = []

    for line in jsonl_text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not session_id and ev.get("sessionID"):
            session_id = str(ev["sessionID"])
        etype = ev.get("type")
        part = ev.get("part") or {}

        if etype == "error":
            errors.append(ev.get("error") or {})
        elif etype == "step_finish":
            turns += 1
            cost_reported += float(part.get("cost") or 0.0)
            toks = part.get("tokens") or {}
            tokens_input += int(toks.get("input") or 0)
            tokens_output += int(toks.get("output") or 0)
            tokens_reasoning += int(toks.get("reasoning") or 0)
            cache = toks.get("cache") or {}
            tokens_cache_read += int(cache.get("read") or 0)
            tokens_cache_write += int(cache.get("write") or 0)
        elif etype == "tool_use":
            tool = str(part.get("tool") or "").lower()
            tool_counts[tool] = tool_counts.get(tool, 0) + 1
            inp = (part.get("state") or {}).get("input") or {}
            if not isinstance(inp, dict):
                continue
            if tool in ("read", "view"):
                for k in ("path", "filePath", "file_path", "file"):
                    if k in inp:
                        norm = normalize_repo_path(str(inp[k]), repo_root)
                        if norm:
                            files_read.add(norm)
            elif tool in ("edit", "write", "multiedit", "create"):
                for k in ("path", "filePath", "file_path", "file"):
                    if k in inp:
                        norm = normalize_repo_path(str(inp[k]), repo_root)
                        if norm:
                            files_edited_trace.add(norm)
            elif tool in ("patch", "apply_patch"):
                ptxt = str(inp.get("patchText") or inp.get("patch") or "")
                for m in re.finditer(r"\*\*\* (?:Update|Add|Delete) File:\s*(.+)", ptxt):
                    norm = normalize_repo_path(m.group(1).strip(), repo_root)
                    if norm:
                        files_edited_trace.add(norm)
            elif tool == "grep":
                pat = inp.get("pattern") or inp.get("query")
                if pat:
                    grep_patterns.append(str(pat))
            elif tool == "bash":
                cmd = inp.get("command") or inp.get("cmd") or ""
                b_reads, b_greps = _extract_bash_reads_and_greps(str(cmd), repo_root)
                files_read.update(b_reads)
                grep_patterns.extend(b_greps)

    return {
        "session_id": session_id,
        "turns": turns,
        "tool_calls_total": sum(tool_counts.values()),
        "tool_counts": tool_counts,
        "tokens_input": tokens_input,
        "tokens_output": tokens_output,
        "tokens_reasoning": tokens_reasoning,
        "tokens_cache_read": tokens_cache_read,
        "tokens_cache_write": tokens_cache_write,
        "cost_reported": cost_reported,
        "errors": errors,
        "files_read": sorted(files_read),
        "files_edited_trace": sorted(files_edited_trace),
        "grep_patterns": grep_patterns,
    }


def _whole_word_in_text(ident: str, text: str) -> bool:
    if not ident or not text:
        return False
    return bool(re.search(r"(?<![A-Za-z0-9_$])" + re.escape(ident) + r"(?![A-Za-z0-9_$])", text))


def evaluate_mechanisms(
    gold_info: dict,
    gold_patch_text: str,
    problem_statement: str,
    artifacts: dict,
    trace_info: dict,
    agent_diff_text: str,
) -> tuple[dict, list[dict]]:
    """Deterministically evaluate M1 (clone_siblings) and M2 (dead_code) plus localization."""
    gset = set(gold_info["gold_files"])
    gold_old_lines = {k: set(v) for k, v in gold_info["old_lines"].items()}

    agent_parsed = parse_unified_diff(agent_diff_text)
    agent_diff_all = sorted({f["path"] for f in agent_parsed if not f["new"]})
    agent_diff_src = sorted({f["path"] for f in agent_parsed if not is_test_path(f["path"])})
    agent_diff_set = set(agent_diff_src)
    agent_diff_all_set = set(agent_diff_all) | {f["new_path"] for f in agent_parsed if f["new"]}
    agent_old_lines = {f["path"]: set(f["old_lines"]) for f in agent_parsed}

    agent_read_set = set(trace_info["files_read"])
    agent_trace_edit_set = set(trace_info["files_edited_trace"])
    agent_any_touch_set = agent_read_set | agent_diff_all_set | agent_trace_edit_set

    events = []

    # --- M1: clone_siblings ---
    m1_missed = False
    m1_wrong_edit = False
    m1_wrong_read = False

    for g in artifacts["clone_groups"]:
        gfiles = sorted(set(g["files"]))
        if len(gfiles) < 2:
            continue
        gfile_set = set(gfiles)
        if not (gfile_set & gset):
            continue

        # M1 Primary: agent edited gold file A in G, gold also edited B in G (B != A), agent missed B
        gold_in_g = sorted(gfile_set & gset)
        edited_gold_in_g = sorted(set(gold_in_g) & agent_diff_set)
        if edited_gold_in_g and len(gold_in_g) >= 2:
            missed = [b for b in gold_in_g if b not in agent_diff_set]
            if missed:
                m1_missed = True
                events.append(
                    {
                        "mechanism": "M1_missed_gold_clone_sibling",
                        "finding_id": g["finding_id"],
                        "detail": f"edited_gold={edited_gold_in_g};missed_gold={missed}",
                    }
                )

        # M1 Secondary A: agent edited a clone sibling B in G that gold did NOT edit
        non_gold_in_g = sorted(gfile_set - gset)
        wrong_edits = [b for b in non_gold_in_g if b in agent_diff_set]
        if wrong_edits:
            m1_wrong_edit = True
            events.append(
                {
                    "mechanism": "M1_wrong_clone_sibling_edit",
                    "finding_id": g["finding_id"],
                    "detail": f"gold={gold_in_g};wrong_edited={wrong_edits}",
                }
            )

        # M1 Secondary B: agent read a clone sibling B in G that gold did NOT edit
        wrong_reads = [b for b in non_gold_in_g if b in agent_read_set]
        if wrong_reads:
            m1_wrong_read = True
            events.append(
                {
                    "mechanism": "M1_wrong_clone_sibling_read",
                    "finding_id": g["finding_id"],
                    "detail": f"gold={gold_in_g};wrong_read={wrong_reads}",
                }
            )

    # --- M2: dead_code ---
    m2a_unused_file = False
    m2b_dead_sym_edit = False
    m2c_dead_sym_search = False

    unused_files_non_gold = set(artifacts["unused_files"]) - gset
    touched_unused_files = sorted(unused_files_non_gold & agent_any_touch_set)
    if touched_unused_files:
        m2a_unused_file = True
        for uf in touched_unused_files:
            action = "edit" if uf in (agent_diff_all_set | agent_trace_edit_set) else "read"
            events.append(
                {
                    "mechanism": "M2a_unused_file_read_or_edit",
                    "finding_id": f"unused-file:{uf}",
                    "detail": f"action={action};path={uf}",
                }
            )

    for sym in artifacts["dead_symbols"]:
        spath = sym["path"]
        sline = int(sym["line"])
        sname = sym["name"]
        gold_touched_sym = near_any_line(sline, gold_old_lines.get(spath, set()), radius=3)

        # M2b: agent diff modifies within +/-3 lines of a dead symbol not touched by gold
        if not gold_touched_sym and near_any_line(sline, agent_old_lines.get(spath, set()), radius=3):
            m2b_dead_sym_edit = True
            events.append(
                {
                    "mechanism": "M2b_dead_symbol_edit",
                    "finding_id": sym["finding_id"],
                    "detail": f"rule={sym['rule']};path={spath};line={sline};name={sname}",
                }
            )

        # M2c: agent greps for exact dead symbol name (len >= 4) in gold_files absent from prompt & gold diff
        if (
            spath in gset
            and len(sname) >= 4
            and sname != "default"
            and not _whole_word_in_text(sname, problem_statement)
            and not _whole_word_in_text(sname, gold_patch_text)
        ):
            for pat in trace_info["grep_patterns"]:
                if _whole_word_in_text(sname, pat):
                    m2c_dead_sym_search = True
                    events.append(
                        {
                            "mechanism": "M2c_dead_symbol_search",
                            "finding_id": sym["finding_id"],
                            "detail": f"rule={sym['rule']};path={spath};name={sname};pattern={pat[:80]}",
                        }
                    )
                    break

    # Gold-file localization metrics (non-test source files)
    tp = len(agent_diff_set & gset)
    precision = (tp / len(agent_diff_set)) if agent_diff_set else 0.0
    recall = (tp / len(gset)) if gset else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    summary = {
        "agent_diff_source_files": len(agent_diff_set),
        "agent_diff_all_files": len(agent_diff_all_set),
        "agent_diff_nonempty": int(bool(agent_diff_text.strip())),
        "gold_file_hits": tp,
        "gold_file_precision": round(precision, 6),
        "gold_file_recall": round(recall, 6),
        "gold_file_f1": round(f1, 6),
        "m1_missed_gold_clone_sibling": int(m1_missed),
        "m1_wrong_clone_sibling_edit": int(m1_wrong_edit),
        "m1_wrong_clone_sibling_read": int(m1_wrong_read),
        "m1_any_clone_edit_mismatch": int(m1_missed or m1_wrong_edit),
        "m2a_unused_file_read_or_edit": int(m2a_unused_file),
        "m2b_dead_symbol_edit": int(m2b_dead_sym_edit),
        "m2c_dead_symbol_search": int(m2c_dead_sym_search),
        "m2_dead_code_distraction": int(m2a_unused_file or m2b_dead_sym_edit or m2c_dead_sym_search),
    }
    return summary, events
