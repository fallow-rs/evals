"""Pre-registered analysis (see PREREGISTRATION.md).

Usage: python -I scripts/analyze.py <tasks.csv> <label>

Reads the per-instance cache in work/cache/, writes data/metrics_<label>.csv
(the per-task table) and results/<label>.md (the tables for RESULTS.md).
"""

import json
import os
import sys
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from scipy.special import betaln, expit, gammaln
from statsmodels.base.model import GenericLikelihoodModel

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FALLOW_P = ["clone_siblings", "hidden_coupling", "dead_code", "search_gap"]
HUMAN_P = ["cyclomatic", "cognitive"]
PREDICTORS = FALLOW_P + HUMAN_P
CONTROLS = ["files_changed", "lines_changed"]
EQUIV = (0.80, 1.25)


def load(tasks_csv, label):
    t = pd.read_csv(tasks_csv)
    recs = []
    for iid in t.instance_id:
        p = os.path.join(ROOT, "work", "cache", iid + ".json")
        if os.path.exists(p):
            recs.append(json.load(open(p)))
    m = pd.DataFrame(recs)
    df = t.merge(m, on="instance_id", how="left")
    df["status"] = "ok"
    if "error" in df:
        df.loc[df["error"].notna(), "status"] = "fallow_error"
    df.loc[df["clock"].isna() & (df.status == "ok"), "status"] = "not_measured"
    df.loc[(df.status == "ok") & (df.gold_files_present == 0), "status"] = "no_gold_file"
    keep = [c for c in ["instance_id", "repo", "split", "base_sha", "pr_url", "k", "n",
                        "files_changed", "lines_changed", "gold_files_present", "clone_groups",
                        "clone_siblings", "hidden_coupling", "hidden_coupling_strong",
                        "dispersion_files", "dead_code", "search_edges", "search_gap",
                        "cyclomatic", "cognitive", "commits_analyzed", "status"] if c in df]
    out = df[keep]
    out.to_csv(os.path.join(ROOT, "data", f"metrics_{label}.csv"), index=False)
    return out


def prepare(df):
    d = df[df.status == "ok"].copy()
    by = d.groupby("repo")
    rate = by.apply(lambda g: (g.k.sum(), g.n.sum(), len(g)), include_groups=False)
    info = {r: v for r, v in rate.items()}
    uninformative = [r for r, (k, n, c) in info.items() if k == 0 or k == n or c < 2]
    d = d[~d.repo.isin(uninformative)].copy()
    for c in PREDICTORS + CONTROLS:
        d["x_" + c] = np.log1p(d[c].astype(float))
    for c in PREDICTORS:
        s = d["x_" + c].std()
        d["z_" + c] = (d["x_" + c] - d["x_" + c].mean()) / s if s > 0 else 0.0
    return d, uninformative


def design(d, terms):
    X = d[[*terms]].astype(float)
    fe = pd.get_dummies(d.repo, prefix="repo", drop_first=True, dtype=float)
    X = pd.concat([X, fe], axis=1)
    return sm.add_constant(X, has_constant="add")


def glm(d, terms):
    y = np.column_stack([d.k, d.n - d.k])
    model = sm.GLM(y, design(d, terms), family=sm.families.Binomial())
    # statsmodels scale="X2" gives a wrong dispersion for a two-column
    # binomial endog; the Pearson chi-square attribute is correct.
    first = model.fit()
    return model.fit(scale=float(first.pearson_chi2 / first.df_resid))


class BetaBinomial(GenericLikelihoodModel):
    def __init__(self, k, n, X, **kw):
        self.k, self.n = np.asarray(k, float), np.asarray(n, float)
        super().__init__(self.k, X, **kw)

    def nloglikeobs(self, params):
        b, log_s = params[:-1], params[-1]
        mu = np.clip(expit(self.exog @ b), 1e-9, 1 - 1e-9)
        s = np.exp(log_s)
        a, bb = mu * s, (1 - mu) * s
        k, n = self.k, self.n
        ll = (gammaln(n + 1) - gammaln(k + 1) - gammaln(n - k + 1)
              + betaln(k + a, n - k + bb) - betaln(a, bb))
        return -ll


def betabin(d, terms):
    X = design(d, terms)
    start = np.append(glm(d, terms).params.values, np.log(5.0))
    m = BetaBinomial(d.k, d.n, X.values, extra_params_names=["log_precision"])
    m.exog_names[:] = list(X.columns) + ["log_precision"]
    return m.fit(start_params=start, method="bfgs", maxiter=5000, disp=0)


