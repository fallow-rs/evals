#!/usr/bin/env python3
"""Synthetic fixture verification suite for Study 06 (run before touching held-out data).

Verifies:
  1. Pinned fallow 4.1.0 resolves outside mise shims and detects synthetic
     clones, unused-file, and unused-export on a temporary JS repository.
  2. Deterministic M1 (missed_gold_clone_sibling, wrong_clone_sibling_edit,
     wrong_clone_sibling_read) and M2 (M2a unused-file, M2b dead-symbol edit,
     M2c dead-symbol grep) evaluators fire on positive cases and stay 0 on
     negative/clean cases (including reading a live gold file that happens to
     contain an unrelated unused export).
  3. analyze.py computes exact Clopper-Pearson intervals, cluster bootstrap CIs,
     and Stage A verdicts end-to-end on synthetic CSVs.
"""

import csv
import json
import os
import sys
import tempfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

import analyze as analyze_mod  # noqa: E402
from common import (  # noqa: E402
    compute_static_metrics,
    evaluate_mechanisms,
    extract_fallow_artifacts,
    extract_gold_info,
    parse_opencode_trace,
    resolve_fallow_binary,
    run_fallow_json,
)


def make_synthetic_repo(root: str) -> None:
    with open(os.path.join(root, "package.json"), "w", encoding="utf-8") as fh:
        json.dump({"name": "synth-s06", "main": "src/index.js"}, fh)
    os.makedirs(os.path.join(root, "src"))
    block = "\n".join(
        [
            "  const items = [];",
            "  for (let i = 0; i < input.length; i++) {",
            "    const value = input[i];",
            "    if (value !== null && value !== undefined) {",
            "      const normalized = String(value).trim().toLowerCase();",
            "      if (normalized.length > 0 && !items.includes(normalized)) {",
            "        items.push(normalized + ':' + i);",
            "      }",
            "    }",
            "  }",
            "  return items.sort().join(',');",
        ]
    )
    with open(os.path.join(root, "src/index.js"), "w", encoding="utf-8") as fh:
        fh.write(
            "import { runA } from './a.js';\n"
            "import { runB } from './b.js';\n"
            "import { runC } from './c.js';\n"
            "console.log(runA(['x']), runB(['y']), runC(['z']));\n"
        )
    with open(os.path.join(root, "src/a.js"), "w", encoding="utf-8") as fh:
        fh.write(f"export function runA(input) {{\n{block}\n}}\nexport function staleHelperAlpha(x) {{ return x + 1; }}\n")
    with open(os.path.join(root, "src/b.js"), "w", encoding="utf-8") as fh:
        fh.write(f"export function runB(input) {{\n{block}\n}}\n")
    with open(os.path.join(root, "src/c.js"), "w", encoding="utf-8") as fh:
        fh.write(f"export function runC(input) {{\n{block}\n}}\n")
    with open(os.path.join(root, "src/orphan.js"), "w", encoding="utf-8") as fh:
        fh.write("export function neverUsedFile(v) { return v * 2; }\n")


