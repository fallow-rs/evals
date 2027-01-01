#!/usr/bin/env python3
"""Stdlib-only analysis script for Study 07 (07-proven-dead-curve).

Reads committed data/*.csv files, validates all schema and data invariants,
evaluates H1, H2, and H3 against pre-registered decision rules, computes
full observation-window curves across uniform, skewed, and sparse traffic
models, and writes results/summary.json, results/curve.csv, and results/summary.md.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from typing import Dict, List, Optional, Sequence, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from proven_dead_eval import (  # noqa: E402
    MIN_PRODUCTION_CALLS,
    MONTE_CARLO_DRAWS,
    PROVEN_DEAD_MIN_OBSERVED_HOURS,
    RARE_CLASSES,
    TRAFFIC_MODELS,
    WINDOWS_HOURS,
    FunctionRow,
    evaluate_direct_live,
    pool_curve_cells,
    simulate_app_curve,
)

SAFETY_THRESHOLD = 0.02
UPPER_BOUND_SAFE = 0.05
RUNTIME_HIGH_THRESHOLD = 0.05
MIN_PROVEN_DEAD_N = 20
APP_MIN_N = 10


def _parse_bool(val: str) -> bool:
    low = val.strip().lower()
    if low in ("true", "1", "yes"):
        return True
    if low in ("false", "0", "no", ""):
        return False
    raise ValueError(f"Invalid boolean value: {val!r}")


def _parse_int(val: str) -> int:
    return int(val.strip())


def load_data(
    data_dir: str,
) -> Tuple[List[Dict[str, str]], Dict[str, List[FunctionRow]], Dict[str, List[str]], List[Dict[str, str]]]:
    apps_path = os.path.join(data_dir, "apps.csv")
    funcs_path = os.path.join(data_dir, "functions.csv")
    episodes_path = os.path.join(data_dir, "episodes.csv")
    flushes_path = os.path.join(data_dir, "beacon_flushes.csv")

    for p in (apps_path, funcs_path, episodes_path, flushes_path):
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Missing required data file: {p}")

    with open(apps_path, encoding="utf-8", newline="") as fh:
        apps = list(csv.DictReader(fh))
    with open(flushes_path, encoding="utf-8", newline="") as fh:
        flushes = list(csv.DictReader(fh))

    included_apps = [a["app"] for a in apps if a.get("status") == "completed"]
    if not included_apps:
        raise ValueError("No completed apps in apps.csv")

    # Map (app, rel_path, function_name, line) -> {cat: (hits, observed)}
    ep_hits: Dict[Tuple[str, str, str, int], Dict[str, int]] = {}
    ep_obs: Dict[Tuple[str, str, str, int], set] = {}
    cats_by_app: Dict[str, set] = {a: set() for a in included_apps}

    with open(episodes_path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            app = row["app"]
            if app not in cats_by_app:
                continue
            cat = row["category"]
            cats_by_app[app].add(cat)
            key = (app, row["rel_path"], row["function_name"], _parse_int(row["line"]))
            hits = _parse_int(row["hit_count"])
            obs = _parse_bool(row["observed"])
            if hits < 0:
                raise ValueError(f"Negative episode hit_count: {row}")
            if hits > 0:
                ep_hits.setdefault(key, {})[cat] = hits
            if obs or hits > 0:
                ep_obs.setdefault(key, set()).add(cat)

    rows_by_app: Dict[str, List[FunctionRow]] = {a: [] for a in included_apps}
    with open(funcs_path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            app = row["app"]
            if app not in rows_by_app:
                continue
            line = _parse_int(row["line"])
            key = (app, row["rel_path"], row["function_name"], line)
            counts = [
                _parse_int(row["boot_hits"]),
                _parse_int(row["normal_live_hits"]),
                _parse_int(row["heldout_admin_hits"]),
                _parse_int(row["heldout_error_hits"]),
                _parse_int(row["heldout_cron_hits"]),
                _parse_int(row["heldout_shutdown_hits"]),
            ]
            if any(c < 0 for c in counts):
                raise ValueError(f"Negative hit count in functions.csv: {row}")
            rows_by_app[app].append(
                FunctionRow(
                    app=app,
                    rel_path=row["rel_path"],
                    function_name=row["function_name"],
                    line=line,
                    static_prod_unused=_parse_bool(row["static_prod_unused"]),
                    static_prod_strict_unused=_parse_bool(row["static_prod_strict_unused"]),
                    static_default_unused=_parse_bool(row["static_default_unused"]),
                    static_prod_kind=row.get("static_prod_kind", ""),
                    boot_observed=_parse_bool(row["boot_observed"]),
                    boot_hits=counts[0],
                    normal_live_observed=_parse_bool(row["normal_live_observed"]),
                    normal_live_hits=counts[1],
                    heldout_admin_hits=counts[2],
                    heldout_error_hits=counts[3],
                    heldout_cron_hits=counts[4],
                    heldout_shutdown_hits=counts[5],
                    normal_cat_hits=ep_hits.get(key, {}),
                    normal_cat_observed=ep_obs.get(key, set()),
                )
            )

    sorted_cats = {a: sorted(cs) for a, cs in cats_by_app.items()}
    for a in included_apps:
        if not rows_by_app[a]:
            raise ValueError(f"Completed app {a} has zero rows in functions.csv")
        if not sorted_cats[a]:
            raise ValueError(f"Completed app {a} has zero normal categories in episodes.csv")
    return apps, rows_by_app, sorted_cats, flushes


def _find_cell(cells: Sequence[Dict[str, object]], model: str, w_hours: int) -> Dict[str, object]:
    for c in cells:
        if c["model"] == model and int(c["window_hours"]) == w_hours:
            return c
    raise KeyError(f"Missing curve cell ({model}, {w_hours}h)")


def decide_h1(
    direct_pooled: Dict[str, object],
    direct_by_app: Dict[str, Dict[str, object]],
    skewed6_pooled: Dict[str, object],
    skewed6_by_app: Dict[str, Dict[str, object]],
) -> Dict[str, object]:
    d_n = int(direct_pooled["n_proven_dead"])
    d_k = int(direct_pooled["n_proven_dead_false_dead"])
    d_rate = direct_pooled["proven_dead_false_dead_rate"]
    d_lo = direct_pooled["proven_dead_false_dead_ci_low"]
    d_hi = direct_pooled["proven_dead_false_dead_ci_high"]

    s_n = float(skewed6_pooled["mean_gated_n_proven_dead"])
    s_stat = skewed6_pooled["gated_pd_judge_b"]
    s_rate = s_stat["mean"]
    s_lo = s_stat["p025"]
    s_hi = s_stat["p975"]

    # Contradicted check (either direct live Judge A or skewed 6h Judge B)
    any_app_contradicted = False
    for app, d_app in direct_by_app.items():
        if int(d_app["n_proven_dead_false_dead"]) >= 5 and (d_app["proven_dead_false_dead_rate"] or 0.0) > UPPER_BOUND_SAFE:
            any_app_contradicted = True
    for app, s_app in skewed6_by_app.items():
        a_n = float(s_app["mean_n_proven_dead"])
        a_rate = s_app["gated_pd_judge_b"]["mean"]
        if a_rate is not None and (a_n * a_rate) >= 5.0 and a_rate > UPPER_BOUND_SAFE:
            any_app_contradicted = True

    direct_contradicted = (
        d_n > 0 and d_rate is not None and d_lo is not None and d_rate >= SAFETY_THRESHOLD and d_lo > SAFETY_THRESHOLD
    )
    skewed_contradicted = (
        s_n > 0 and s_rate is not None and s_lo is not None and s_rate >= SAFETY_THRESHOLD and s_lo > SAFETY_THRESHOLD
    )

    if direct_contradicted or skewed_contradicted or any_app_contradicted:
        verdict = "contradicted"
    else:
        all_apps_ok = all(
            (d_app["proven_dead_false_dead_rate"] or 0.0) < UPPER_BOUND_SAFE
            for d_app in direct_by_app.values()
            if int(d_app["n_proven_dead"]) >= APP_MIN_N
        ) and all(
            (s_app["gated_pd_judge_b"]["mean"] or 0.0) < UPPER_BOUND_SAFE
            for s_app in skewed6_by_app.values()
            if float(s_app["mean_n_proven_dead"]) >= APP_MIN_N and s_app["gated_pd_judge_b"]["mean"] is not None
        )
        direct_supported = (
            d_n >= MIN_PROVEN_DEAD_N
            and d_rate is not None
            and d_hi is not None
            and d_rate < SAFETY_THRESHOLD
            and d_hi < UPPER_BOUND_SAFE
        )
        skewed_supported = (
            s_n >= MIN_PROVEN_DEAD_N
            and s_rate is not None
            and s_hi is not None
            and s_rate < SAFETY_THRESHOLD
            and s_hi < UPPER_BOUND_SAFE
        )
        verdict = "supported" if (direct_supported and skewed_supported and all_apps_ok) else "inconclusive"

    return {
        "verdict": verdict,
        "direct_n_proven_dead": d_n,
        "direct_n_false_dead": d_k,
        "direct_rate": d_rate,
        "direct_ci_low": d_lo,
        "direct_ci_high": d_hi,
        "skewed_6h_mean_n_proven_dead": s_n,
        "skewed_6h_rate": s_rate,
        "skewed_6h_p025": s_lo,
        "skewed_6h_p975": s_hi,
    }


def decide_h2(
    direct_pooled: Dict[str, object],
    direct_by_app: Dict[str, Dict[str, object]],
    skewed6_pooled: Dict[str, object],
    skewed6_by_app: Dict[str, Dict[str, object]],
) -> Dict[str, object]:
    d_n = int(direct_pooled["n_never_called"])
    d_k = int(direct_pooled["n_never_called_false_cold"])
    d_rate = direct_pooled["runtime_false_cold_rate"]
    d_lo = direct_pooled["runtime_false_cold_ci_low"]
    d_hi = direct_pooled["runtime_false_cold_ci_high"]

    s_stat = skewed6_pooled["gated_rt_judge_b"]
    s_rate = s_stat["mean"]
    s_lo = s_stat["p025"]
    s_hi = s_stat["p975"]

    apps_above_direct = sum(
        1 for d_app in direct_by_app.values() if (d_app["runtime_false_cold_rate"] or 0.0) > RUNTIME_HIGH_THRESHOLD
    )
    apps_above_skewed = sum(
        1 for s_app in skewed6_by_app.values() if (s_app["gated_rt_judge_b"]["mean"] or 0.0) > RUNTIME_HIGH_THRESHOLD
    )
    min_apps_req = min(2, len(direct_by_app))

    if (
        d_rate is not None
        and d_lo is not None
        and s_rate is not None
        and s_lo is not None
        and d_rate > RUNTIME_HIGH_THRESHOLD
        and d_lo > RUNTIME_HIGH_THRESHOLD
        and s_rate > RUNTIME_HIGH_THRESHOLD
        and s_lo > RUNTIME_HIGH_THRESHOLD
        and apps_above_direct >= min_apps_req
        and apps_above_skewed >= min_apps_req
    ):
        verdict = "supported"
    elif (
        d_rate is not None
        and d_hi is not None
        and s_rate is not None
        and s_hi is not None
        and d_rate < SAFETY_THRESHOLD
        and d_hi < RUNTIME_HIGH_THRESHOLD
        and s_rate < SAFETY_THRESHOLD
        and s_hi < RUNTIME_HIGH_THRESHOLD
    ):
        verdict = "contradicted"
    else:
        verdict = "inconclusive"

    return {
        "verdict": verdict,
        "direct_n_never_called": d_n,
        "direct_n_false_cold": d_k,
        "direct_rate": d_rate,
        "direct_ci_low": d_lo,
        "direct_ci_high": d_hi,
        "skewed_6h_rate": s_rate,
        "skewed_6h_p025": s_lo,
        "skewed_6h_p975": s_hi,
        "apps_above_5pct_direct": apps_above_direct,
        "apps_above_5pct_skewed_6h": apps_above_skewed,
    }


def decide_h3(
    direct_pooled: Dict[str, object],
    skewed6_pooled: Dict[str, object],
) -> Dict[str, object]:
    d_n = int(direct_pooled["n_proven_dead"])
    diff = direct_pooled["risk_diff_pd_minus_rt"]
    ci_lo = direct_pooled["risk_diff_ci_low"]
    ci_hi = direct_pooled["risk_diff_ci_high"]
    fisher_p = direct_pooled["fisher_p_two_sided"]

    s_pd = skewed6_pooled["gated_pd_judge_b"]["mean"]
    s_rt = skewed6_pooled["gated_rt_judge_b"]["mean"]
    s_diff = (s_pd - s_rt) if (s_pd is not None and s_rt is not None) else None

    if (
        d_n >= MIN_PROVEN_DEAD_N
        and diff is not None
        and ci_hi is not None
        and fisher_p is not None
        and diff < 0.0
        and ci_hi < 0.0
        and fisher_p < 0.05
        and (s_diff is not None and s_diff < 0.0)
    ):
        verdict = "supported"
    elif (
        d_n >= MIN_PROVEN_DEAD_N
        and diff is not None
        and ci_lo is not None
        and fisher_p is not None
        and diff > 0.0
        and ci_lo > 0.0
        and fisher_p < 0.05
    ):
        verdict = "contradicted"
    else:
        verdict = "inconclusive"

    return {
        "verdict": verdict,
        "direct_n_proven_dead": d_n,
        "direct_risk_diff": diff,
        "direct_ci_low": ci_lo,
        "direct_ci_high": ci_hi,
        "direct_fisher_p_two_sided": fisher_p,
        "skewed_6h_risk_diff": s_diff,
    }


def strip_private_keys(cells: Sequence[Dict[str, object]]) -> List[Dict[str, object]]:
    out = []
    for c in cells:
        out.append({k: v for k, v in c.items() if not k.startswith("_")})
    return out


def pct(val: Optional[float]) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100.0:.2f}%"


def pp(val: Optional[float]) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100.0:+.2f} pp"


def write_curve_csv(
    path: str,
    pooled_cells: Sequence[Dict[str, object]],
    per_app_cells: Dict[str, List[Dict[str, object]]],
) -> None:
    fieldnames = [
        "app",
        "model",
        "window_hours",
        "mean_observed_calls",
        "gates_pass_rate",
        "mean_n_never_called",
        "mean_n_proven_dead",
        "raw_rt_judge_a_mean",
        "raw_rt_judge_b_mean",
        "raw_pd_judge_a_mean",
        "raw_pd_judge_b_mean",
        "gated_rt_judge_a_mean",
        "gated_rt_judge_b_mean",
        "gated_rt_judge_b_p025",
        "gated_rt_judge_b_p975",
        "gated_pd_judge_a_mean",
        "gated_pd_judge_b_mean",
        "gated_pd_judge_b_p025",
        "gated_pd_judge_b_p975",
    ]
    rows_out = list(pooled_cells)
    for app in sorted(per_app_cells.keys()):
        rows_out.extend(per_app_cells[app])

    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for c in rows_out:
            gpr = c.get("gates_pass_rate", c.get("any_app_gates_pass_rate"))
            w.writerow(
                {
                    "app": c["app"],
                    "model": c["model"],
                    "window_hours": c["window_hours"],
                    "mean_observed_calls": round(float(c["mean_observed_calls"]), 1),
                    "gates_pass_rate": round(float(gpr), 4),
                    "mean_n_never_called": round(float(c["mean_n_never_called"]), 1),
                    "mean_n_proven_dead": round(float(c["mean_n_proven_dead"]), 1),
                    "raw_rt_judge_a_mean": c["raw_rt_judge_a"]["mean"],
                    "raw_rt_judge_b_mean": c["raw_rt_judge_b"]["mean"],
                    "raw_pd_judge_a_mean": c["raw_pd_judge_a"]["mean"],
                    "raw_pd_judge_b_mean": c["raw_pd_judge_b"]["mean"],
                    "gated_rt_judge_a_mean": c["gated_rt_judge_a"]["mean"],
                    "gated_rt_judge_b_mean": c["gated_rt_judge_b"]["mean"],
                    "gated_rt_judge_b_p025": c["gated_rt_judge_b"]["p025"],
                    "gated_rt_judge_b_p975": c["gated_rt_judge_b"]["p975"],
                    "gated_pd_judge_a_mean": c["gated_pd_judge_a"]["mean"],
                    "gated_pd_judge_b_mean": c["gated_pd_judge_b"]["mean"],
                    "gated_pd_judge_b_p025": c["gated_pd_judge_b"]["p025"],
                    "gated_pd_judge_b_p975": c["gated_pd_judge_b"]["p975"],
                }
            )


def render_summary_md(summary: Dict[str, object]) -> str:
    lines: List[str] = []
    lines.append("# Study 07 Analysis Summary")
    lines.append("")
    lines.append("## Primary Verdicts")
    lines.append("")
    lines.append("| Hypothesis | Verdict | Direct Live (Judge A) | Skewed 6h Policy (Judge B) |")
    lines.append("|---|---|---|---|")

    h1 = summary["hypotheses"]["H1_proven_dead_safety"]
    h2 = summary["hypotheses"]["H2_runtime_only_false_cold"]
    h3 = summary["hypotheses"]["H3_static_join_reduction"]

    lines.append(
        f"| H1: `get_proven_dead` false-dead < 2% | **{h1['verdict']}** | "
        f"{pct(h1['direct_rate'])} ({h1['direct_n_false_dead']}/{h1['direct_n_proven_dead']}, "
        f"95% CI {pct(h1['direct_ci_low'])} to {pct(h1['direct_ci_high'])}) | "
        f"{pct(h1['skewed_6h_rate'])} (mean N={h1['skewed_6h_mean_n_proven_dead']:.1f}, "
        f"95% MC {pct(h1['skewed_6h_p025'])} to {pct(h1['skewed_6h_p975'])}) |"
    )
    lines.append(
        f"| H2: Runtime-only `never_called` false-cold > 5% | **{h2['verdict']}** | "
        f"{pct(h2['direct_rate'])} ({h2['direct_n_false_cold']}/{h2['direct_n_never_called']}, "
        f"95% CI {pct(h2['direct_ci_low'])} to {pct(h2['direct_ci_high'])}) | "
        f"{pct(h2['skewed_6h_rate'])} (95% MC {pct(h2['skewed_6h_p025'])} to {pct(h2['skewed_6h_p975'])}) |"
    )
    fp = "N/A" if h3["direct_fisher_p_two_sided"] is None else f"{h3['direct_fisher_p_two_sided']:.4g}"
    lines.append(
        f"| H3: Static join reduces false-dead risk | **{h3['verdict']}** | "
        f"{pp(h3['direct_risk_diff'])} (95% CI {pp(h3['direct_ci_low'])} to {pp(h3['direct_ci_high'])}, p={fp}) | "
        f"{pp(h3['skewed_6h_risk_diff'])} |"
    )

    lines.append("")
    lines.append("## Per-Application Direct Live Capture (Judge A)")
    lines.append("")
    lines.append("| App | Observed Fns | Never Called | Runtime False-Cold | Proven Dead | Proven-Dead False-Dead | Untracked Blocked (Held-out Called) |")
    lines.append("|---|---|---|---|---|---|---|")
    for app, d in sorted(summary["direct_live"]["per_app"].items()):
        lines.append(
            f"| `{app}` | {d['n_observed_functions']} | {d['n_never_called']} | "
            f"{d['n_never_called_false_cold']}/{d['n_never_called']} ({pct(d['runtime_false_cold_rate'])}) | "
            f"{d['n_proven_dead']} | "
            f"{d['n_proven_dead_false_dead']}/{d['n_proven_dead']} ({pct(d['proven_dead_false_dead_rate'])}) | "
            f"{d['n_untracked_heldout_called']} |"
        )
    dp = summary["direct_live"]["pooled"]
    lines.append(
        f"| **POOLED** | {dp['n_observed_functions']} | {dp['n_never_called']} | "
        f"{dp['n_never_called_false_cold']}/{dp['n_never_called']} ({pct(dp['runtime_false_cold_rate'])}) | "
        f"{dp['n_proven_dead']} | "
        f"{dp['n_proven_dead_false_dead']}/{dp['n_proven_dead']} ({pct(dp['proven_dead_false_dead_rate'])}) | "
        f"{dp['n_untracked_heldout_called']} |"
    )

    lines.append("")
    lines.append("## Pooled False-Dead Curve Across Observation Windows (Judge B, Raw vs Gated)")
    lines.append("")
    lines.append("| Model | Window (h) | Mean Calls | Gate Pass | Raw Runtime `never_called` | Gated Runtime `never_called` | Raw `proven_dead` | Gated `proven_dead` |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for c in summary["curve"]["pooled"]:
        lines.append(
            f"| {c['model']} | {c['window_hours']} | {c['mean_observed_calls']:,.0f} | "
            f"{pct(c['any_app_gates_pass_rate'])} | "
            f"{pct(c['raw_rt_judge_b']['mean'])} | {pct(c['gated_rt_judge_b']['mean'])} | "
            f"{pct(c['raw_pd_judge_b']['mean'])} | {pct(c['gated_pd_judge_b']['mean'])} |"
        )

    lines.append("")
    lines.append("## Rare-Path Class Breakdown (Direct Live Capture, Pooled)")
    lines.append("")
    lines.append("| Rare-Path Class | Runtime `never_called` False-Cold | `get_proven_dead` False-Dead | Blocked by `file_not_observed` |")
    lines.append("|---|---|---|---|")
    for rc in RARE_CLASSES:
        lines.append(
            f"| `{rc}` | {dp['rare_breakdown_runtime_never_called'][rc]} | "
            f"{dp['rare_breakdown_proven_dead'][rc]} | "
            f"{dp['rare_breakdown_untracked_blocked'][rc]} |"
        )

    return "\n".join(lines) + "\n"


def run_analysis(data_dir: str, results_dir: str) -> Dict[str, object]:
    apps_meta, rows_by_app, cats_by_app, flushes = load_data(data_dir)
    all_rows = [r for app in sorted(rows_by_app.keys()) for r in rows_by_app[app]]

    # Primary static_mode = "prod"
    direct_per_app = {
        app: evaluate_direct_live(rows_by_app[app], static_mode="prod", assume_gates_pass=True)
        for app in sorted(rows_by_app.keys())
    }
    direct_pooled = evaluate_direct_live(all_rows, static_mode="prod", assume_gates_pass=True)

    # Sensitivity modes on direct live capture
    sens_prod_strict = evaluate_direct_live(all_rows, static_mode="prod_strict", assume_gates_pass=True)
    sens_default = evaluate_direct_live(all_rows, static_mode="default", assume_gates_pass=True)

    # Traffic-model curves (prod static mode)
    per_app_curve_raw: Dict[str, List[Dict[str, object]]] = {}
    for app in sorted(rows_by_app.keys()):
        per_app_curve_raw[app] = simulate_app_curve(
            app, rows_by_app[app], cats_by_app[app], static_mode="prod", draws=MONTE_CARLO_DRAWS
        )
    pooled_curve = pool_curve_cells(per_app_curve_raw)

    skewed6_pooled = _find_cell(pooled_curve, "skewed", 6)
    skewed6_by_app = {
        app: _find_cell(per_app_curve_raw[app], "skewed", 6)
        for app in sorted(per_app_curve_raw.keys())
    }

    h1 = decide_h1(direct_pooled, direct_per_app, skewed6_pooled, skewed6_by_app)
    h2 = decide_h2(direct_pooled, direct_per_app, skewed6_pooled, skewed6_by_app)
    h3 = decide_h3(direct_pooled, skewed6_pooled)

    per_app_curve_clean = {app: strip_private_keys(cells) for app, cells in per_app_curve_raw.items()}

    summary: Dict[str, object] = {
        "study_id": "07-proven-dead-curve",
        "policy_constants": {
            "min_production_calls": MIN_PRODUCTION_CALLS,
            "min_observed_hours": PROVEN_DEAD_MIN_OBSERVED_HOURS,
            "windows_hours": list(WINDOWS_HOURS),
            "traffic_models": list(TRAFFIC_MODELS),
            "monte_carlo_draws": MONTE_CARLO_DRAWS,
            "safety_threshold": SAFETY_THRESHOLD,
        },
        "apps": apps_meta,
        "flush_count": len(flushes),
        "hypotheses": {
            "H1_proven_dead_safety": h1,
            "H2_runtime_only_false_cold": h2,
            "H3_static_join_reduction": h3,
        },
        "direct_live": {
            "pooled": direct_pooled,
            "per_app": direct_per_app,
        },
        "sensitivities": {
            "prod_strict_exact_line": {
                "n_proven_dead": sens_prod_strict["n_proven_dead"],
                "n_proven_dead_false_dead": sens_prod_strict["n_proven_dead_false_dead"],
                "proven_dead_false_dead_rate": sens_prod_strict["proven_dead_false_dead_rate"],
                "proven_dead_false_dead_ci_low": sens_prod_strict["proven_dead_false_dead_ci_low"],
                "proven_dead_false_dead_ci_high": sens_prod_strict["proven_dead_false_dead_ci_high"],
            },
            "default_non_production_flag": {
                "n_proven_dead": sens_default["n_proven_dead"],
                "n_proven_dead_false_dead": sens_default["n_proven_dead_false_dead"],
                "proven_dead_false_dead_rate": sens_default["proven_dead_false_dead_rate"],
                "proven_dead_false_dead_ci_low": sens_default["proven_dead_false_dead_ci_low"],
                "proven_dead_false_dead_ci_high": sens_default["proven_dead_false_dead_ci_high"],
            },
        },
        "curve": {
            "pooled": pooled_curve,
            "per_app": per_app_curve_clean,
        },
    }

    os.makedirs(results_dir, exist_ok=True)
    with open(os.path.join(results_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
        fh.write("\n")

    write_curve_csv(os.path.join(results_dir, "curve.csv"), pooled_curve, per_app_curve_clean)

    with open(os.path.join(results_dir, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(render_summary_md(summary))

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze Study 07 data.")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--results-dir", required=True)
    args = parser.parse_args()
    summary = run_analysis(args.data_dir, args.results_dir)
    for k, v in summary["hypotheses"].items():
        print(f"{k}: {v['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