def holm(p):
    p = np.asarray(p)
    order = np.argsort(p)
    adj = np.empty_like(p)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(p) - rank) * p[i]))
        adj[i] = running
    return adj


def verdict_h1(or_, p_adj, lo, hi):
    if p_adj < 0.05:
        return "supported" if or_ < 1 else "contradicted"
    return "informative null" if EQUIV[0] <= lo and hi <= EQUIV[1] else "inconclusive"


def verdict_h2(p_adj, lo90, hi90):
    if EQUIV[0] <= lo90 and hi90 <= EQUIV[1]:
        return "supported (adds little)"
    if p_adj < 0.05:
        return "rejected"
    return "inconclusive"


def quartiles(d, col):
    x = d[col].astype(float)
    try:
        bins = pd.qcut(x, 4, duplicates="drop")
    except ValueError:
        return []
    rows = []
    for b in bins.cat.categories:
        g = d[bins == b]
        if g.empty:
            continue
        per_repo = g.groupby("repo").apply(lambda h: h.k.sum() / h.n.sum(), include_groups=False)
        rows.append({"bin": f"{g[col].min():g} to {g[col].max():g}", "tasks": len(g),
                     "pooled": g.k.sum() / g.n.sum(), "repo_avg": per_repo.mean()})
    return rows


def run(tasks_csv, label):
    df = load(tasks_csv, label)
    d, uninformative = prepare(df)
    ctrl = ["x_files_changed", "x_lines_changed"]
    out = {"label": label, "tasks_total": len(df),
           "status_counts": df.status.value_counts().to_dict(),
           "excluded_by_repo": df[df.status != "ok"].groupby(["repo", "status"]).size()
           .reset_index().values.tolist(),
           "uninformative_repos": uninformative, "analysis_tasks": len(d),
           "analysis_repos": sorted(d.repo.unique()), "runs_per_task": sorted(d.n.unique().tolist())}
    if len(d) < 10 or d.repo.nunique() < 1:
        out["error"] = "too few tasks"
        return out, d
    m0 = glm(d, ctrl)
    out["m0"] = {c: {"or": float(np.exp(m0.params[c])), "p": float(m0.pvalues[c]),
                     "ci": [float(x) for x in np.exp(m0.conf_int().loc[c])]} for c in ctrl}
    out["m0"]["dispersion"] = float(m0.scale)
    prim = []
    for c in PREDICTORS:
        z = "z_" + c
        if d[z].std() == 0:
            prim.append({"predictor": c, "or": np.nan, "p": 1.0, "ci95": [np.nan] * 2,
                         "ci90": [np.nan] * 2, "nonzero": int((d[c] > 0).sum())})
            continue
        r = glm(d, ctrl + [z])
        prim.append({"predictor": c, "or": float(np.exp(r.params[z])), "p": float(r.pvalues[z]),
                     "ci95": [float(x) for x in np.exp(r.conf_int(0.05).loc[z])],
                     "ci90": [float(x) for x in np.exp(r.conf_int(0.10).loc[z])],
                     "nonzero": int((d[c] > 0).sum())})
    adj = holm([p["p"] for p in prim])
    for p, a in zip(prim, adj):
        p["p_holm"] = float(a)
        if p["predictor"] in FALLOW_P:
            p["verdict"] = verdict_h1(p["or"], a, *p["ci95"]) if not np.isnan(p["or"]) else "no variance"
        else:
            p["verdict"] = verdict_h2(a, *p["ci90"]) if not np.isnan(p["or"]) else "no variance"
    out["primary"] = prim

    zs = ["z_" + c for c in PREDICTORS if d["z_" + c].std() > 0]
    m1 = glm(d, ctrl + zs)
    out["joint"] = {z[2:]: {"or": float(np.exp(m1.params[z])), "p": float(m1.pvalues[z]),
                            "ci95": [float(x) for x in np.exp(m1.conf_int().loc[z])]} for z in zs}
    blocks = {}
    for name, block in (("fallow", FALLOW_P), ("human", HUMAN_P)):
        bz = [z for z in zs if z[2:] in block]
        if not bz:
            continue
        red = glm(d, ctrl + [z for z in zs if z not in bz])
        q = len(bz)
        f = ((red.deviance - m1.deviance) / q) / m1.scale
        blocks[name] = {"F": float(f), "df": [q, int(m1.df_resid)],
                        "p": float(stats.f.sf(f, q, m1.df_resid)),
                        "deviance_drop_pct_of_m0": float(100 * (red.deviance - m1.deviance) / m0.deviance)}
    out["blocks"] = blocks
    out["deviance"] = {"m0": float(m0.deviance), "m1": float(m1.deviance),
                       "null": float(m0.null_deviance)}

    bb = []
    for c in PREDICTORS:
        z = "z_" + c
        if d[z].std() == 0:
            continue
        try:
            r = betabin(d, ctrl + [z])
            i = list(r.model.exog_names).index(z)
            lo, hi = r.conf_int()[i]
            bb.append({"predictor": c, "or": float(np.exp(r.params[i])), "p": float(r.pvalues[i]),
                       "ci95": [float(np.exp(lo)), float(np.exp(hi))],
                       "converged": bool(r.mle_retvals.get("converged", False)),
                       "precision": float(np.exp(r.params[-1]))})
        except Exception as e:  # report the failure, do not hide it
            bb.append({"predictor": c, "error": str(e)[:200]})
    out["betabinomial"] = bb
    out["quartiles"] = {c: quartiles(d, c) for c in PREDICTORS + CONTROLS}
    out["exploratory"] = exploratory(d, ctrl)
    out["describe"] = d[PREDICTORS + CONTROLS + ["search_edges"]].describe().round(2).to_dict()
    out["spearman_with_lines"] = {c: float(stats.spearmanr(d[c], d.lines_changed).statistic)
                                  for c in PREDICTORS}
    return out, d


