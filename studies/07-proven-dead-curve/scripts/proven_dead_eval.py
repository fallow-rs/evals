#!/usr/bin/env python3
"""Pure stdlib evaluator for Study 07 (get_proven_dead and runtime never_called curves).

Implements:
  - Exact completeness proof thresholds of get_proven_dead:
      MIN_PRODUCTION_CALLS = 10_000
      PROVEN_DEAD_MIN_OBSERVED_HOURS = 6.0
      file_observed, workspace_instrumented, !positive_only, tracking_state == "never_called"
  - Static-to-runtime join (primary and strict exact-line sensitivity).
  - Direct empirical live-capture evaluation (Judge A: rare-path held-out traffic).
  - Seeded Monte Carlo traffic-model curves across W in {1, 2, 4, 6, 12, 24, 48, 72, 168} hours
    for uniform (100/h), skewed (100/h, Zipf s=1.5), and sparse (2/h, Zipf s=1.5),
    under Judge A (rare paths only) and Judge B (rare paths + unseen normal tail).
  - Exact Clopper-Pearson 95% CIs, Newcombe-Wilson risk-difference 95% CIs, and
    two-sided Fisher's exact test (stdlib only).
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

MIN_PRODUCTION_CALLS = 10_000
PROVEN_DEAD_MIN_OBSERVED_HOURS = 6.0
WINDOWS_HOURS: Tuple[int, ...] = (1, 2, 4, 6, 12, 24, 48, 72, 168)
TRAFFIC_MODELS: Tuple[str, ...] = ("uniform", "skewed", "sparse")
MODEL_RATES_PER_HOUR: Dict[str, float] = {
    "uniform": 100.0,
    "skewed": 100.0,
    "sparse": 2.0,
}
ZIPF_EXPONENT = 1.5
MONTE_CARLO_DRAWS = 100
RARE_CLASSES: Tuple[str, ...] = ("admin", "error", "cron", "shutdown")


@dataclass(frozen=True)
class FunctionRow:
    app: str
    rel_path: str
    function_name: str
    line: int
    static_prod_unused: bool
    static_prod_strict_unused: bool
    static_default_unused: bool
    static_prod_kind: str
    boot_observed: bool
    boot_hits: int
    normal_live_observed: bool
    normal_live_hits: int
    heldout_admin_hits: int
    heldout_error_hits: int
    heldout_cron_hits: int
    heldout_shutdown_hits: int
    normal_cat_hits: Dict[str, int]
    normal_cat_observed: Set[str]

    @property
    def heldout_rare_hits(self) -> int:
        return (
            self.heldout_admin_hits
            + self.heldout_error_hits
            + self.heldout_cron_hits
            + self.heldout_shutdown_hits
        )

    @property
    def heldout_rare_called(self) -> bool:
        return self.heldout_rare_hits > 0

    def rare_classes_called(self) -> List[str]:
        out: List[str] = []
        if self.heldout_admin_hits > 0:
            out.append("admin")
        if self.heldout_error_hits > 0:
            out.append("error")
        if self.heldout_cron_hits > 0:
            out.append("cron")
        if self.heldout_shutdown_hits > 0:
            out.append("shutdown")
        return out


# ---------------------------------------------------------------------------
# Exact statistics (pure stdlib)
# ---------------------------------------------------------------------------

def _betacf(a: float, b: float, x: float) -> float:
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _reg_incomplete_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(ln_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def _beta_ppf(q: float, a: float, b: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if _reg_incomplete_beta(a, b, mid) < q:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def clopper_pearson_ci(k: int, n: int, alpha: float = 0.05) -> Tuple[float, float]:
    """Exact Clopper-Pearson 1-alpha confidence interval for binomial k / n."""
    if n <= 0:
        return (0.0, 1.0)
    lo = 0.0 if k == 0 else _beta_ppf(alpha / 2.0, float(k), float(n - k + 1))
    hi = 1.0 if k == n else _beta_ppf(1.0 - alpha / 2.0, float(k + 1), float(n - k))
    return (lo, hi)


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> Tuple[float, float]:
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def newcombe_diff_ci(k1: int, n1: int, k2: int, n2: int) -> Tuple[float, float]:
    """Newcombe-Wilson 95% CI for p1 - p2."""
    if n1 <= 0 or n2 <= 0:
        return (-1.0, 1.0)
    l1, u1 = wilson_ci(k1, n1)
    l2, u2 = wilson_ci(k2, n2)
    p1 = k1 / n1
    p2 = k2 / n2
    diff = p1 - p2
    lo = diff - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    hi = diff + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return (max(-1.0, lo), min(1.0, hi))


def _log_comb(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_exact_two_sided(k1: int, n1: int, k2: int, n2: int) -> Optional[float]:
    """Exact two-sided Fisher's exact test for 2x2 table [[k1, n1-k1], [k2, n2-k2]]."""
    if n1 <= 0 or n2 <= 0:
        return None
    a, b = k1, n1 - k1
    c, d = k2, n2 - k2
    r1 = a + b
    r2 = c + d
    c1 = a + c
    total = r1 + r2
    denom = _log_comb(total, c1)

    def prob(x: int) -> float:
        return math.exp(_log_comb(r1, x) + _log_comb(r2, c1 - x) - denom)

    p_obs = prob(a)
    lo = max(0, c1 - r2)
    hi = min(r1, c1)
    p_sum = 0.0
    for x in range(lo, hi + 1):
        px = prob(x)
        if px <= p_obs * (1.0 + 1e-12):
            p_sum += px
    return min(1.0, p_sum)


