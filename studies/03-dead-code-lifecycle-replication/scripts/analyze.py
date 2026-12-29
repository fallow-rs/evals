#!/usr/bin/env python3
"""Pre-registered analysis for Study 03 (dead-code lifecycle replication).

Pure Python standard library so CI can reproduce results with zero extra packages.

Usage:
  python3 studies/03-dead-code-lifecycle-replication/scripts/analyze.py
  python3 studies/03-dead-code-lifecycle-replication/scripts/analyze.py --sample-audit
"""

import argparse
import csv
import hashlib
import json
import math
import os
import random
from collections import defaultdict

STUDY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(STUDY_DIR, "data")
RESULTS_DIR = os.path.join(STUDY_DIR, "results")

STUDY_ID = "03-dead-code-lifecycle-replication"
CONFIRMATORY_RULES = ("unused-export", "unused-type", "unused-file", "unused-dependency")
BOOTSTRAP_B = 10000
BOOTSTRAP_SEED = 20261229
AUDIT_CAP = 30


def read_csv(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def binom_tail_upper(k, n, p):
    """P(X >= k) for X ~ Binomial(n, p) using log-space pmf for stability."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    log_p = math.log(p)
    log_q = math.log(1.0 - p)
    lg_n = math.lgamma(n + 1)
    total = 0.0
    for i in range(k, n + 1):
        lp = lg_n - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q
        total += math.exp(lp)
    return min(1.0, total)


def binom_tail_lower(k, n, p):
    """P(X <= k) for X ~ Binomial(n, p)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 0.0
    log_p = math.log(p)
    log_q = math.log(1.0 - p)
    lg_n = math.lgamma(n + 1)
    total = 0.0
    for i in range(0, k + 1):
        lp = lg_n - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * log_p + (n - i) * log_q
        total += math.exp(lp)
    return min(1.0, total)


def clopper_pearson(k, n, alpha=0.05):
    if n == 0:
        return (None, None)
    if k == 0:
        lo = 0.0
    else:
        lo_a, lo_b = 0.0, k / n
        for _ in range(60):
            mid = 0.5 * (lo_a + lo_b)
            if binom_tail_upper(k, n, mid) > alpha / 2.0:
                lo_b = mid
            else:
                lo_a = mid
        lo = 0.5 * (lo_a + lo_b)
    if k == n:
        hi = 1.0
    else:
        hi_a, hi_b = k / n, 1.0
        for _ in range(60):
            mid = 0.5 * (hi_a + hi_b)
            if binom_tail_lower(k, n, mid) > alpha / 2.0:
                hi_a = mid
            else:
                hi_b = mid
        hi = 0.5 * (hi_a + hi_b)
    return (lo, hi)


def cluster_bootstrap_ci(
    repo_pairs,
    seed=BOOTSTRAP_SEED,
    B=BOOTSTRAP_B,
    audit_sample=None,
    null_threshold=None,
    null_direction=None,
):
    """Cluster bootstrap over repositories for pooled ratio sum(num)/sum(den).

    Uses the pre-registered fixed seed 20261229 by default.
    When audit_sample=(audited_true, audited_n) is given, jointly resamples the
    audit sample in each bootstrap draw (two-stage cluster bootstrap).
    Returns (lo, hi, method, p_onesided).
    """
    valid = [(num, den) for num, den in repo_pairs if den > 0]
    m = len(valid)
    if m == 0:
        return (None, None, "none", None)
    if m < 3 and audit_sample is None:
        tot_num = int(round(sum(num for num, _ in valid)))
        tot_den = int(sum(den for _, den in valid))
        lo, hi = clopper_pearson(tot_num, tot_den)
        p_one = None
        if null_threshold is not None and null_direction == "lt":
            p_one = binom_tail_lower(tot_num, tot_den, null_threshold)
        elif null_threshold is not None and null_direction == "gt":
            p_one = binom_tail_upper(tot_num, tot_den, null_threshold)
        return (lo, hi, "clopper_pearson_lt3_repos", p_one)

    rng = random.Random(seed)
    draws = []
    for _ in range(B):
        s_num = 0.0
        s_den = 0.0
        for _ in range(m):
            num, den = valid[rng.randrange(m)]
            s_num += num
            s_den += den
        if s_den > 0:
            ratio = s_num / s_den
            if audit_sample is not None:
                a_true, a_n = audit_sample
                p_hat = a_true / a_n
                k_draw = sum(1 for _ in range(a_n) if rng.random() < p_hat)
                ratio *= k_draw / a_n
            draws.append(ratio)
    draws.sort()
    lo = draws[int(0.025 * len(draws))]
    hi = draws[min(len(draws) - 1, int(0.975 * len(draws)))]
    p_one = None
    if null_threshold is not None and draws:
        if null_direction == "lt":
            p_one = sum(1 for x in draws if x >= null_threshold) / len(draws)
        elif null_direction == "gt":
            p_one = sum(1 for x in draws if x <= null_threshold) / len(draws)
    method = "cluster_bootstrap_two_stage" if audit_sample is not None else "cluster_bootstrap"
    return (lo, hi, method, p_one)


def stable_seed(text):
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:16], 16)


