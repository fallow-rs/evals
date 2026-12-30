#!/usr/bin/env python3
"""Analyze Study 04 mutation survivor base rate data (Python 3.10+ stdlib only).

Reads data/commits.csv, data/files.csv, and data/mutants.csv and computes:
  - H1: Paired within-commit line-level survivor rate difference (fixed - control)
  - H2: Paired within-commit Fact (a) hit rate vs exact Rao-Blackwellized
        without-replacement size-matched random-line hit rate
  - H3: Paired within-commit mutant-level survivor rate difference (fixed - control)
  - Project-cluster bootstrap 95% CIs (B = 10,000, seed 20261230)
  - Two-sided project-cluster sign-flip permutation p-values + Holm-Bonferroni
  - Pre-registered diagnostic and sensitivity breakdowns

Usage:
  python3 studies/04-mutation-base-rate/scripts/analyze.py \
    --data-dir studies/04-mutation-base-rate/data \
    --results-dir studies/04-mutation-base-rate/results
"""

import argparse
import csv
import json
import math
import os
import random
import sys
from collections import Counter, defaultdict

STUDY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA_DIR = os.path.join(STUDY_DIR, "data")
DEFAULT_RESULTS_DIR = os.path.join(STUDY_DIR, "results")

BOOTSTRAP_B = 10_000
PERM_B = 10_000
EXACT_SIGNFLIP_MAX_PROJECTS = 14
SEED = 20261230
EQUIV_BOUND = 0.05
ALPHA = 0.05


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def percentile(sorted_vals, pct):
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    idx = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return sorted_vals[lo]
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def wilson_ci(hits, total, z=1.959963984540054):
    if total <= 0:
        return {"rate": None, "ci_low": None, "ci_high": None}
    p = hits / total
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    margin = (z * math.sqrt((p * (1.0 - p)) / total + (z * z) / (4.0 * total * total))) / denom
    return {
        "rate": p,
        "ci_low": max(0.0, center - margin),
        "ci_high": min(1.0, center + margin),
    }


def hypergeom_hit_prob(m_decided, h_flagged, k_fixed):
    """Exact probability that drawing k_fixed lines without replacement from m_decided
    (containing h_flagged flagged lines) hits at least one flagged line."""
    if k_fixed <= 0:
        return 0.0
    if m_decided < k_fixed:
        return None
    non_flagged = m_decided - h_flagged
    if non_flagged < k_fixed:
        return 1.0
    no_hit = math.comb(non_flagged, k_fixed) / math.comb(m_decided, k_fixed)
    return 1.0 - no_hit