# ---------------------------------------------------------------------------
# Seeded sampling helpers
# ---------------------------------------------------------------------------

def _rng_for(*parts: object) -> random.Random:
    key = ":".join(str(p) for p in parts)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return random.Random(int(digest[:16], 16))


def _sample_poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0.0:
        return 0
    if lam < 30.0:
        limit = math.exp(-lam)
        k = 0
        p = 1.0
        while p > limit:
            k += 1
            p *= rng.random()
        return k - 1
    # Normal approximation with continuity correction for large lambda (exact enough for >=30)
    # Wait: use exact Ahrens-Dieter / Knuth sum of chunks of lambda=25 for exactness!
    total = 0
    rem = lam
    while rem > 25.0:
        total += _sample_poisson(rng, 25.0)
        rem -= 25.0
    total += _sample_poisson(rng, rem)
    return total


def _sample_multinomial(rng: random.Random, n: int, probs: Sequence[float]) -> List[int]:
    counts = [0] * len(probs)
    if n <= 0 or not probs:
        return counts
    cdf: List[float] = []
    acc = 0.0
    for p in probs:
        acc += p
        cdf.append(acc)
    cdf[-1] = 1.0
    for _ in range(n):
        u = rng.random()
        lo, hi = 0, len(cdf) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if u <= cdf[mid]:
                hi = mid
            else:
                lo = mid + 1
        counts[lo] += 1
    return counts


def zipf_weights(k: int, s: float = ZIPF_EXPONENT) -> List[float]:
    raw = [1.0 / ((r + 1) ** s) for r in range(k)]
    total = sum(raw)
    return [w / total for w in raw]


# ---------------------------------------------------------------------------
# Core evaluation
# ---------------------------------------------------------------------------

def static_unused_flag(row: FunctionRow, static_mode: str) -> bool:
    if static_mode == "prod":
        return row.static_prod_unused
    if static_mode == "prod_strict":
        return row.static_prod_strict_unused
    if static_mode == "default":
        return row.static_default_unused
    raise ValueError(f"Unknown static_mode: {static_mode}")