def generate_audit_sample(lifecycle_rows, out_path):
    """Create a deterministic stratified sample of up to 30 resurrected_candidate per rule."""
    by_rule_repo = defaultdict(lambda: defaultdict(list))
    for r in lifecycle_rows:
        if r["status"] == "resurrected_candidate":
            by_rule_repo[r["rule"]][r["project"]].append(r)

    sampled = []
    for rule in CONFIRMATORY_RULES:
        repo_map = by_rule_repo[rule]
        all_cands = [r for repo in sorted(repo_map) for r in repo_map[repo]]
        if len(all_cands) <= AUDIT_CAP:
            chosen = all_cands
        else:
            rng = random.Random(stable_seed(f"{STUDY_ID}:{rule}"))
            pools = {}
            for repo in sorted(repo_map):
                items = list(repo_map[repo])
                items.sort(key=lambda x: (x["path"], x["symbol"]))
                rng.shuffle(items)
                pools[repo] = items
            chosen = []
            repos = sorted(pools)
            while len(chosen) < AUDIT_CAP and any(pools[r] for r in repos):
                for repo in repos:
                    if len(chosen) >= AUDIT_CAP:
                        break
                    if pools[repo]:
                        chosen.append(pools[repo].pop())
        for r in chosen:
            sampled.append(
                {
                    "project": r["project"],
                    "rule": r["rule"],
                    "path": r["path"],
                    "symbol": r["symbol"],
                    "finding_id": r["finding_id"],
                    "t1_external_ref": r["t1_external_ref"],
                    "verdict": "",
                    "evidence": "",
                }
            )

    with open(out_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "project",
                "rule",
                "path",
                "symbol",
                "finding_id",
                "t1_external_ref",
                "verdict",
                "evidence",
            ],
        )
        w.writeheader()
        for r in sampled:
            w.writerow(r)
    return len(sampled)


def validate_audit_rows(lifecycle_rows, audit_rows):
    cand_keys = {
        (r["project"], r["rule"], r["path"], r["symbol"])
        for r in lifecycle_rows
        if r["status"] == "resurrected_candidate"
    }
    seen = set()
    for i, a in enumerate(audit_rows, 2):
        key = (a["project"], a["rule"], a["path"], a["symbol"])
        if key in seen:
            raise ValueError(f"resurrection_audit.csv:{i}: duplicate key {key}")
        seen.add(key)
        if key not in cand_keys:
            raise ValueError(f"resurrection_audit.csv:{i}: key not in resurrected_candidate set: {key}")
        v = (a.get("verdict") or "").strip()
        if v not in ("true_resurrection", "analysis_shift"):
            raise ValueError(f"resurrection_audit.csv:{i}: invalid or missing verdict {v!r}")