def compute_commit_metrics(commit_rows, file_rows):
    files_by_commit = defaultdict(list)
    for fr in file_rows:
        f_dec = int(fr["fixed_decided_lines"])
        c_dec = int(fr["ctrl_decided_lines"])
        if f_dec >= 1 and c_dec >= 1:
            files_by_commit[(fr["project"], fr["sha"])].append(fr)

    records = []
    for cr in commit_rows:
        if cr["status"] != "eligible":
            continue
        key = (cr["project"], cr["sha"])
        frows = files_by_commit.get(key, [])
        if not frows:
            continue

        # H1: file-composition-weighted line-level survivor rate
        k_sum = sum(int(r["fixed_decided_lines"]) for r in frows)
        h_fix_sum = sum(int(r["fixed_flagged_lines"]) for r in frows)
        p_fix = h_fix_sum / k_sum
        p_ctrl = (
            sum(
                int(r["fixed_decided_lines"])
                * (int(r["ctrl_flagged_lines"]) / int(r["ctrl_decided_lines"]))
                for r in frows
            )
            / k_sum
        )

        # H2: exact without-replacement size-matched commit hit rate
        y_fix = 1.0 if h_fix_sum >= 1 else 0.0
        h2_ok = all(int(r["ctrl_decided_lines"]) >= int(r["fixed_decided_lines"]) for r in frows)
        if h2_ok:
            no_hit_prod = 1.0
            for r in frows:
                hp = hypergeom_hit_prob(
                    int(r["ctrl_decided_lines"]),
                    int(r["ctrl_flagged_lines"]),
                    int(r["fixed_decided_lines"]),
                )
                no_hit_prod *= 1.0 - hp
            y_ctrl = 1.0 - no_hit_prod
        else:
            y_ctrl = None

        # With-replacement H2 sensitivity (defined for all H1-eligible commits)
        wr_no_hit_prod = 1.0
        for r in frows:
            p_file_ctrl = int(r["ctrl_flagged_lines"]) / int(r["ctrl_decided_lines"])
            wr_no_hit_prod *= (1.0 - p_file_ctrl) ** int(r["fixed_decided_lines"])
        y_ctrl_wr = 1.0 - wr_no_hit_prod

        # H3: file-mutant-count-weighted mutant-level survivor rate
        t_fix_sum = sum(int(r["fixed_decided_mutants"]) for r in frows)
        u_fix_sum = sum(int(r["fixed_flagged_mutants"]) for r in frows)
        q_fix = u_fix_sum / t_fix_sum
        q_ctrl = (
            sum(
                int(r["fixed_decided_mutants"])
                * (int(r["ctrl_flagged_mutants"]) / int(r["ctrl_decided_mutants"]))
                for r in frows
            )
            / t_fix_sum
        )

        # Diagnostics: covered survivor rate (survived / (survived + killed)), uncovered rate, mutant density
        fix_surv = sum(int(r["fixed_survived_mutants"]) for r in frows)
        fix_nocov = sum(int(r["fixed_no_coverage_mutants"]) for r in frows)
        fix_kill = sum(int(r["fixed_killed_mutants"]) for r in frows)
        ctrl_surv = sum(int(r["ctrl_survived_mutants"]) for r in frows)
        ctrl_nocov = sum(int(r["ctrl_no_coverage_mutants"]) for r in frows)
        ctrl_kill = sum(int(r["ctrl_killed_mutants"]) for r in frows)
        ctrl_dec_lines = sum(int(r["ctrl_decided_lines"]) for r in frows)
        ctrl_dec_muts = sum(int(r["ctrl_decided_mutants"]) for r in frows)

        # File-weighted covered survivor rate (only files with >=1 covered mutant on both arms)
        cov_files = [
            r
            for r in frows
            if (int(r["fixed_survived_mutants"]) + int(r["fixed_killed_mutants"])) >= 1
            and (int(r["ctrl_survived_mutants"]) + int(r["ctrl_killed_mutants"])) >= 1
        ]
        if cov_files:
            cov_w_sum = sum(
                int(r["fixed_survived_mutants"]) + int(r["fixed_killed_mutants"]) for r in cov_files
            )
            cov_fix_rate = (
                sum(int(r["fixed_survived_mutants"]) for r in cov_files) / cov_w_sum
            )
            cov_ctrl_rate = (
                sum(
                    (int(r["fixed_survived_mutants"]) + int(r["fixed_killed_mutants"]))
                    * (
                        int(r["ctrl_survived_mutants"])
                        / (int(r["ctrl_survived_mutants"]) + int(r["ctrl_killed_mutants"]))
                    )
                    for r in cov_files
                )
                / cov_w_sum
            )
        else:
            cov_fix_rate = None
            cov_ctrl_rate = None

        nocov_fix_rate = fix_nocov / t_fix_sum
        nocov_ctrl_rate = (
            sum(
                int(r["fixed_decided_mutants"])
                * (int(r["ctrl_no_coverage_mutants"]) / int(r["ctrl_decided_mutants"]))
                for r in frows
            )
            / t_fix_sum
        )

        records.append(
            {
                "project": cr["project"],
                "sha": cr["sha"],
                "runner": cr["runner"],
                "fact_c": cr["fact_c"],
                "paired_files": len(frows),
                "fixed_decided_lines": k_sum,
                "ctrl_decided_lines": ctrl_dec_lines,
                "fixed_decided_mutants": t_fix_sum,
                "ctrl_decided_mutants": ctrl_dec_muts,
                "p_fix": p_fix,
                "p_ctrl": p_ctrl,
                "delta_line": p_fix - p_ctrl,
                "h2_eligible": h2_ok,
                "y_fix": y_fix,
                "y_ctrl": y_ctrl,
                "delta_hit": (y_fix - y_ctrl) if h2_ok else None,
                "y_ctrl_wr": y_ctrl_wr,
                "delta_hit_wr": y_fix - y_ctrl_wr,
                "q_fix": q_fix,
                "q_ctrl": q_ctrl,
                "delta_mut": q_fix - q_ctrl,
                "cov_fix_rate": cov_fix_rate,
                "cov_ctrl_rate": cov_ctrl_rate,
                "delta_cov": (
                    cov_fix_rate - cov_ctrl_rate
                    if cov_fix_rate is not None and cov_ctrl_rate is not None
                    else None
                ),
                "nocov_fix_rate": nocov_fix_rate,
                "nocov_ctrl_rate": nocov_ctrl_rate,
                "delta_nocov": nocov_fix_rate - nocov_ctrl_rate,
                "fixed_mut_per_line": t_fix_sum / k_sum,
                "ctrl_mut_per_line": ctrl_dec_muts / ctrl_dec_lines,
                "fix_surv": fix_surv,
                "fix_nocov": fix_nocov,
                "fix_kill": fix_kill,
                "ctrl_surv": ctrl_surv,
                "ctrl_nocov": ctrl_nocov,
                "ctrl_kill": ctrl_kill,
            }
        )
    return records