def evaluate_direct_live(
    rows: Sequence[FunctionRow],
    static_mode: str = "prod",
    assume_gates_pass: bool = True,
    observed_hours: float = PROVEN_DEAD_MIN_OBSERVED_HOURS,
) -> Dict[str, object]:
    """Evaluate direct unresampled live capture (boot + all normal workflows) against Judge A."""
    observed_files: Set[str] = {
        r.rel_path for r in rows if r.boot_observed or r.normal_live_observed
    }
    observed_calls = sum(r.boot_hits + r.normal_live_hits for r in rows)
    meets_volume = assume_gates_pass or (observed_calls >= MIN_PRODUCTION_CALLS)
    meets_window = assume_gates_pass or (observed_hours >= PROVEN_DEAD_MIN_OBSERVED_HOURS)
    gates_complete = meets_volume and meets_window

    n_total = len(rows)
    n_observed_file = 0
    n_untracked = 0
    n_called_obs = 0
    n_never_called = 0
    n_never_called_false_cold = 0
    n_proven_dead = 0
    n_proven_dead_false_dead = 0
    n_untracked_heldout_called = 0
    n_heldout_called_total = 0

    rare_breakdown_rt: Dict[str, int] = {c: 0 for c in RARE_CLASSES}
    rare_breakdown_pd: Dict[str, int] = {c: 0 for c in RARE_CLASSES}
    rare_breakdown_untracked: Dict[str, int] = {c: 0 for c in RARE_CLASSES}

    false_dead_examples: List[Dict[str, object]] = []

    for r in rows:
        in_obs = r.boot_observed or r.normal_live_observed
        file_obs = r.rel_path in observed_files
        obs_hits = r.boot_hits + r.normal_live_hits
        heldout_called = r.heldout_rare_called
        if heldout_called:
            n_heldout_called_total += 1

        if not in_obs or not file_obs:
            n_untracked += 1
            if heldout_called:
                n_untracked_heldout_called += 1
                for rc in r.rare_classes_called():
                    rare_breakdown_untracked[rc] += 1
            continue

        n_observed_file += 1
        if obs_hits > 0:
            n_called_obs += 1
            continue

        # tracking_state == "never_called", file_observed == True, hit_count == 0
        if gates_complete:
            n_never_called += 1
            if heldout_called:
                n_never_called_false_cold += 1
                for rc in r.rare_classes_called():
                    rare_breakdown_rt[rc] += 1

            if static_unused_flag(r, static_mode):
                n_proven_dead += 1
                if heldout_called:
                    n_proven_dead_false_dead += 1
                    for rc in r.rare_classes_called():
                        rare_breakdown_pd[rc] += 1
                    false_dead_examples.append(
                        {
                            "app": r.app,
                            "rel_path": r.rel_path,
                            "function_name": r.function_name,
                            "line": r.line,
                            "static_kind": r.static_prod_kind,
                            "rare_classes": r.rare_classes_called(),
                            "heldout_hits": r.heldout_rare_hits,
                        }
                    )

    pd_rate = (n_proven_dead_false_dead / n_proven_dead) if n_proven_dead > 0 else None
    pd_ci = clopper_pearson_ci(n_proven_dead_false_dead, n_proven_dead) if n_proven_dead > 0 else (None, None)
    rt_rate = (n_never_called_false_cold / n_never_called) if n_never_called > 0 else None
    rt_ci = clopper_pearson_ci(n_never_called_false_cold, n_never_called) if n_never_called > 0 else (None, None)

    diff = (pd_rate - rt_rate) if (pd_rate is not None and rt_rate is not None) else None
    diff_ci = (
        newcombe_diff_ci(
            n_proven_dead_false_dead, n_proven_dead, n_never_called_false_cold, n_never_called
        )
        if (n_proven_dead > 0 and n_never_called > 0)
        else (None, None)
    )
    fisher_p = (
        fisher_exact_two_sided(
            n_proven_dead_false_dead, n_proven_dead, n_never_called_false_cold, n_never_called
        )
        if (n_proven_dead > 0 and n_never_called > 0)
        else None
    )

    return {
        "static_mode": static_mode,
        "observed_calls_live": observed_calls,
        "gates_complete": gates_complete,
        "n_total_functions": n_total,
        "n_observed_functions": n_observed_file,
        "n_untracked_functions": n_untracked,
        "n_called_in_obs": n_called_obs,
        "n_heldout_called_total": n_heldout_called_total,
        "n_untracked_heldout_called": n_untracked_heldout_called,
        "n_never_called": n_never_called,
        "n_never_called_false_cold": n_never_called_false_cold,
        "runtime_false_cold_rate": rt_rate,
        "runtime_false_cold_ci_low": rt_ci[0],
        "runtime_false_cold_ci_high": rt_ci[1],
        "n_proven_dead": n_proven_dead,
        "n_proven_dead_false_dead": n_proven_dead_false_dead,
        "proven_dead_false_dead_rate": pd_rate,
        "proven_dead_false_dead_ci_low": pd_ci[0],
        "proven_dead_false_dead_ci_high": pd_ci[1],
        "risk_diff_pd_minus_rt": diff,
        "risk_diff_ci_low": diff_ci[0],
        "risk_diff_ci_high": diff_ci[1],
        "fisher_p_two_sided": fisher_p,
        "rare_breakdown_runtime_never_called": rare_breakdown_rt,
        "rare_breakdown_proven_dead": rare_breakdown_pd,
        "rare_breakdown_untracked_blocked": rare_breakdown_untracked,
        "false_dead_examples": false_dead_examples,
    }