def verdict_h1(lo, hi):
    if lo is None or hi is None:
        return "inconclusive"
    if hi < 0.05:
        return "supported"
    if lo > 0.05:
        return "contradicted"
    return "inconclusive"


def verdict_h2(lo, hi):
    if lo is None or hi is None:
        return "inconclusive"
    if lo > 0.50:
        return "supported"
    if hi < 0.50:
        return "contradicted"
    return "inconclusive"


def summarize_lifecycle(rows, audit_rows, label):
    audit_by_key = {}
    audit_by_rule = defaultdict(list)
    for a in audit_rows:
        v = (a.get("verdict") or "").strip()
        key = (a["project"], a["rule"], a["path"], a["symbol"])
        audit_by_key[key] = v
        audit_by_rule[a["rule"]].append(a)

    out = {"subset": label, "rules": {}}
    for rule in CONFIRMATORY_RULES:
        sub = [r for r in rows if r["rule"] == rule]
        by_repo = defaultdict(lambda: defaultdict(int))
        by_repo_true_res = defaultdict(int)
        for r in sub:
            by_repo[r["project"]][r["status"]] += 1
            if r["status"] == "resurrected_candidate":
                key = (r["project"], r["rule"], r["path"], r["symbol"])
                if audit_by_key.get(key) == "true_resurrection":
                    by_repo_true_res[r["project"]] += 1

        total_t0 = len(sub)
        renamed = sum(c["renamed_or_moved"] for c in by_repo.values())
        still_dead = sum(c["still_dead"] for c in by_repo.values())
        deleted = sum(c["deleted"] for c in by_repo.values())
        raw_res = sum(c["resurrected_candidate"] for c in by_repo.values())
        n_eff = still_dead + deleted + raw_res

        audited_in_subset = [a for a in audit_by_rule[rule] if a["project"] in by_repo]
        audited_n = len(audited_in_subset)
        audited_true = sum(1 for a in audited_in_subset if a["verdict"] == "true_resurrection")
        if raw_res == 0:
            true_share = 1.0
            full_audit = True
        elif audited_n >= raw_res:
            true_share = audited_true / raw_res
            full_audit = True
        elif audited_n > 0:
            true_share = audited_true / audited_n
            full_audit = False
        else:
            true_share = None
            full_audit = False

        raw_res_rate = raw_res / n_eff if n_eff > 0 else None
        raw_res_pairs = [
            (c["resurrected_candidate"], c["still_dead"] + c["deleted"] + c["resurrected_candidate"])
            for repo, c in sorted(by_repo.items())
        ]
        raw_lo, raw_hi, raw_ci_method, _ = cluster_bootstrap_ci(raw_res_pairs, seed=BOOTSTRAP_SEED)
        raw_cp_lo, raw_cp_hi = clopper_pearson(raw_res, n_eff)

        if true_share is not None and n_eff > 0:
            if full_audit:
                ver_res_pairs = [
                    (
                        by_repo_true_res[repo],
                        c["still_dead"] + c["deleted"] + c["resurrected_candidate"],
                    )
                    for repo, c in sorted(by_repo.items())
                ]
                ver_res_count = sum(by_repo_true_res.values())
                ver_res_rate = ver_res_count / n_eff
                ver_lo, ver_hi, ver_ci_method, h1_p_one = cluster_bootstrap_ci(
                    ver_res_pairs,
                    seed=BOOTSTRAP_SEED,
                    null_threshold=0.05,
                    null_direction="lt",
                )
                ver_cp_lo, ver_cp_hi = clopper_pearson(ver_res_count, n_eff)
                repo_ver_rates = [num / den for num, den in ver_res_pairs if den > 0]
            else:
                ver_res_count = raw_res * true_share
                ver_res_rate = ver_res_count / n_eff
                ver_lo, ver_hi, ver_ci_method, h1_p_one = cluster_bootstrap_ci(
                    raw_res_pairs,
                    seed=BOOTSTRAP_SEED,
                    audit_sample=(audited_true, audited_n),
                    null_threshold=0.05,
                    null_direction="lt",
                )
                ver_cp_lo, ver_cp_hi = (None, None)
                repo_ver_rates = [(num * true_share) / den for num, den in raw_res_pairs if den > 0]
        else:
            ver_res_count = None
            ver_res_rate = None
            ver_lo, ver_hi, ver_ci_method, h1_p_one = (None, None, "unaudited", None)
            ver_cp_lo, ver_cp_hi = (None, None)
            repo_ver_rates = []

        pers_den = still_dead + deleted
        pers_rate = still_dead / pers_den if pers_den > 0 else None
        pers_pairs = [
            (c["still_dead"], c["still_dead"] + c["deleted"])
            for repo, c in sorted(by_repo.items())
        ]
        pers_lo, pers_hi, pers_ci_method, h2_p_one = cluster_bootstrap_ci(
            pers_pairs,
            seed=BOOTSTRAP_SEED,
            null_threshold=0.50,
            null_direction="gt",
        )
        pers_cp_lo, pers_cp_hi = clopper_pearson(still_dead, pers_den)

        repo_raw_rates = [num / den for num, den in raw_res_pairs if den > 0]
        repo_pers_rates = [num / den for num, den in pers_pairs if den > 0]

        per_repo = {}
        for repo in sorted(by_repo):
            c = by_repo[repo]
            r_eff = c["still_dead"] + c["deleted"] + c["resurrected_candidate"]
            r_pden = c["still_dead"] + c["deleted"]
            per_repo[repo] = {
                "t0_total": sum(c.values()),
                "still_dead": c["still_dead"],
                "deleted": c["deleted"],
                "renamed_or_moved": c["renamed_or_moved"],
                "resurrected_candidate": c["resurrected_candidate"],
                "audited_true_resurrection": by_repo_true_res[repo],
                "raw_resurrection_rate": c["resurrected_candidate"] / r_eff if r_eff else None,
                "persistence_rate": c["still_dead"] / r_pden if r_pden else None,
            }

        out["rules"][rule] = {
            "repos_with_findings": sum(1 for _, den in raw_res_pairs if den > 0),
            "t0_total": total_t0,
            "renamed_or_moved": renamed,
            "n_effective": n_eff,
            "still_dead": still_dead,
            "deleted": deleted,
            "resurrected_candidate": raw_res,
            "raw_resurrection_rate": raw_res_rate,
            "raw_resurrection_ci95": [raw_lo, raw_hi],
            "raw_resurrection_cp95": [raw_cp_lo, raw_cp_hi],
            "raw_ci_method": raw_ci_method,
            "audited_candidates": audited_n,
            "audited_true_resurrections": audited_true,
            "full_audit": full_audit,
            "verified_resurrection_rate": ver_res_rate,
            "verified_resurrection_ci95": [ver_lo, ver_hi],
            "verified_resurrection_cp95": [ver_cp_lo, ver_cp_hi],
            "verified_ci_method": ver_ci_method,
            "h1_p_onesided": h1_p_one,
            "h1_verdict": verdict_h1(ver_lo, ver_hi),
            "persistence_rate": pers_rate,
            "persistence_ci95": [pers_lo, pers_hi],
            "persistence_cp95": [pers_cp_lo, pers_cp_hi],
            "persistence_ci_method": pers_ci_method,
            "h2_p_onesided": h2_p_one,
            "h2_verdict": verdict_h2(pers_lo, pers_hi),
            "repo_avg_raw_resurrection": sum(repo_raw_rates) / len(repo_raw_rates) if repo_raw_rates else None,
            "repo_avg_verified_resurrection": sum(repo_ver_rates) / len(repo_ver_rates) if repo_ver_rates else None,
            "repo_avg_persistence": sum(repo_pers_rates) / len(repo_pers_rates) if repo_pers_rates else None,
            "per_repo": per_repo,
        }
    return out