def paired_cluster_inference(records, fix_key, ctrl_key, delta_key, seed=SEED):
    valid = [r for r in records if r[delta_key] is not None]
    n_commits = len(valid)
    by_proj = defaultdict(list)
    for r in valid:
        by_proj[r["project"]].append(r)
    projects = sorted(by_proj.keys())
    n_projects = len(projects)
    if n_commits == 0:
        return {
            "n_commits": 0,
            "n_projects": 0,
            "fixed_mean": None,
            "control_mean": None,
            "diff": None,
            "diff_ci_low": None,
            "diff_ci_high": None,
            "lift": None,
            "lift_ci_low": None,
            "lift_ci_high": None,
            "p_twosided": None,
            "project_weighted_diff": None,
            "diff_sd": None,
        }

    fixed_mean = sum(r[fix_key] for r in valid) / n_commits
    control_mean = sum(r[ctrl_key] for r in valid) / n_commits
    diff = sum(r[delta_key] for r in valid) / n_commits
    lift = (fixed_mean / control_mean) if control_mean > 0 else None
    if n_commits > 1:
        diff_sd = math.sqrt(sum((r[delta_key] - diff) ** 2 for r in valid) / (n_commits - 1))
    else:
        diff_sd = 0.0

    proj_stats = []
    for p in projects:
        rs = by_proj[p]
        proj_stats.append(
            (
                len(rs),
                sum(r[fix_key] for r in rs),
                sum(r[ctrl_key] for r in rs),
                sum(r[delta_key] for r in rs),
            )
        )
    proj_weighted_diff = sum(d / n for n, _, _, d in proj_stats) / n_projects

    # Project-cluster bootstrap (B = 10,000)
    rng = random.Random(seed)
    boot_diffs = []
    boot_lifts = []
    for _ in range(BOOTSTRAP_B):
        n_sum = 0
        f_sum = 0.0
        c_sum = 0.0
        d_sum = 0.0
        for _ in range(n_projects):
            pn, pf, pc, pd = proj_stats[rng.randrange(n_projects)]
            n_sum += pn
            f_sum += pf
            c_sum += pc
            d_sum += pd
        boot_diffs.append(d_sum / n_sum)
        if c_sum > 0:
            boot_lifts.append(f_sum / c_sum)
    boot_diffs.sort()
    boot_lifts.sort()

    # Two-sided project-cluster sign-flip permutation test
    obs_abs = abs(diff)
    tol = 1e-12
    proj_d_sums = [pd for _, _, _, pd in proj_stats]
    if n_projects <= EXACT_SIGNFLIP_MAX_PROJECTS:
        extreme = 0
        total_perms = 1 << n_projects
        for mask in range(total_perms):
            s = 0.0
            for j, pd in enumerate(proj_d_sums):
                s += pd if (mask & (1 << j)) else -pd
            if abs(s / n_commits) >= obs_abs - tol:
                extreme += 1
        p_twosided = extreme / total_perms
        perm_mode = f"exact ({total_perms})"
    else:
        rng_p = random.Random(seed + 1)
        extreme = 0
        for _ in range(PERM_B):
            s = 0.0
            for pd in proj_d_sums:
                s += pd if rng_p.getrandbits(1) else -pd
            if abs(s / n_commits) >= obs_abs - tol:
                extreme += 1
        p_twosided = (extreme + 1) / (PERM_B + 1)
        perm_mode = f"monte_carlo ({PERM_B})"

    return {
        "n_commits": n_commits,
        "n_projects": n_projects,
        "fixed_mean": fixed_mean,
        "control_mean": control_mean,
        "diff": diff,
        "diff_ci_low": percentile(boot_diffs, 2.5),
        "diff_ci_high": percentile(boot_diffs, 97.5),
        "lift": lift,
        "lift_ci_low": percentile(boot_lifts, 2.5) if len(boot_lifts) == BOOTSTRAP_B else None,
        "lift_ci_high": percentile(boot_lifts, 97.5) if len(boot_lifts) == BOOTSTRAP_B else None,
        "p_twosided": p_twosided,
        "perm_mode": perm_mode,
        "project_weighted_diff": proj_weighted_diff,
        "diff_sd": diff_sd,
    }