def _quantile(sorted_vals: Sequence[float], q: float) -> Optional[float]:
    if not sorted_vals:
        return None
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def simulate_app_curve(
    app: str,
    rows: Sequence[FunctionRow],
    categories: Sequence[str],
    static_mode: str = "prod",
    draws: int = MONTE_CARLO_DRAWS,
) -> List[Dict[str, object]]:
    """Simulate all (model, W) cells for one app using real per-category beacon counts."""
    cat_list = list(categories)
    e_count = len(cat_list)
    if e_count == 0:
        return []

    # Pre-index per-function attributes for fast simulation.
    n_fn = len(rows)
    fn_rel = [r.rel_path for r in rows]
    fn_static_unused = [static_unused_flag(r, static_mode) for r in rows]
    fn_boot_obs = [r.boot_observed for r in rows]
    fn_boot_hits = [r.boot_hits for r in rows]
    fn_rare_called = [r.heldout_rare_called for r in rows]
    boot_files: Set[str] = {r.rel_path for r in rows if r.boot_observed}
    boot_calls_sum = sum(fn_boot_hits)

    cat_hits: List[List[int]] = []
    cat_obs_fn: List[List[bool]] = []
    cat_files: List[Set[str]] = []
    cat_calls_sum: List[int] = []
    for c in cat_list:
        h_vec = [r.normal_cat_hits.get(c, 0) for r in rows]
        o_vec = [(c in r.normal_cat_observed) for r in rows]
        f_set = {r.rel_path for i, r in enumerate(rows) if o_vec[i]}
        cat_hits.append(h_vec)
        cat_obs_fn.append(o_vec)
        cat_files.append(f_set)
        cat_calls_sum.append(sum(h_vec))

    uniform_probs = [1.0 / e_count] * e_count
    base_zipf = zipf_weights(e_count, ZIPF_EXPONENT)

    results: List[Dict[str, object]] = []
    for model in TRAFFIC_MODELS:
        rate = MODEL_RATES_PER_HOUR[model]
        for w_hours in WINDOWS_HOURS:
            draw_records: List[Dict[str, object]] = []
            for draw_idx in range(draws):
                rng = _rng_for("07-proven-dead-curve", app, model, w_hours, draw_idx)
                if model == "uniform":
                    probs = uniform_probs
                else:
                    perm = list(range(e_count))
                    rng.shuffle(perm)
                    probs = [0.0] * e_count
                    for rank, cat_idx in enumerate(perm):
                        probs[cat_idx] = base_zipf[rank]

                n_total_ep = _sample_poisson(rng, rate * w_hours)
                ep_counts = _sample_multinomial(rng, n_total_ep, probs)

                active_cats = [idx for idx, cnt in enumerate(ep_counts) if cnt > 0]
                unseen_cats = [idx for idx, cnt in enumerate(ep_counts) if cnt == 0]

                obs_calls = boot_calls_sum + sum(
                    ep_counts[idx] * cat_calls_sum[idx] for idx in active_cats
                )
                meets_volume = obs_calls >= MIN_PRODUCTION_CALLS
                meets_window = float(w_hours) >= PROVEN_DEAD_MIN_OBSERVED_HOURS
                gates_pass = meets_volume and meets_window

                obs_files: Set[str] = set(boot_files)
                for idx in active_cats:
                    obs_files.update(cat_files[idx])

                n_nc_raw = 0
                n_nc_ja = 0
                n_nc_jb = 0
                n_pd_raw = 0
                n_pd_ja = 0
                n_pd_jb = 0
                n_untracked_jb = 0

                for i in range(n_fn):
                    in_obs = fn_boot_obs[i] or any(cat_obs_fn[idx][i] for idx in active_cats)
                    called_ja = fn_rare_called[i]
                    called_unseen = any(cat_hits[idx][i] > 0 for idx in unseen_cats)
                    called_jb = called_ja or called_unseen

                    if not in_obs or fn_rel[i] not in obs_files:
                        if called_jb:
                            n_untracked_jb += 1
                        continue

                    obs_h = fn_boot_hits[i]
                    if obs_h == 0:
                        for idx in active_cats:
                            if cat_hits[idx][i] > 0:
                                obs_h = 1
                                break
                    if obs_h > 0:
                        continue

                    n_nc_raw += 1
                    if called_ja:
                        n_nc_ja += 1
                    if called_jb:
                        n_nc_jb += 1
                    if fn_static_unused[i]:
                        n_pd_raw += 1
                        if called_ja:
                            n_pd_ja += 1
                        if called_jb:
                            n_pd_jb += 1

                draw_records.append(
                    {
                        "obs_calls": obs_calls,
                        "meets_volume": meets_volume,
                        "meets_window": meets_window,
                        "gates_pass": gates_pass,
                        "active_cat_count": len(active_cats),
                        "n_nc_raw": n_nc_raw,
                        "n_nc_ja": n_nc_ja,
                        "n_nc_jb": n_nc_jb,
                        "n_pd_raw": n_pd_raw,
                        "n_pd_ja": n_pd_ja,
                        "n_pd_jb": n_pd_jb,
                        "n_untracked_jb": n_untracked_jb,
                    }
                )

            results.append(_summarize_cell(app, model, w_hours, draw_records))
    return results