def summarize_q3(dep_rows, pkg_size_rows):
    """Deduplicate exclusive package IDs and disk bytes per repository before summing."""
    size_lookup = {
        (r["project"], r["pkg_id"]): int(r["disk_bytes"])
        for r in pkg_size_rows
        if str(r.get("disk_bytes", "")).isdigit()
    }

    by_rule = {}
    for rule in ("unused-dependency", "unused-dev-dependency"):
        sub = [r for r in dep_rows if r["rule"] == rule]
        by_repo = defaultdict(list)
        for r in sub:
            by_repo[r["project"]].append(r)

        per_repo = {}
        total_excl_pkgs = 0
        total_disk_bytes = 0
        has_any_installed = False
        all_direct_osv = set()
        all_excl_osv = set()
        all_excl_details = set()

        for repo in sorted(by_repo):
            rr = by_repo[repo]
            installed = all(x["install_mode"] == "installed" for x in rr)
            uniq_excl_pids = sorted(
                {pid for x in rr for pid in (x.get("exclusive_pkg_ids") or "").split(";") if pid}
            )
            direct_excl_count = sum(int(x.get("direct_exclusive") or 0) for x in rr)
            direct_osv = sorted(
                {v for x in rr for v in (x.get("direct_osv_ids") or "").split(";") if v}
            )
            excl_details = sorted(
                {d for x in rr for d in (x.get("exclusive_osv_details") or "").split(";") if d}
            )
            excl_osv_ids = sorted(
                {d.split(":", 1)[1].split("(", 1)[0] for d in excl_details if ":" in d}
            )

            repo_bytes = None
            if installed:
                has_any_installed = True
                repo_bytes = sum(size_lookup.get((repo, pid), 0) for pid in uniq_excl_pids)
                total_disk_bytes += repo_bytes

            total_excl_pkgs += len(uniq_excl_pids)
            all_direct_osv.update(direct_osv)
            all_excl_osv.update(excl_osv_ids)
            all_excl_details.update(excl_details)

            per_repo[repo] = {
                "unused_count": len(rr),
                "direct_exclusive_count": direct_excl_count,
                "exclusive_packages": len(uniq_excl_pids),
                "exclusive_disk_bytes": repo_bytes,
                "direct_osv_count": len(direct_osv),
                "direct_osv_ids": direct_osv,
                "exclusive_osv_unique_advisories": len(excl_osv_ids),
                "exclusive_osv_details": excl_details,
            }

        by_rule[rule] = {
            "unused_count": len(sub),
            "direct_exclusive_count": sum(int(x.get("direct_exclusive") or 0) for x in sub),
            "exclusive_packages": total_excl_pkgs,
            "exclusive_disk_bytes": total_disk_bytes if has_any_installed else None,
            "direct_osv_unique_advisories": len(all_direct_osv),
            "direct_osv_ids": sorted(all_direct_osv),
            "exclusive_osv_unique_advisories": len(all_excl_osv),
            "exclusive_osv_details": sorted(all_excl_details),
            "per_repo": per_repo,
        }
    return by_rule