def holm_bonferroni(p_map):
    ordered = sorted(p_map.items(), key=lambda kv: (1.0 if kv[1] is None else kv[1], kv[0]))
    m = len(ordered)
    adjusted = {}
    running_max = 0.0
    for idx, (k, p) in enumerate(ordered):
        if p is None:
            adjusted[k] = None
            continue
        adj = min(1.0, (m - idx) * p)
        running_max = max(running_max, adj)
        adjusted[k] = running_max
    return adjusted


def classify_verdict(stats, p_holm):
    if stats["n_commits"] == 0 or stats["diff"] is None:
        return "inconclusive"
    diff = stats["diff"]
    lo = stats["diff_ci_low"]
    hi = stats["diff_ci_high"]
    if diff > 0 and lo > 0 and p_holm is not None and p_holm < ALPHA:
        return "supported"
    if diff < 0 and hi < 0 and p_holm is not None and p_holm < ALPHA:
        return "contradicted"
    if lo > -EQUIV_BOUND and hi < EQUIV_BOUND:
        return "informative null"
    return "inconclusive"


def validate_consistency(commit_rows, file_rows, mutant_rows):
    """Cross-check data/commits.csv, data/files.csv, and data/mutants.csv invariants."""
    files_by_commit = defaultdict(list)
    for fr in file_rows:
        files_by_commit[(fr["project"], fr["sha"])].append(fr)

    muts_by_file_arm = defaultdict(list)
    for mr in mutant_rows:
        muts_by_file_arm[(mr["project"], mr["sha"], mr["file"], mr["arm"])].append(mr)

    for cr in commit_rows:
        if cr["status"] != "eligible":
            continue
        key = (cr["project"], cr["sha"])
        frows = files_by_commit.get(key, [])
        if len(frows) != int(cr["paired_files"]):
            raise ValueError(f"paired_files mismatch for {key}: {len(frows)} vs {cr['paired_files']}")
        for col in (
            "fixed_decided_lines",
            "fixed_flagged_lines",
            "ctrl_decided_lines",
            "ctrl_flagged_lines",
            "fixed_decided_mutants",
            "fixed_flagged_mutants",
            "ctrl_decided_mutants",
            "ctrl_flagged_mutants",
        ):
            s = sum(int(r[col]) for r in frows)
            if s != int(cr[col]):
                raise ValueError(f"{col} sum mismatch for {key}: {s} vs {cr[col]}")

    if mutant_rows:
        for fr in file_rows:
            for arm, prefix in (("fixed", "fixed"), ("control", "ctrl")):
                ms = muts_by_file_arm.get((fr["project"], fr["sha"], fr["file"], arm), [])
                dec = sum(1 for m in ms if m["status"] in ("survived", "no_coverage", "killed", "timeout"))
                flg = sum(1 for m in ms if m["status"] in ("survived", "no_coverage"))
                if dec != int(fr[f"{prefix}_decided_mutants"]) or flg != int(fr[f"{prefix}_flagged_mutants"]):
                    raise ValueError(
                        f"mutants.csv mismatch for {(fr['project'], fr['sha'], fr['file'], arm)}: "
                        f"dec={dec} vs {fr[f'{prefix}_decided_mutants']}, flg={flg} vs {fr[f'{prefix}_flagged_mutants']}"
                    )