def single(d, ctrl, z):
    """OR per SD with 95% CI for one predictor; None when the fit is not possible."""
    if d[z].std() == 0 or d.k.sum() == 0:
        return None
    try:
        r = glm(d, ctrl + [z])
    except Exception:  # a degenerate subset, reported as missing
        return None
    lo, hi = np.exp(r.conf_int().loc[z])
    return {"or": float(np.exp(r.params[z])), "lo": float(lo), "hi": float(hi),
            "p": float(r.pvalues[z])}


def exploratory(d, ctrl):
    """Not pre-registered. Per-repo fits, leave-one-repo-out, search-gap variants."""
    out = {"per_repo": {}, "leave_one_out": {}, "variants": {}}
    big = d.repo.value_counts()
    for repo in big[big >= 40].index:
        g = d[d.repo == repo].copy()
        for c in PREDICTORS:
            s = g["x_" + c].std()
            g["z_" + c] = (g["x_" + c] - g["x_" + c].mean()) / s if s > 0 else 0.0
        out["per_repo"][repo] = {"tasks": len(g), "rate": float(g.k.sum() / g.n.sum()),
                                 **{c: single(g, ctrl, "z_" + c) for c in PREDICTORS}}
    for repo in big[big >= 40].index:
        g = d[d.repo != repo]
        out["leave_one_out"][repo] = {c: single(g, ctrl, "z_" + c) for c in PREDICTORS}
    v = d.copy()
    v["search_frac"] = np.where(v.search_edges > 0, v.search_gap / v.search_edges.clip(lower=1), 0)
    for c, x in (("search_edges", np.log1p(v.search_edges)), ("search_frac", v.search_frac)):
        v["z_" + c] = (x - x.mean()) / x.std()
        out["variants"][c] = single(v, ctrl, "z_" + c)
    v["z_gap_given_edges"] = v["z_search_gap"]
    r = glm(v, ctrl + ["z_search_edges", "z_search_gap"])
    lo, hi = np.exp(r.conf_int().loc["z_search_gap"])
    out["variants"]["search_gap_adjusted_for_edges"] = {
        "or": float(np.exp(r.params["z_search_gap"])), "lo": float(lo), "hi": float(hi),
        "p": float(r.pvalues["z_search_gap"])}
    return out


def cell(r):
    return "n/a" if r is None else f"{r['or']:.2f} ({r['lo']:.2f} to {r['hi']:.2f})"


def fmt(x, nd=2):
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{nd}f}"