def pct(x):
    return "n/a" if x is None else f"{100.0 * x:.1f}%"


def fmt_p(x):
    return "n/a" if x is None else f"{x:.4f}"


def render_markdown(summary):
    L = ["# Study 03 statistical summary", ""]
    L.append("## Projects")
    L.append("")
    L.append("| Project | Days (T0 to T1) | Install mode | T0 findings | T1 findings |")
    L.append("|---|---|---|---|---|")
    for p in summary["projects"]:
        L.append(
            f"| {p['project']} | {p['days_between']} | `{p['install_mode']}` | {p['t0_findings']} | {p['t1_findings']} |"
        )

    for key, title in (
        ("all", "All measured repositories (primary)"),
        ("installed_only", "Sensitivity: installed repositories only"),
    ):
        block = summary["lifecycle"][key]
        L += ["", f"## {title}", ""]
        L.append(
            "| Rule | Repos | N (eff) | Still dead | Deleted | Renamed | Raw res. | Verified res. (95% CI) | H1 p (1-sided) | H1 (<5%) | Persistence (95% CI) | H2 p (1-sided) | H2 (>50%) |"
        )
        L.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
        for rule in CONFIRMATORY_RULES:
            r = block["rules"][rule]
            vci = f"{pct(r['verified_resurrection_ci95'][0])} to {pct(r['verified_resurrection_ci95'][1])}"
            pci = f"{pct(r['persistence_ci95'][0])} to {pct(r['persistence_ci95'][1])}"
            L.append(
                f"| `{rule}` | {r['repos_with_findings']} | {r['n_effective']} | {r['still_dead']} "
                f"| {r['deleted']} | {r['renamed_or_moved']} | {r['resurrected_candidate']} ({pct(r['raw_resurrection_rate'])}) "
                f"| {pct(r['verified_resurrection_rate'])} ({vci}) | {fmt_p(r['h1_p_onesided'])} | **{r['h1_verdict']}** "
                f"| {pct(r['persistence_rate'])} ({pci}) | {fmt_p(r['h2_p_onesided'])} | **{r['h2_verdict']}** |"
            )

    L += ["", "## Q3: Mechanical dependency impact at T1 (deduplicated per repository)", ""]
    L.append(
        "| Rule | Unused deps | Direct exclusive | Exclusive transitive pkgs | Exclusive disk (MiB) | Direct OSV | Exclusive OSV |"
    )
    L.append("|---|---|---|---|---|---|---|")
    for rule in ("unused-dependency", "unused-dev-dependency"):
        q = summary["q3_dependencies"][rule]
        mib = "n/a" if q["exclusive_disk_bytes"] is None else f"{q['exclusive_disk_bytes'] / (1024 * 1024):.1f}"
        L.append(
            f"| `{rule}` | {q['unused_count']} | {q['direct_exclusive_count']} "
            f"| {q['exclusive_packages']} | {mib} | {q['direct_osv_unique_advisories']} "
            f"| {q['exclusive_osv_unique_advisories']} |"
        )
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--results-dir", default=RESULTS_DIR)
    ap.add_argument("--sample-audit", action="store_true", help="Write data/resurrection_audit.csv template")
    args = ap.parse_args()

    projects = read_csv(os.path.join(args.data_dir, "projects.csv"))
    lifecycle = read_csv(os.path.join(args.data_dir, "lifecycle.csv"))
    deps = read_csv(os.path.join(args.data_dir, "dependencies_t1.csv"))
    pkg_sizes = read_csv(os.path.join(args.data_dir, "package_disk_sizes_t1.csv"))
    audit_path = os.path.join(args.data_dir, "resurrection_audit.csv")

    if args.sample_audit:
        n = generate_audit_sample(lifecycle, audit_path)
        print(f"Wrote {n} candidates to {audit_path}")
        return

    audit = read_csv(audit_path)
    if audit:
        validate_audit_rows(lifecycle, audit)
    installed_rows = [r for r in lifecycle if r["install_mode"] == "installed"]
    summary = {
        "projects": projects,
        "lifecycle": {
            "all": summarize_lifecycle(lifecycle, audit, "all"),
            "installed_only": summarize_lifecycle(installed_rows, audit, "installed_only"),
        },
        "q3_dependencies": summarize_q3(deps, pkg_sizes),
    }

    os.makedirs(args.results_dir, exist_ok=True)
    with open(os.path.join(args.results_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    md = render_markdown(summary)
    with open(os.path.join(args.results_dir, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    print(md)


if __name__ == "__main__":
    main()