def _summarize_cell(
    app: str,
    model: str,
    w_hours: int,
    draw_records: Sequence[Dict[str, object]],
) -> Dict[str, object]:
    m = len(draw_records)
    gate_pass_draws = [d for d in draw_records if d["gates_pass"]]
    gate_pass_rate = len(gate_pass_draws) / m if m > 0 else 0.0
    vol_pass_rate = sum(1 for d in draw_records if d["meets_volume"]) / m if m > 0 else 0.0
    win_pass_rate = sum(1 for d in draw_records if d["meets_window"]) / m if m > 0 else 0.0

    def summarize_rate(records: Sequence[Dict[str, object]], num_k: str, den_k: str) -> Dict[str, Optional[float]]:
        vals = sorted(
            d[num_k] / d[den_k] for d in records if d[den_k] > 0
        )
        if not vals:
            return {"mean": None, "p025": None, "p500": None, "p975": None, "n_valid_draws": 0}
        return {
            "mean": sum(vals) / len(vals),
            "p025": _quantile(vals, 0.025),
            "p500": _quantile(vals, 0.500),
            "p975": _quantile(vals, 0.975),
            "n_valid_draws": len(vals),
        }

    mean_calls = sum(d["obs_calls"] for d in draw_records) / m
    mean_nc = sum(d["n_nc_raw"] for d in draw_records) / m
    mean_pd = sum(d["n_pd_raw"] for d in draw_records) / m
    mean_active_cats = sum(d["active_cat_count"] for d in draw_records) / m
    mean_untracked_jb = sum(d["n_untracked_jb"] for d in draw_records) / m

    return {
        "app": app,
        "model": model,
        "window_hours": w_hours,
        "draws": m,
        "mean_observed_calls": mean_calls,
        "mean_active_categories": mean_active_cats,
        "volume_gate_pass_rate": vol_pass_rate,
        "window_gate_pass_rate": win_pass_rate,
        "gates_pass_rate": gate_pass_rate,
        "mean_n_never_called": mean_nc,
        "mean_n_proven_dead": mean_pd,
        "mean_untracked_heldout_called_jb": mean_untracked_jb,
        "raw_rt_judge_a": summarize_rate(draw_records, "n_nc_ja", "n_nc_raw"),
        "raw_rt_judge_b": summarize_rate(draw_records, "n_nc_jb", "n_nc_raw"),
        "raw_pd_judge_a": summarize_rate(draw_records, "n_pd_ja", "n_pd_raw"),
        "raw_pd_judge_b": summarize_rate(draw_records, "n_pd_jb", "n_pd_raw"),
        "gated_rt_judge_a": summarize_rate(gate_pass_draws, "n_nc_ja", "n_nc_raw"),
        "gated_rt_judge_b": summarize_rate(gate_pass_draws, "n_nc_jb", "n_nc_raw"),
        "gated_pd_judge_a": summarize_rate(gate_pass_draws, "n_pd_ja", "n_pd_raw"),
        "gated_pd_judge_b": summarize_rate(gate_pass_draws, "n_pd_jb", "n_pd_raw"),
        # Preserve raw per-draw sums for exact pooled multi-app curves
        "_draw_sums": [
            (
                int(d["gates_pass"]),
                int(d["n_nc_raw"]),
                int(d["n_nc_ja"]),
                int(d["n_nc_jb"]),
                int(d["n_pd_raw"]),
                int(d["n_pd_ja"]),
                int(d["n_pd_jb"]),
                int(d["obs_calls"]),
            )
            for d in draw_records
        ],
    }