def test_fallow_and_mechanisms() -> None:
    fallow_bin = resolve_fallow_binary()
    with tempfile.TemporaryDirectory() as td:
        make_synthetic_repo(td)
        dup = run_fallow_json(fallow_bin, "duplication", td)
        dc = run_fallow_json(fallow_bin, "dead-code", td)
        artifacts = extract_fallow_artifacts(dup, dc)

        assert len(artifacts["clone_groups"]) >= 1, f"Expected clone group, got {artifacts}"
        assert "src/orphan.js" in artifacts["unused_files"], f"Expected src/orphan.js unused: {artifacts['unused_files']}"
        assert any(s["name"] == "staleHelperAlpha" for s in artifacts["dead_symbols"]), artifacts["dead_symbols"]

        # Gold patch changes both src/a.js (line 4) and src/b.js (line 4), NOT src/c.js, NOT staleHelperAlpha (line 14)
        gold_patch = (
            "diff --git a/src/a.js b/src/a.js\n"
            "--- a/src/a.js\n+++ b/src/a.js\n"
            "@@ -4,1 +4,1 @@\n-    const value = input[i];\n+    const value = input[i] ?? '';\n"
            "diff --git a/src/b.js b/src/b.js\n"
            "--- a/src/b.js\n+++ b/src/b.js\n"
            "@@ -4,1 +4,1 @@\n-    const value = input[i];\n+    const value = input[i] ?? '';\n"
        )
        ginfo = extract_gold_info(gold_patch)
        st = compute_static_metrics(ginfo, artifacts)
        assert st["has_clone_siblings"] == 1
        assert st["has_gold_coedited_clone"] == 1
        assert st["has_dead_code_in_gold"] == 1
        assert st["gold_touches_dead_code"] == 0

        # Case 1 (clean negative): agent reads src/a.js and src/b.js and edits both -> M1=0, M2=0
        clean_trace = "\n".join(
            [
                json.dumps({"type": "tool_use", "sessionID": "s1", "part": {"tool": "read", "state": {"input": {"path": "src/a.js"}}}}),
                json.dumps({"type": "tool_use", "sessionID": "s1", "part": {"tool": "read", "state": {"input": {"path": "src/b.js"}}}}),
                json.dumps({"type": "step_finish", "sessionID": "s1", "part": {"cost": 0, "tokens": {"input": 100, "output": 20, "reasoning": 5, "cache": {"read": 10, "write": 0}}}}),
            ]
        )
        ti_clean = parse_opencode_trace(clean_trace, td)
        s_clean, ev_clean = evaluate_mechanisms(ginfo, gold_patch, "Fix null handling", artifacts, ti_clean, gold_patch)
        assert s_clean["m1_missed_gold_clone_sibling"] == 0, s_clean
        assert s_clean["m1_wrong_clone_sibling_edit"] == 0, s_clean
        assert s_clean["m2_dead_code_distraction"] == 0, s_clean
        assert s_clean["gold_file_f1"] == 1.0, s_clean
        assert ev_clean == [], ev_clean

        # Case 2 (positive M1 + M1 wrong edit + M2a + M2b + M2c):
        # Agent edits src/a.js (line 4 AND line 14 dead symbol) + src/c.js (wrong clone sibling),
        # misses src/b.js (missed gold clone sibling!), reads src/orphan.js, greps staleHelperAlpha.
        bad_trace = "\n".join(
            [
                json.dumps({"type": "tool_use", "sessionID": "s2", "part": {"tool": "read", "state": {"input": {"path": os.path.join(td, "src/orphan.js")}}}}),
                json.dumps({"type": "tool_use", "sessionID": "s2", "part": {"tool": "read", "state": {"input": {"path": "src/c.js"}}}}),
                json.dumps({"type": "tool_use", "sessionID": "s2", "part": {"tool": "grep", "state": {"input": {"pattern": "staleHelperAlpha"}}}}),
                json.dumps({"type": "step_finish", "sessionID": "s2", "part": {"cost": 0, "tokens": {"input": 200, "output": 40, "reasoning": 10, "cache": {"read": 0, "write": 0}}}}),
            ]
        )
        bad_diff = (
            "diff --git a/src/a.js b/src/a.js\n"
            "--- a/src/a.js\n+++ b/src/a.js\n"
            "@@ -4,1 +4,1 @@\n-    const value = input[i];\n+    const value = input[i] ?? '';\n"
            "@@ -14,1 +14,1 @@\n-export function staleHelperAlpha(x) { return x + 1; }\n+export function staleHelperAlpha(x) { return x + 2; }\n"
            "diff --git a/src/c.js b/src/c.js\n"
            "--- a/src/c.js\n+++ b/src/c.js\n"
            "@@ -4,1 +4,1 @@\n-    const value = input[i];\n+    const value = input[i] ?? '';\n"
        )
        ti_bad = parse_opencode_trace(bad_trace, td)
        s_bad, ev_bad = evaluate_mechanisms(ginfo, gold_patch, "Fix null handling", artifacts, ti_bad, bad_diff)
        assert s_bad["m1_missed_gold_clone_sibling"] == 1, s_bad
        assert s_bad["m1_wrong_clone_sibling_edit"] == 1, s_bad
        assert s_bad["m1_wrong_clone_sibling_read"] == 1, s_bad
        assert s_bad["m2a_unused_file_read_or_edit"] == 1, s_bad
        assert s_bad["m2b_dead_symbol_edit"] == 1, s_bad
        assert s_bad["m2c_dead_symbol_search"] == 1, s_bad
        assert s_bad["m2_dead_code_distraction"] == 1, s_bad
        assert len(ev_bad) >= 5, ev_bad


