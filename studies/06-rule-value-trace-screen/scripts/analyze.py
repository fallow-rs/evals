#!/usr/bin/env python3
"""Reproducible statistical analysis for Study 06 (rule-value trace screen).

Reads committed CSVs in data/ (static_screen.csv, selected_agent_tasks.csv,
agent_runs.csv, mechanism_events.csv) and writes results/summary.json and
results/summary.md using pure Python standard library (zero external deps so CI
can reproduce without installing scipy/pandas).

Usage:
  python3 studies/06-rule-value-trace-screen/scripts/analyze.py [--data-dir ...] [--results-dir ...]
"""

import argparse
import csv
import json
import math
import os
import random
import statistics
import sys
from collections import defaultdict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STUDY_DIR = os.path.dirname(SCRIPT_DIR)

GATE_THRESHOLD = 0.10
MIN_ENRICHED_RUNS = 15
BOOTSTRAP_N = 10000
BOOTSTRAP_SEED = 20261231


def _comb_log(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def _binom_cdf(k: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if k >= n else 0.0
    lp = math.log(p)
    lq = math.log(1.0 - p)
    total = 0.0
    for i in range(0, k + 1):
        total += math.exp(_comb_log(n, i) + i * lp + (n - i) * lq)
    return min(max(total, 0.0), 1.0)


def _binom_sf(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p)."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    lp = math.log(p)
    lq = math.log(1.0 - p)
    total = 0.0
    for i in range(k, n + 1):
        total += math.exp(_comb_log(n, i) + i * lp + (n - i) * lq)
    return min(max(total, 0.0), 1.0)


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact two-sided (1 - alpha) Clopper-Pearson binomial CI via bisection."""
    if n <= 0:
        return (0.0, 1.0)
    target = alpha / 2.0
    if k == 0:
        low = 0.0
    else:
        lo, hi = 0.0, k / n
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if _binom_sf(k, n, mid) > target:
                hi = mid
            else:
                lo = mid
        low = 0.5 * (lo + hi)

    if k == n:
        high = 1.0
    else:
        lo, hi = k / n, 1.0
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if _binom_cdf(k, n, mid) > target:
                lo = mid
            else:
                hi = mid
        high = 0.5 * (lo + hi)
    return (round(low, 6), round(high, 6))


def cluster_bootstrap_rate_ci(
    rows: list[dict], field: str, seed_salt: str
) -> tuple[float, float] | None:
    """Repository-cluster percentile bootstrap 95% CI (10,000 resamples)."""
    if not rows:
        return None
    by_repo = defaultdict(list)
    for r in rows:
        by_repo[r["repo"]].append(int(r[field]))
    repos = sorted(by_repo.keys())
    if len(repos) < 2:
        return None
    rng = random.Random(f"{BOOTSTRAP_SEED}:{seed_salt}")
    g = len(repos)
    draws = []
    for _ in range(BOOTSTRAP_N):
        num = 0
        den = 0
        for _ in range(g):
            vals = by_repo[repos[rng.randrange(g)]]
            num += sum(vals)
            den += len(vals)
        draws.append(num / den if den else 0.0)
    draws.sort()
    lo_idx = int(0.025 * BOOTSTRAP_N)
    hi_idx = int(0.975 * BOOTSTRAP_N) - 1
    return (round(draws[lo_idx], 6), round(draws[hi_idx], 6))


def summarize_binary(rows: list[dict], field: str, salt: str) -> dict:
    n = len(rows)
    k = sum(int(r[field]) for r in rows)
    rate = (k / n) if n else 0.0
    cp_lo, cp_hi = clopper_pearson_ci(k, n)
    cb = cluster_bootstrap_rate_ci(rows, field, salt)
    by_repo = {}
    grouped = defaultdict(list)
    for r in rows:
        grouped[r["repo"]].append(int(r[field]))
    for repo in sorted(grouped.keys()):
        vals = grouped[repo]
        by_repo[repo] = {"k": sum(vals), "n": len(vals), "rate": round(sum(vals) / len(vals), 6)}
    return {
        "k": k,
        "n": n,
        "rate": round(rate, 6),
        "cp_ci_low": cp_lo,
        "cp_ci_high": cp_hi,
        "cluster_boot_ci_low": cb[0] if cb else None,
        "cluster_boot_ci_high": cb[1] if cb else None,
        "by_repo": by_repo,
    }


def classify_verdict(
    stat: dict,
    static_upper_bound: dict | None = None,
) -> tuple[str, str]:
    """Return (ledger_verdict, operational_gate) per PREREGISTRATION.md."""
    n = stat["n"]
    rate = stat["rate"]
    lo = stat["cp_ci_low"]
    hi = stat["cp_ci_high"]

    gate = "advance" if (n >= MIN_ENRICHED_RUNS and rate >= GATE_THRESHOLD) else "hold"

    if rate >= GATE_THRESHOLD and lo >= GATE_THRESHOLD and n >= MIN_ENRICHED_RUNS:
        return ("supported", gate)
    if rate < GATE_THRESHOLD and hi < GATE_THRESHOLD:
        return ("informative null", gate)
    if (
        static_upper_bound is not None
        and rate < GATE_THRESHOLD
        and static_upper_bound["n"] > 0
        and static_upper_bound["cp_ci_high"] < GATE_THRESHOLD
    ):
        return ("informative null", gate)
    return ("inconclusive", gate)


def quantiles(vals: list[float]) -> dict:
    if not vals:
        return {"mean": 0.0, "median": 0.0, "p90": 0.0, "min": 0.0, "max": 0.0, "sum": 0.0}
    s = sorted(vals)
    p90_idx = min(len(s) - 1, int(math.ceil(0.90 * len(s))) - 1)
    return {
        "mean": round(statistics.fmean(s), 4),
        "median": round(statistics.median(s), 4),
        "p90": round(s[p90_idx], 4),
        "min": round(s[0], 4),
        "max": round(s[-1], 4),
        "sum": round(sum(s), 4),
    }


def analyze(data_dir: str) -> dict:
    with open(os.path.join(data_dir, "static_screen.csv"), encoding="utf-8") as fh:
        static_rows = list(csv.DictReader(fh))
    with open(os.path.join(data_dir, "agent_runs.csv"), encoding="utf-8") as fh:
        agent_rows = list(csv.DictReader(fh))
    ev_path = os.path.join(data_dir, "mechanism_events.csv")
    event_rows = []
    if os.path.isfile(ev_path):
        with open(ev_path, encoding="utf-8") as fh:
            event_rows = list(csv.DictReader(fh))

    static_ok = [r for r in static_rows if r["status"] == "ok"]
    static_clone = [r for r in static_ok if int(r["has_clone_siblings"]) == 1]
    static_dead = [r for r in static_ok if int(r["has_dead_code_in_gold"]) == 1]

    static_summary = {
        "n_pool_total": len(static_rows),
        "n_ok": len(static_ok),
        "n_error": len(static_rows) - len(static_ok),
        "clone_enrichment_rate": summarize_binary(static_ok, "has_clone_siblings", "static_clone"),
        "dead_code_enrichment_rate": summarize_binary(static_ok, "has_dead_code_in_gold", "static_dead"),
        "gold_coedited_clone_overall": summarize_binary(static_ok, "has_gold_coedited_clone", "static_coedit_all"),
        "gold_coedited_clone_given_clone": summarize_binary(static_clone, "has_gold_coedited_clone", "static_coedit_cond"),
        "gold_touches_dead_overall": summarize_binary(static_ok, "gold_touches_dead_code", "static_gtouch_all"),
        "gold_touches_dead_given_dead": summarize_binary(static_dead, "gold_touches_dead_code", "static_gtouch_cond"),
    }

    completed = [r for r in agent_rows if int(r["completed"]) == 1]
    no_timeout = [r for r in completed if int(r["timed_out"]) == 0]
    clone_runs = [r for r in completed if int(r["has_clone_siblings"]) == 1]
    dead_runs = [r for r in completed if int(r["has_dead_code_in_gold"]) == 1]
    coedit_runs = [r for r in clone_runs if int(r["has_gold_coedited_clone"]) == 1]

    m1_primary = summarize_binary(clone_runs, "m1_missed_gold_clone_sibling", "m1_primary")
    m1_verdict, m1_gate = classify_verdict(
        m1_primary,
        static_upper_bound=static_summary["gold_coedited_clone_given_clone"],
    )
    m1_primary["verdict"] = m1_verdict
    m1_primary["stage_a_gate"] = m1_gate

    m2_primary = summarize_binary(dead_runs, "m2_dead_code_distraction", "m2_primary")
    m2_verdict, m2_gate = classify_verdict(m2_primary)
    m2_primary["verdict"] = m2_verdict
    m2_primary["stage_a_gate"] = m2_gate

    m1_secondary = {
        "missed_given_coedited_clone": summarize_binary(coedit_runs, "m1_missed_gold_clone_sibling", "m1_coedit"),
        "wrong_clone_sibling_edit": summarize_binary(clone_runs, "m1_wrong_clone_sibling_edit", "m1_wrong_edit"),
        "wrong_clone_sibling_read": summarize_binary(clone_runs, "m1_wrong_clone_sibling_read", "m1_wrong_read"),
        "any_clone_edit_mismatch": summarize_binary(clone_runs, "m1_any_clone_edit_mismatch", "m1_any_mismatch"),
        "no_timeout_m1_primary": summarize_binary(
            [r for r in no_timeout if int(r["has_clone_siblings"]) == 1],
            "m1_missed_gold_clone_sibling",
            "m1_notimeout",
        ),
    }

    m2_secondary = {
        "m2a_unused_file_read_or_edit_enriched": summarize_binary(dead_runs, "m2a_unused_file_read_or_edit", "m2a_enr"),
        "m2b_dead_symbol_edit_enriched": summarize_binary(dead_runs, "m2b_dead_symbol_edit", "m2b_enr"),
        "m2c_dead_symbol_search_enriched": summarize_binary(dead_runs, "m2c_dead_symbol_search", "m2c_enr"),
        "m2a_unused_file_read_or_edit_all_runs": summarize_binary(completed, "m2a_unused_file_read_or_edit", "m2a_all"),
        "m2_dead_code_distraction_all_runs": summarize_binary(completed, "m2_dead_code_distraction", "m2_all"),
        "no_timeout_m2_primary": summarize_binary(
            [r for r in no_timeout if int(r["has_dead_code_in_gold"]) == 1],
            "m2_dead_code_distraction",
            "m2_notimeout",
        ),
    }

    calibration = {
        "n_selected": len(agent_rows),
        "n_completed": len(completed),
        "n_timed_out": sum(int(r["timed_out"]) for r in completed),
        "n_nonempty_diff": sum(int(r["agent_diff_nonempty"]) for r in completed),
        "wall_seconds": quantiles([float(r["wall_seconds"]) for r in completed]),
        "turns": quantiles([float(r["turns"]) for r in completed]),
        "tool_calls_total": quantiles([float(r["tool_calls_total"]) for r in completed]),
        "tokens_input": quantiles([float(r["tokens_input"]) for r in completed]),
        "tokens_output": quantiles([float(r["tokens_output"]) for r in completed]),
        "tokens_reasoning": quantiles([float(r["tokens_reasoning"]) for r in completed]),
        "tokens_cache_read": quantiles([float(r["tokens_cache_read"]) for r in completed]),
        "cost_reported_total": round(sum(float(r["cost_reported"]) for r in completed), 6),
        "gold_file_precision": quantiles([float(r["gold_file_precision"]) for r in completed]),
        "gold_file_recall": quantiles([float(r["gold_file_recall"]) for r in completed]),
        "gold_file_f1": quantiles([float(r["gold_file_f1"]) for r in completed]),
    }

    event_counts = defaultdict(int)
    for ev in event_rows:
        event_counts[ev["mechanism"]] += 1

    return {
        "study_id": "06-rule-value-trace-screen",
        "gate_threshold": GATE_THRESHOLD,
        "static_screen": static_summary,
        "mechanisms": {
            "m1_clone_siblings": {
                "primary": m1_primary,
                "secondary": m1_secondary,
            },
            "m2_dead_code": {
                "primary": m2_primary,
                "secondary": m2_secondary,
            },
        },
        "calibration": calibration,
        "event_counts": dict(sorted(event_counts.items())),
    }


def render_markdown(summary: dict) -> str:
    st = summary["static_screen"]
    m1 = summary["mechanisms"]["m1_clone_siblings"]["primary"]
    m1s = summary["mechanisms"]["m1_clone_siblings"]["secondary"]
    m2 = summary["mechanisms"]["m2_dead_code"]["primary"]
    m2s = summary["mechanisms"]["m2_dead_code"]["secondary"]
    cal = summary["calibration"]

    def pct(x: float) -> str:
        return f"{100.0 * x:.1f}%"

    def fmt_bin(d: dict) -> str:
        return f"{pct(d['rate'])} ({d['k']}/{d['n']}, 95% CP CI {pct(d['cp_ci_low'])} to {pct(d['cp_ci_high'])})"

    lines = [
        "# Summary: Study 06 rule-value trace screen",
        "",
        "## Primary Stage A mechanism gates (10.0% threshold)",
        "",
        "| Mechanism | Enriched runs | Rate | 95% Clopper-Pearson CI | Cluster boot CI | Operational gate | Ledger verdict |",
        "|---|---|---|---|---|---|---|",
        (
            f"| M1: `clone_siblings` (missed gold clone sibling) | {m1['k']}/{m1['n']} | {pct(m1['rate'])} "
            f"| {pct(m1['cp_ci_low'])} to {pct(m1['cp_ci_high'])} "
            f"| {pct(m1['cluster_boot_ci_low']) + ' to ' + pct(m1['cluster_boot_ci_high']) if m1['cluster_boot_ci_low'] is not None else 'n/a'} "
            f"| **{m1['stage_a_gate']}** | **{m1['verdict']}** |"
        ),
        (
            f"| M2: `dead_code` (distraction: unused file/symbol) | {m2['k']}/{m2['n']} | {pct(m2['rate'])} "
            f"| {pct(m2['cp_ci_low'])} to {pct(m2['cp_ci_high'])} "
            f"| {pct(m2['cluster_boot_ci_low']) + ' to ' + pct(m2['cluster_boot_ci_high']) if m2['cluster_boot_ci_low'] is not None else 'n/a'} "
            f"| **{m2['stage_a_gate']}** | **{m2['verdict']}** |"
        ),
        "",
        "## Static preconditions (Q1, deterministic zero-LLM screen)",
        "",
        f"- Screened pool: {st['n_ok']} ok / {st['n_pool_total']} total ({st['n_error']} errors)",
        f"- `has_clone_siblings`: {fmt_bin(st['clone_enrichment_rate'])}",
        f"- `has_gold_coedited_clone` (overall): {fmt_bin(st['gold_coedited_clone_overall'])}",
        f"- `has_gold_coedited_clone` (given `has_clone_siblings == 1`, exact ceiling for M1): {fmt_bin(st['gold_coedited_clone_given_clone'])}",
        f"- `has_dead_code_in_gold`: {fmt_bin(st['dead_code_enrichment_rate'])}",
        f"- `gold_touches_dead_code` (given `has_dead_code_in_gold == 1`): {fmt_bin(st['gold_touches_dead_given_dead'])}",
        "",
        "## Secondary mechanism diagnostics",
        "",
        f"- M1 missed sibling given `has_gold_coedited_clone == 1`: {fmt_bin(m1s['missed_given_coedited_clone'])}",
        f"- M1 wrong non-gold clone sibling edit: {fmt_bin(m1s['wrong_clone_sibling_edit'])}",
        f"- M1 wrong non-gold clone sibling read: {fmt_bin(m1s['wrong_clone_sibling_read'])}",
        f"- M1 any clone edit mismatch (missed gold OR wrong non-gold): {fmt_bin(m1s['any_clone_edit_mismatch'])}",
        f"- M2a unused-file read/edit (dead-code-enriched): {fmt_bin(m2s['m2a_unused_file_read_or_edit_enriched'])}",
        f"- M2b dead-symbol edit (dead-code-enriched): {fmt_bin(m2s['m2b_dead_symbol_edit_enriched'])}",
        f"- M2c dead-symbol search (dead-code-enriched): {fmt_bin(m2s['m2c_dead_symbol_search_enriched'])}",
        f"- M2a unused-file read/edit (all completed runs): {fmt_bin(m2s['m2a_unused_file_read_or_edit_all_runs'])}",
        "",
        "## Operational calibration (Q3)",
        "",
        f"- Completed runs: {cal['n_completed']} / {cal['n_selected']} (timed out: {cal['n_timed_out']}, non-empty diff: {cal['n_nonempty_diff']})",
        f"- Wall seconds: median {cal['wall_seconds']['median']} s, mean {cal['wall_seconds']['mean']} s, p90 {cal['wall_seconds']['p90']} s",
        f"- Turns: median {cal['turns']['median']}, mean {cal['turns']['mean']}, p90 {cal['turns']['p90']}",
        f"- Tokens (mean per run): input {cal['tokens_input']['mean']:.0f}, output {cal['tokens_output']['mean']:.0f}, reasoning {cal['tokens_reasoning']['mean']:.0f}, cache_read {cal['tokens_cache_read']['mean']:.0f}",
        f"- Reported API cost total: ${cal['cost_reported_total']:.2f}",
        f"- Gold-file localization: mean precision {pct(cal['gold_file_precision']['mean'])}, mean recall {pct(cal['gold_file_recall']['mean'])}, mean F1 {pct(cal['gold_file_f1']['mean'])}",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default=os.path.join(STUDY_DIR, "data"))
    parser.add_argument("--results-dir", default=os.path.join(STUDY_DIR, "results"))
    args = parser.parse_args()

    os.makedirs(args.results_dir, exist_ok=True)
    summary = analyze(args.data_dir)
    json_path = os.path.join(args.results_dir, "summary.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
        fh.write("\n")
    md_path = os.path.join(args.results_dir, "summary.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(render_markdown(summary))
    print(f"Wrote {json_path} and {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