def pool_curve_cells(per_app_cells: Dict[str, List[Dict[str, object]]]) -> List[Dict[str, object]]:
    """Pool Monte Carlo draws across apps at each (model, window_hours)."""
    apps = sorted(per_app_cells.keys())
    if not apps:
        return []
    by_key: Dict[Tuple[str, int], List[Dict[str, object]]] = {}
    for app in apps:
        for cell in per_app_cells[app]:
            key = (str(cell["model"]), int(cell["window_hours"]))
            by_key.setdefault(key, []).append(cell)

    pooled: List[Dict[str, object]] = []
    for model in TRAFFIC_MODELS:
        for w_hours in WINDOWS_HOURS:
            cells = by_key.get((model, w_hours), [])
            if not cells:
                continue
            m = min(len(c["_draw_sums"]) for c in cells)
            combined_draws: List[Dict[str, object]] = []
            for d_idx in range(m):
                gates_pass_all = True
                n_nc_raw = n_nc_ja = n_nc_jb = 0
                n_pd_raw = n_pd_ja = n_pd_jb = 0
                obs_calls = 0
                # For gated pooled curve, include each app's candidates only in draws where THAT app's gate passed!
                g_nc_raw = g_nc_ja = g_nc_jb = 0
                g_pd_raw = g_pd_ja = g_pd_jb = 0
                any_gate_passed = False
                for c in cells:
                    gp, ncr, ncja, ncjb, pdr, pdja, pdjb, calls = c["_draw_sums"][d_idx]
                    n_nc_raw += ncr
                    n_nc_ja += ncja
                    n_nc_jb += ncjb
                    n_pd_raw += pdr
                    n_pd_ja += pdja
                    n_pd_jb += pdjb
                    obs_calls += calls
                    if gp:
                        any_gate_passed = True
                        g_nc_raw += ncr
                        g_nc_ja += ncja
                        g_nc_jb += ncjb
                        g_pd_raw += pdr
                        g_pd_ja += pdja
                        g_pd_jb += pdjb
                    else:
                        gates_pass_all = False
                combined_draws.append(
                    {
                        "gates_pass_all": gates_pass_all,
                        "any_gate_passed": any_gate_passed,
                        "obs_calls": obs_calls,
                        "n_nc_raw": n_nc_raw,
                        "n_nc_ja": n_nc_ja,
                        "n_nc_jb": n_nc_jb,
                        "n_pd_raw": n_pd_raw,
                        "n_pd_ja": n_pd_ja,
                        "n_pd_jb": n_pd_jb,
                        "g_nc_raw": g_nc_raw,
                        "g_nc_ja": g_nc_ja,
                        "g_nc_jb": g_nc_jb,
                        "g_pd_raw": g_pd_raw,
                        "g_pd_ja": g_pd_ja,
                        "g_pd_jb": g_pd_jb,
                    }
                )

            def agg(records: Sequence[Dict[str, object]], nk: str, dk: str) -> Dict[str, Optional[float]]:
                vals = sorted(d[nk] / d[dk] for d in records if d[dk] > 0)
                if not vals:
                    return {"mean": None, "p025": None, "p500": None, "p975": None, "n_valid_draws": 0}
                return {
                    "mean": sum(vals) / len(vals),
                    "p025": _quantile(vals, 0.025),
                    "p500": _quantile(vals, 0.500),
                    "p975": _quantile(vals, 0.975),
                    "n_valid_draws": len(vals),
                }

            gated_draws = [d for d in combined_draws if d["any_gate_passed"]]
            pooled.append(
                {
                    "app": "POOLED",
                    "model": model,
                    "window_hours": w_hours,
                    "draws": m,
                    "mean_observed_calls": sum(d["obs_calls"] for d in combined_draws) / m,
                    "all_apps_gates_pass_rate": sum(1 for d in combined_draws if d["gates_pass_all"]) / m,
                    "any_app_gates_pass_rate": len(gated_draws) / m,
                    "mean_n_never_called": sum(d["n_nc_raw"] for d in combined_draws) / m,
                    "mean_n_proven_dead": sum(d["n_pd_raw"] for d in combined_draws) / m,
                    "mean_gated_n_never_called": (
                        sum(d["g_nc_raw"] for d in gated_draws) / len(gated_draws)
                        if gated_draws
                        else 0.0
                    ),
                    "mean_gated_n_proven_dead": (
                        sum(d["g_pd_raw"] for d in gated_draws) / len(gated_draws)
                        if gated_draws
                        else 0.0
                    ),
                    "raw_rt_judge_a": agg(combined_draws, "n_nc_ja", "n_nc_raw"),
                    "raw_rt_judge_b": agg(combined_draws, "n_nc_jb", "n_nc_raw"),
                    "raw_pd_judge_a": agg(combined_draws, "n_pd_ja", "n_pd_raw"),
                    "raw_pd_judge_b": agg(combined_draws, "n_pd_jb", "n_pd_raw"),
                    "gated_rt_judge_a": agg(gated_draws, "g_nc_ja", "g_nc_raw"),
                    "gated_rt_judge_b": agg(gated_draws, "g_nc_jb", "g_nc_raw"),
                    "gated_pd_judge_a": agg(gated_draws, "g_pd_ja", "g_pd_raw"),
                    "gated_pd_judge_b": agg(gated_draws, "g_pd_jb", "g_pd_raw"),
                }
            )
    return pooled