def test_analyze_end_to_end() -> None:
    with tempfile.TemporaryDirectory() as td:
        data_dir = os.path.join(td, "data")
        res_dir = os.path.join(td, "results")
        os.makedirs(data_dir)
        os.makedirs(res_dir)

        # 60 static rows (50 with clones, 0 coedited -> CP upper bound < 10% -> informative null)
        static_fields = [
            "instance_id", "repo", "status", "has_clone_siblings",
            "has_gold_coedited_clone", "has_dead_code_in_gold", "gold_touches_dead_code",
        ]
        with open(os.path.join(data_dir, "static_screen.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=static_fields)
            w.writeheader()
            for i in range(60):
                w.writerow({
                    "instance_id": f"t{i}",
                    "repo": f"org/repo{i % 4}",
                    "status": "ok",
                    "has_clone_siblings": 1 if i < 50 else 0,
                    "has_gold_coedited_clone": 0,
                    "has_dead_code_in_gold": 1 if i >= 20 else 0,
                    "gold_touches_dead_code": 0,
                })

        agent_fields = [
            "instance_id", "repo", "completed", "timed_out", "has_clone_siblings",
            "has_gold_coedited_clone", "has_dead_code_in_gold",
            "m1_missed_gold_clone_sibling", "m1_wrong_clone_sibling_edit",
            "m1_wrong_clone_sibling_read", "m1_any_clone_edit_mismatch",
            "m2a_unused_file_read_or_edit", "m2b_dead_symbol_edit",
            "m2c_dead_symbol_search", "m2_dead_code_distraction",
            "agent_diff_nonempty", "wall_seconds", "turns", "tool_calls_total",
            "tokens_input", "tokens_output", "tokens_reasoning", "tokens_cache_read",
            "cost_reported", "gold_file_precision", "gold_file_recall", "gold_file_f1",
        ]
        with open(os.path.join(data_dir, "agent_runs.csv"), "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=agent_fields)
            w.writeheader()
            for i in range(20):
                w.writerow({
                    "instance_id": f"t{i}",
                    "repo": f"org/repo{i % 4}",
                    "completed": 1,
                    "timed_out": 0,
                    "has_clone_siblings": 1,
                    "has_gold_coedited_clone": 0,
                    "has_dead_code_in_gold": 1,
                    "m1_missed_gold_clone_sibling": 0,
                    "m1_wrong_clone_sibling_edit": 0,
                    "m1_wrong_clone_sibling_read": 0,
                    "m1_any_clone_edit_mismatch": 0,
                    "m2a_unused_file_read_or_edit": 1 if i < 8 else 0,
                    "m2b_dead_symbol_edit": 0,
                    "m2c_dead_symbol_search": 0,
                    "m2_dead_code_distraction": 1 if i < 8 else 0,
                    "agent_diff_nonempty": 1,
                    "wall_seconds": 30.0,
                    "turns": 5,
                    "tool_calls_total": 8,
                    "tokens_input": 10000,
                    "tokens_output": 500,
                    "tokens_reasoning": 200,
                    "tokens_cache_read": 5000,
                    "cost_reported": 0.0,
                    "gold_file_precision": 0.8,
                    "gold_file_recall": 0.9,
                    "gold_file_f1": 0.847,
                })

        summary = analyze_mod.analyze(data_dir)
        assert summary["mechanisms"]["m1_clone_siblings"]["primary"]["verdict"] == "informative null", summary
        assert summary["mechanisms"]["m1_clone_siblings"]["primary"]["stage_a_gate"] == "hold"
        assert summary["mechanisms"]["m2_dead_code"]["primary"]["verdict"] == "supported", summary
        assert summary["mechanisms"]["m2_dead_code"]["primary"]["stage_a_gate"] == "advance"
        md = analyze_mod.render_markdown(summary)
        assert "informative null" in md and "supported" in md


if __name__ == "__main__":
    test_fallow_and_mechanisms()
    test_analyze_end_to_end()
    print("OK: all Study 06 synthetic pipeline checks passed")