def markdown(o):
    L = [f"### {o['label']}", ""]
    L.append(f"Tasks: {o['tasks_total']}. Status: {o['status_counts']}. "
             f"Analysis sample: {o['analysis_tasks']} tasks in {len(o['analysis_repos'])} repos "
             f"({', '.join(o['analysis_repos'])}). Runs per task: {o['runs_per_task']}.")
    L.append(f"Repos excluded as uninformative: {', '.join(o['uninformative_repos']) or 'none'}.")
    if "error" in o:
        L.append(f"Not fit: {o['error']}.")
        return "\n".join(L)
    L += ["", f"Control model M0 (dispersion {o['m0']['dispersion']:.2f}):", "",
          "| control (log1p) | OR per unit | 95% CI | p |", "|---|---|---|---|"]
    for c in ["x_files_changed", "x_lines_changed"]:
        r = o["m0"][c]
        L.append(f"| {c[2:]} | {fmt(r['or'])} | {fmt(r['ci'][0])} to {fmt(r['ci'][1])} | {r['p']:.3g} |")
    L += ["", "Primary tests (M0 plus one predictor, OR per SD of log1p):", "",
          "| predictor | tasks > 0 | OR | 95% CI | 90% CI | p | Holm p | verdict |",
          "|---|---|---|---|---|---|---|---|"]
    for p in o["primary"]:
        L.append(f"| {p['predictor']} | {p['nonzero']} | {fmt(p['or'])} | {fmt(p['ci95'][0])} to "
                 f"{fmt(p['ci95'][1])} | {fmt(p['ci90'][0])} to {fmt(p['ci90'][1])} | "
                 f"{p['p']:.3g} | {p['p_holm']:.3g} | {p['verdict']} |")
    L += ["", "Joint model M1 (all predictors):", "", "| predictor | OR | 95% CI | p |",
          "|---|---|---|---|"]
    for k, r in o["joint"].items():
        L.append(f"| {k} | {fmt(r['or'])} | {fmt(r['ci95'][0])} to {fmt(r['ci95'][1])} | {r['p']:.3g} |")
    L += ["", "Block tests in M1:", "", "| block | F | df | p | deviance drop (% of M0) |",
          "|---|---|---|---|---|"]
    for k, r in o["blocks"].items():
        L.append(f"| {k} | {r['F']:.2f} | {r['df'][0]}, {r['df'][1]} | {r['p']:.3g} | "
                 f"{r['deviance_drop_pct_of_m0']:.1f} |")
    L += ["", "Beta-binomial sensitivity (M0 plus one predictor):", "",
          "| predictor | OR | 95% CI | p | converged | precision |", "|---|---|---|---|---|---|"]
    for r in o["betabinomial"]:
        if "error" in r:
            L.append(f"| {r['predictor']} | fit failed: {r['error']} | | | | |")
        else:
            L.append(f"| {r['predictor']} | {fmt(r['or'])} | {fmt(r['ci95'][0])} to "
                     f"{fmt(r['ci95'][1])} | {r['p']:.3g} | {r['converged']} | {r['precision']:.1f} |")
    L += ["", "Solve rate by quartile (bins merge where values tie):", "",
          "| variable | bin (raw value) | tasks | pooled rate | repo-average rate |",
          "|---|---|---|---|---|"]
    for c, rows in o["quartiles"].items():
        for r in rows:
            L.append(f"| {c} | {r['bin']} | {r['tasks']} | {r['pooled']:.3f} | {r['repo_avg']:.3f} |")
    ex = o.get("exploratory", {})
    if ex.get("per_repo"):
        L += ["", "Exploratory, not pre-registered. Per-repo fits (repos with 40 or more tasks), "
              "OR per within-repo SD (95% CI):", "",
              "| repo | tasks | rate | " + " | ".join(PREDICTORS) + " |",
              "|---|---|---|" + "---|" * len(PREDICTORS)]
        for repo, r in ex["per_repo"].items():
            L.append(f"| {repo} | {r['tasks']} | {r['rate']:.3f} | "
                     + " | ".join(cell(r[c]) for c in PREDICTORS) + " |")
        L += ["", "Exploratory. Leave one repo out (pooled model without that repo):", "",
              "| left out | " + " | ".join(PREDICTORS) + " |", "|---|" + "---|" * len(PREDICTORS)]
        for repo, r in ex["leave_one_out"].items():
            L.append(f"| {repo} | " + " | ".join(cell(r[c]) for c in PREDICTORS) + " |")
    if ex.get("variants"):
        L += ["", "Exploratory. Search-gap variants: " + "; ".join(
            f"{k} {cell(v)} p {v['p']:.3g}" for k, v in ex["variants"].items() if v) + "."]
    L += ["", "Spearman correlation with lines_changed: " + ", ".join(
        f"{k} {v:.2f}" for k, v in o["spearman_with_lines"].items()) + "."]
    return "\n".join(L)


if __name__ == "__main__":
    warnings.filterwarnings("ignore", category=RuntimeWarning)
    tasks_csv, label = sys.argv[1], sys.argv[2]
    o, _ = run(tasks_csv, label)
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    with open(os.path.join(ROOT, "results", label + ".json"), "w") as fh:
        json.dump(o, fh, indent=1, default=float)
    md = markdown(o)
    with open(os.path.join(ROOT, "results", label + ".md"), "w") as fh:
        fh.write(md + "\n")
    print(md)