def fmt_pct(val):
    return "n/a" if val is None else f"{val * 100:.1f}%"


def fmt_pp(val):
    if val is None:
        return "n/a"
    sign = "+" if val >= 0 else ""
    return f"{sign}{val * 100:.1f} pp"


def fmt_ratio(val):
    return "n/a" if val is None else f"{val:.2f}x"


def render_markdown(summary):
    lines = [
        "# Study 04 Summary: Mutation survivor base rate",
        "",
        "Generated by `scripts/analyze.py`.",
        "",
        "## Corpus accounting",
        "",
        f"- Projects in manifests: {summary['corpus']['projects_total']}",
        f"- Selected commits: {summary['corpus']['commits_selected']}",
        f"- Eligible paired commits (H1/H3): {summary['corpus']['commits_eligible']} across {summary['corpus']['projects_eligible']} projects",
        f"- H2-eligible commits (m_f >= k_f for all paired files): {summary['corpus']['commits_h2_eligible']}",
        f"- Confirmed Fact (c) `fail-to-pass` eligible commits: {summary['corpus']['commits_fail_to_pass']}",
        "",
        "## Confirmatory hypotheses (Holm-Bonferroni across H1, H2, H3)",
        "",
        "| Hypothesis | N commits (projects) | Fixed mean | Control mean | Diff (95% CI) | Lift (95% CI) | Raw p | Holm p | Verdict |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for hid in ("H1_line_survivor_diff", "H2_commit_hit_diff", "H3_mutant_survivor_diff"):
        h = summary["hypotheses"][hid]
        ci_str = f"{fmt_pp(h['diff_ci_low'])} to {fmt_pp(h['diff_ci_high'])}"
        lift_ci = (
            f"{fmt_ratio(h['lift_ci_low'])} to {fmt_ratio(h['lift_ci_high'])}"
            if h["lift_ci_low"] is not None
            else "n/a"
        )
        p_raw = f"{h['p_twosided']:.4f}" if h["p_twosided"] is not None else "n/a"
        p_adj = f"{h['p_holm']:.4f}" if h["p_holm"] is not None else "n/a"
        lines.append(
            f"| `{hid}` | {h['n_commits']} ({h['n_projects']}) | {fmt_pct(h['fixed_mean'])} | "
            f"{fmt_pct(h['control_mean'])} | {fmt_pp(h['diff'])} ({ci_str}) | "
            f"{fmt_ratio(h['lift'])} ({lift_ci}) | {p_raw} | {p_adj} | **{h['verdict']}** |"
        )
    lines.append("")
    lines.append("## Pre-registered diagnostics (non-confirmatory)")
    lines.append("")
    diag = summary["diagnostics"]
    for label, obj in (
        ("Fact (c) `fail-to-pass` H1 (line)", diag["fail_to_pass"]["H1_line_survivor_diff"]),
        ("Fact (c) `fail-to-pass` H2 (commit hit)", diag["fail_to_pass"]["H2_commit_hit_diff"]),
        ("Fact (c) `fail-to-pass` H3 (mutant)", diag["fail_to_pass"]["H3_mutant_survivor_diff"]),
        ("Covered-only survivor rate (`survived / (survived+killed)`)", diag["covered_survivor_diff"]),
        ("Uncovered rate (`no_coverage / decided`)", diag["uncovered_rate_diff"]),
        ("H2 with-replacement sensitivity (all H1 commits)", diag["h2_with_replacement"]),
    ):
        ci_str = f"{fmt_pp(obj['diff_ci_low'])} to {fmt_pp(obj['diff_ci_high'])}"
        lines.append(
            f"- **{label}** (N={obj['n_commits']}, {obj['n_projects']} projects): "
            f"fixed {fmt_pct(obj['fixed_mean'])} vs control {fmt_pct(obj['control_mean'])}, "
            f"diff {fmt_pp(obj['diff'])} (95% CI {ci_str}), lift {fmt_ratio(obj['lift'])}"
        )
    md = diag["mutant_density"]
    lines.append(
        f"- **Mutant density (decided mutants / decided line)**: "
        f"fixed mean {md['fixed_mean']:.2f} vs control mean {md['control_mean']:.2f} "
        f"(paired diff {md['diff']:+.2f})"
    )
    lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Analyze Study 04 mutation base rate.")
    parser.add_argument("--data-dir", default=DEFAULT_DATA_DIR)
    parser.add_argument("--results-dir", default=DEFAULT_RESULTS_DIR)
    args = parser.parse_args()

    projects_path = os.path.join(args.data_dir, "projects.csv")
    commits_path = os.path.join(args.data_dir, "commits.csv")
    files_path = os.path.join(args.data_dir, "files.csv")
    mutants_path = os.path.join(args.data_dir, "mutants.csv")

    project_rows = read_csv(projects_path) if os.path.isfile(projects_path) else []
    commit_rows = read_csv(commits_path)
    file_rows = read_csv(files_path)
    mutant_rows = read_csv(mutants_path) if os.path.isfile(mutants_path) else []

    validate_consistency(commit_rows, file_rows, mutant_rows)
    records = compute_commit_metrics(commit_rows, file_rows)

    h1 = paired_cluster_inference(records, "p_fix", "p_ctrl", "delta_line", seed=SEED)
    h2 = paired_cluster_inference(records, "y_fix", "y_ctrl", "delta_hit", seed=SEED)
    h3 = paired_cluster_inference(records, "q_fix", "q_ctrl", "delta_mut", seed=SEED)

    p_holm_map = holm_bonferroni(
        {
            "H1_line_survivor_diff": h1["p_twosided"],
            "H2_commit_hit_diff": h2["p_twosided"],
            "H3_mutant_survivor_diff": h3["p_twosided"],
        }
    )
    hypotheses = {}
    for hid, stats in (
        ("H1_line_survivor_diff", h1),
        ("H2_commit_hit_diff", h2),
        ("H3_mutant_survivor_diff", h3),
    ):
        ph = p_holm_map[hid]
        hypotheses[hid] = {
            **stats,
            "p_holm": ph,
            "verdict": classify_verdict(stats, ph),
        }

    # Diagnostics
    f2p = [r for r in records if r["fact_c"] == "fail-to-pass"]
    by_runner = {}
    for runner in sorted({r["runner"] for r in records}):
        sub = [r for r in records if r["runner"] == runner]
        by_runner[runner] = {
            "H1_line_survivor_diff": paired_cluster_inference(sub, "p_fix", "p_ctrl", "delta_line", seed=SEED),
            "H2_commit_hit_diff": paired_cluster_inference(sub, "y_fix", "y_ctrl", "delta_hit", seed=SEED),
            "H3_mutant_survivor_diff": paired_cluster_inference(sub, "q_fix", "q_ctrl", "delta_mut", seed=SEED),
        }

    if records:
        fix_dens = sum(r["fixed_mut_per_line"] for r in records) / len(records)
        ctrl_dens = sum(r["ctrl_mut_per_line"] for r in records) / len(records)
        dens_diff = fix_dens - ctrl_dens
    else:
        fix_dens = ctrl_dens = dens_diff = 0.0

    # Operator breakdown on decided mutants
    op_counts = defaultdict(lambda: {"fixed_dec": 0, "fixed_flg": 0, "ctrl_dec": 0, "ctrl_flg": 0})
    for m in mutant_rows:
        st = m["status"]
        if st not in ("survived", "no_coverage", "killed", "timeout"):
            continue
        op = m["operator"]
        prefix = "fixed" if m["arm"] == "fixed" else "ctrl"
        op_counts[op][f"{prefix}_dec"] += 1
        if st in ("survived", "no_coverage"):
            op_counts[op][f"{prefix}_flg"] += 1

    operator_summary = {}
    for op in sorted(op_counts.keys()):
        c = op_counts[op]
        operator_summary[op] = {
            **c,
            "fixed_rate": (c["fixed_flg"] / c["fixed_dec"]) if c["fixed_dec"] else None,
            "ctrl_rate": (c["ctrl_flg"] / c["ctrl_dec"]) if c["ctrl_dec"] else None,
        }

    # Per-project summary
    per_project = {}
    by_proj = defaultdict(list)
    for r in records:
        by_proj[r["project"]].append(r)
    for p in sorted(by_proj.keys()):
        rs = by_proj[p]
        h2_rs = [r for r in rs if r["h2_eligible"]]
        per_project[p] = {
            "runner": rs[0]["runner"],
            "n_commits": len(rs),
            "n_h2_commits": len(h2_rs),
            "fixed_line_mean": sum(r["p_fix"] for r in rs) / len(rs),
            "ctrl_line_mean": sum(r["p_ctrl"] for r in rs) / len(rs),
            "delta_line_mean": sum(r["delta_line"] for r in rs) / len(rs),
            "fixed_hit_mean": (sum(r["y_fix"] for r in h2_rs) / len(h2_rs)) if h2_rs else None,
            "ctrl_hit_mean": (sum(r["y_ctrl"] for r in h2_rs) / len(h2_rs)) if h2_rs else None,
            "delta_hit_mean": (sum(r["delta_hit"] for r in h2_rs) / len(h2_rs)) if h2_rs else None,
            "fixed_mut_mean": sum(r["q_fix"] for r in rs) / len(rs),
            "ctrl_mut_mean": sum(r["q_ctrl"] for r in rs) / len(rs),
            "delta_mut_mean": sum(r["delta_mut"] for r in rs) / len(rs),
        }

    excl_counts = dict(sorted(Counter(r["exclusion_reason"] for r in commit_rows if r["status"] != "eligible").items()))
    fact_c_counts = dict(sorted(Counter(r["fact_c"] for r in commit_rows if r["status"] == "eligible").items()))
    fixed_hits_all = sum(1 for r in records if r["y_fix"] >= 0.5)

    summary = {
        "schema_version": 1,
        "study_id": "04-mutation-base-rate",
        "parameters": {
            "bootstrap_b": BOOTSTRAP_B,
            "perm_b": PERM_B,
            "seed": SEED,
            "equivalence_bound": EQUIV_BOUND,
            "alpha": ALPHA,
        },
        "corpus": {
            "projects_total": len(project_rows),
            "commits_selected": len(commit_rows),
            "commits_eligible": len(records),
            "projects_eligible": len(by_proj),
            "commits_h2_eligible": sum(1 for r in records if r["h2_eligible"]),
            "commits_fail_to_pass": len(f2p),
            "exclusion_reasons": excl_counts,
            "fact_c_verdicts_eligible": fact_c_counts,
            "fixed_hit_all_eligible": {
                "hits": fixed_hits_all,
                "total": len(records),
                **wilson_ci(fixed_hits_all, len(records)),
            },
        },
        "hypotheses": hypotheses,
        "diagnostics": {
            "fail_to_pass": {
                "H1_line_survivor_diff": paired_cluster_inference(f2p, "p_fix", "p_ctrl", "delta_line", seed=SEED),
                "H2_commit_hit_diff": paired_cluster_inference(f2p, "y_fix", "y_ctrl", "delta_hit", seed=SEED),
                "H3_mutant_survivor_diff": paired_cluster_inference(f2p, "q_fix", "q_ctrl", "delta_mut", seed=SEED),
            },
            "covered_survivor_diff": paired_cluster_inference(
                records, "cov_fix_rate", "cov_ctrl_rate", "delta_cov", seed=SEED
            ),
            "uncovered_rate_diff": paired_cluster_inference(
                records, "nocov_fix_rate", "nocov_ctrl_rate", "delta_nocov", seed=SEED
            ),
            "h2_with_replacement": paired_cluster_inference(
                records, "y_fix", "y_ctrl_wr", "delta_hit_wr", seed=SEED
            ),
            "by_runner": by_runner,
            "mutant_density": {
                "fixed_mean": fix_dens,
                "control_mean": ctrl_dens,
                "diff": dens_diff,
            },
            "operators": operator_summary,
        },
        "per_project": per_project,
    }

    os.makedirs(args.results_dir, exist_ok=True)
    with open(os.path.join(args.results_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
        fh.write("\n")
    with open(os.path.join(args.results_dir, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(render_markdown(summary))

    print(
        f"OK: analyzed {len(records)} eligible commits ({len(by_proj)} projects); "
        f"H1={hypotheses['H1_line_survivor_diff']['verdict']}, "
        f"H2={hypotheses['H2_commit_hit_diff']['verdict']}, "
        f"H3={hypotheses['H3_mutant_survivor_diff']['verdict']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
