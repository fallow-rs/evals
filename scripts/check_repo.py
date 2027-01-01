#!/usr/bin/env python3
"""Repository integrity checks for fallow-rs/evals.

Checks:
  1. JSON structure of ledger/outcomes.json, ledger/corpus.json, and studies/*/study.json.
  2. Generated LEDGER.md matches ledger/outcomes.json.
  3. Frozen studies match their recorded SHA-256 hashes in study.json.
  4. Git history order: preregistration commit precedes results commit.
  5. Corpus role invariants (held_out has empty tuned_by; tuning has at least one record).
  6. Leak guard (no local home paths, private folder names, API key patterns, or em-dashes).
  7. Optional (--reproduce): recompute Study 01 models from committed metrics CSVs and verify
     every primary and check-set number matches results/*.json within floating-point tolerance.
"""

import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

VALID_VERDICTS = {
    "supported",
    "contradicted",
    "informative null",
    "inconclusive",
    "rejected",
    "abandoned",
}
VALID_DESIGNS = {"observational", "deterministic", "randomized"}
VALID_STUDY_ROLES = {"confirmatory", "exploratory"}
VALID_STATUSES = {"preregistered", "running", "frozen", "abandoned"}
VALID_TIMESTAMP_AUTH = {"local_git_only", "github_release", "github_release_and_swh"}
DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SHA64_RE = re.compile(r"^[0-9a-f]{64}$")

LEAK_PATTERNS = [
    ("home path (macOS)", re.compile(r"(?:^|[\s\"'(=:,])/Users/[A-Za-z0-9._-]+")),
    ("home path (Linux)", re.compile(r"(?:^|[\s\"'(=:,])/home/[A-Za-z0-9._-]+")),
    ("private plans path", re.compile(r"fallow-cloud/plans/")),
    ("private internal path", re.compile(r"fallow-cloud/internal/")),
    ("private .plans path", re.compile(r"\.plans/")),
    ("private project board", re.compile(r"github\.com/orgs/fallow-rs/projects/6")),
    ("API key pattern", re.compile(r"\b(sk-ant-|sk-proj-|fallow_live_|ghp_[A-Za-z0-9]{20,})")),
    ("em-dash", re.compile("\u2014")),
]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def git_tracked_files():
    out = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        text=True,
    )
    return [line for line in out.splitlines() if line.strip()]


def git_is_ancestor(ancestor, descendant):
    r = subprocess.run(
        ["git", "merge-base", "--is-ancestor", ancestor, descendant],
        cwd=ROOT,
        capture_output=True,
    )
    return r.returncode == 0


def check_corpus(errors):
    path = os.path.join(ROOT, "ledger", "corpus.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("schema_version") != 1 or not isinstance(data.get("entries"), dict):
        errors.append("ledger/corpus.json: invalid top-level schema")
        return {}
    entries = data["entries"]
    for name, entry in entries.items():
        role = entry.get("role")
        tuned_by = entry.get("tuned_by", [])
        if role not in {"held_out", "tuning"}:
            errors.append(f"corpus[{name}]: invalid role {role!r}")
        if role == "held_out" and tuned_by:
            errors.append(f"corpus[{name}]: held_out entry must have empty tuned_by")
        if role == "tuning" and not tuned_by:
            errors.append(f"corpus[{name}]: tuning entry must have at least one tuned_by record")
        for rec in tuned_by:
            if not DATE_RE.match(str(rec.get("date", ""))):
                errors.append(f"corpus[{name}]: invalid tuned_by date {rec.get('date')!r}")
    return entries


def check_studies(corpus_entries, errors):
    studies_dir = os.path.join(ROOT, "studies")
    study_ids = set()
    for name in sorted(os.listdir(studies_dir)):
        sdir = os.path.join(studies_dir, name)
        if not os.path.isdir(sdir):
            continue
        meta_path = os.path.join(sdir, "study.json")
        if not os.path.isfile(meta_path):
            errors.append(f"studies/{name}: missing study.json")
            continue
        with open(meta_path, encoding="utf-8") as fh:
            meta = json.load(fh)
        sid = meta.get("id")
        if sid != name:
            errors.append(f"studies/{name}/study.json: id {sid!r} != directory name {name!r}")
        study_ids.add(sid)
        if meta.get("status") not in VALID_STATUSES:
            errors.append(f"{sid}: invalid status {meta.get('status')!r}")
        if meta.get("design") not in VALID_DESIGNS:
            errors.append(f"{sid}: invalid design {meta.get('design')!r}")
        if meta.get("role") not in VALID_STUDY_ROLES:
            errors.append(f"{sid}: invalid role {meta.get('role')!r}")
        if meta.get("timestamp_authority") not in VALID_TIMESTAMP_AUTH:
            errors.append(f"{sid}: invalid timestamp_authority {meta.get('timestamp_authority')!r}")
        if not SHA40_RE.match(str(meta.get("fallow_commit", ""))):
            errors.append(f"{sid}: invalid fallow_commit")
        prereg_sha = meta.get("preregistration_commit")
        if meta.get("status") != "preregistered" and not SHA40_RE.match(str(prereg_sha or "")):
            errors.append(f"{sid}: invalid preregistration_commit")
        elif prereg_sha is not None and not SHA40_RE.match(str(prereg_sha)):
            errors.append(f"{sid}: invalid preregistration_commit")
        res_sha = meta.get("results_commit")
        if res_sha:
            if not SHA40_RE.match(str(res_sha)):
                errors.append(f"{sid}: invalid results_commit")
            elif not prereg_sha or not git_is_ancestor(prereg_sha, res_sha):
                errors.append(f"{sid}: preregistration_commit is not an ancestor of results_commit")
        for corpus_name in meta.get("corpora", []):
            if corpus_name not in corpus_entries:
                errors.append(f"{sid}: unknown corpus {corpus_name!r}")
        if meta.get("status") == "frozen" or (
            meta.get("status") == "abandoned" and meta.get("results_commit")
        ):
            frozen = meta.get("frozen_files", {})
            if not frozen:
                errors.append(f"{sid}: {meta.get('status')} study must list frozen_files")
            for rel, expected_hash in frozen.items():
                if not SHA64_RE.match(str(expected_hash)):
                    errors.append(f"{sid}: invalid sha256 for {rel}")
                    continue
                full = os.path.join(sdir, rel)
                if not os.path.isfile(full):
                    errors.append(f"{sid}: frozen file missing: {rel}")
                    continue
                actual = sha256_file(full)
                if actual != expected_hash:
                    errors.append(
                        f"{sid}: frozen file modified: {rel} (expected {expected_hash[:12]}, got {actual[:12]})"
                    )
    return study_ids


def check_outcomes(study_ids, errors):
    path = os.path.join(ROOT, "ledger", "outcomes.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if data.get("schema_version") != 1 or not isinstance(data.get("rows"), list):
        errors.append("ledger/outcomes.json: invalid top-level schema")
        return
    seen = set()
    for row in data["rows"]:
        rid = row.get("id")
        if rid in seen:
            errors.append(f"outcomes: duplicate id {rid!r}")
        seen.add(rid)
        if row.get("study_id") not in study_ids:
            errors.append(f"outcomes[{rid}]: unknown study_id {row.get('study_id')!r}")
        if not DATE_RE.match(str(row.get("date", ""))):
            errors.append(f"outcomes[{rid}]: invalid date {row.get('date')!r}")
        if row.get("design") not in VALID_DESIGNS:
            errors.append(f"outcomes[{rid}]: invalid design {row.get('design')!r}")
        if row.get("role") not in VALID_STUDY_ROLES:
            errors.append(f"outcomes[{rid}]: invalid role {row.get('role')!r}")
        if row.get("verdict") not in VALID_VERDICTS:
            errors.append(f"outcomes[{rid}]: invalid verdict {row.get('verdict')!r}")


def check_ledger_sync(errors):
    r = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts", "render_ledger.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        errors.append(r.stderr.strip() or "LEDGER.md out of sync")


def check_leaks(errors):
    skip_self = "scripts/check_repo.py"
    for rel in git_tracked_files():
        if rel == skip_self:
            continue
        full = os.path.join(ROOT, rel)
        if not os.path.isfile(full):
            continue
        try:
            with open(full, encoding="utf-8") as fh:
                text = fh.read()
        except UnicodeDecodeError:
            continue
        for label, pat in LEAK_PATTERNS:
            m = pat.search(text)
            if m:
                line_no = text[: m.start()].count("\n") + 1
                errors.append(f"leak guard ({label}): {rel}:{line_no}")


def reproduce_study01(errors):
    import importlib.util
    import math
    import warnings

    import pandas as pd

    study_dir = os.path.join(ROOT, "studies", "01-agent-legibility")
    analyze_path = os.path.join(study_dir, "scripts", "analyze.py")
    spec = importlib.util.spec_from_file_location("study01_analyze", analyze_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    for label in ("primary", "check"):
        metrics_csv = os.path.join(study_dir, "data", f"metrics_{label}.csv")
        expected_path = os.path.join(study_dir, "results", f"{label}.json")
        with open(expected_path, encoding="utf-8") as fh:
            expected = json.load(fh)

        # Feed committed metrics_<label>.csv directly instead of local work/cache/.
        orig_load = mod.load
        try:
            mod.load = lambda _tasks_csv, _label, p=metrics_csv: pd.read_csv(p)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                got, _ = mod.run(metrics_csv, label)
        finally:
            mod.load = orig_load

        if got["analysis_tasks"] != expected["analysis_tasks"]:
            errors.append(f"study01[{label}]: analysis_tasks mismatch")
            continue
        for g_row, e_row in zip(got["primary"], expected["primary"]):
            if g_row["predictor"] != e_row["predictor"] or g_row["verdict"] != e_row["verdict"]:
                errors.append(f"study01[{label}]: primary verdict mismatch on {e_row['predictor']}")
            for key in ("or", "p", "p_holm"):
                if not math.isclose(g_row[key], e_row[key], rel_tol=1e-4, abs_tol=1e-6):
                    errors.append(
                        f"study01[{label}]: {e_row['predictor']}.{key} mismatch "
                        f"(got {g_row[key]}, expected {e_row[key]})"
                    )
        for g_bb, e_bb in zip(got["betabinomial"], expected["betabinomial"]):
            if not math.isclose(g_bb["or"], e_bb["or"], rel_tol=1e-3, abs_tol=1e-4):
                errors.append(
                    f"study01[{label}]: betabinomial {e_bb['predictor']}.or mismatch "
                    f"(got {g_bb['or']}, expected {e_bb['or']})"
                )


def reproduce_study02(errors):
    import math
    import tempfile

    study_dir = os.path.join(ROOT, "studies", "02-dead-code-lifecycle")
    expected_path = os.path.join(study_dir, "results", "summary.json")
    if not os.path.isfile(expected_path):
        return
    with open(expected_path, encoding="utf-8") as fh:
        expected = json.load(fh)
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(
            [
                sys.executable,
                os.path.join(study_dir, "scripts", "analyze.py"),
                "--data-dir",
                os.path.join(study_dir, "data"),
                "--results-dir",
                tmp,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            errors.append(f"study02: analyze.py failed: {r.stderr.strip()}")
            return
        with open(os.path.join(tmp, "summary.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    for subset in ("all", "installed_only"):
        for rule, e_row in expected["lifecycle"][subset]["rules"].items():
            g_row = got["lifecycle"][subset]["rules"][rule]
            for vk in ("h1_verdict", "h2_verdict", "n_effective", "still_dead", "deleted"):
                if g_row[vk] != e_row[vk]:
                    errors.append(f"study02[{subset}:{rule}]: {vk} mismatch")
            for fk in ("verified_resurrection_rate", "persistence_rate"):
                if not math.isclose(g_row[fk], e_row[fk], rel_tol=1e-6, abs_tol=1e-8):
                    errors.append(f"study02[{subset}:{rule}]: {fk} mismatch")
    for rule, e_q3 in expected["q3_dependencies"].items():
        g_q3 = got["q3_dependencies"][rule]
        for k in ("unused_count", "direct_exclusive_count", "exclusive_packages", "exclusive_disk_bytes", "exclusive_osv_unique_advisories"):
            if g_q3[k] != e_q3[k]:
                errors.append(f"study02[q3:{rule}]: {k} mismatch (got {g_q3[k]}, expected {e_q3[k]})")


def reproduce_study03(errors):
    import math
    import tempfile

    study_dir = os.path.join(ROOT, "studies", "03-dead-code-lifecycle-replication")
    expected_path = os.path.join(study_dir, "results", "summary.json")
    if not os.path.isfile(expected_path):
        return
    with open(expected_path, encoding="utf-8") as fh:
        expected = json.load(fh)
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(
            [
                sys.executable,
                os.path.join(study_dir, "scripts", "analyze.py"),
                "--data-dir",
                os.path.join(study_dir, "data"),
                "--results-dir",
                tmp,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            errors.append(f"study03: analyze.py failed: {r.stderr.strip()}")
            return
        with open(os.path.join(tmp, "summary.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    for subset in ("all", "installed_only"):
        for rule, e_row in expected["lifecycle"][subset]["rules"].items():
            g_row = got["lifecycle"][subset]["rules"][rule]
            for vk in ("h1_verdict", "h2_verdict", "n_effective", "still_dead", "deleted"):
                if g_row[vk] != e_row[vk]:
                    errors.append(f"study03[{subset}:{rule}]: {vk} mismatch")
            for fk in ("verified_resurrection_rate", "persistence_rate", "h1_p_onesided", "h2_p_onesided"):
                if not math.isclose(g_row[fk], e_row[fk], rel_tol=1e-6, abs_tol=1e-8):
                    errors.append(f"study03[{subset}:{rule}]: {fk} mismatch")
    for rule, e_q3 in expected["q3_dependencies"].items():
        g_q3 = got["q3_dependencies"][rule]
        for k in (
            "unused_count",
            "direct_exclusive_count",
            "exclusive_packages",
            "measured_disk_packages",
            "unmeasured_disk_packages",
            "exclusive_disk_bytes",
            "exclusive_osv_unique_advisories",
        ):
            if g_q3[k] != e_q3[k]:
                errors.append(f"study03[q3:{rule}]: {k} mismatch (got {g_q3[k]}, expected {e_q3[k]})")
    for rule, e_s in expected["exploratory_sensitivity"]["stratified_resurrection_sensitivity"].items():
        g_s = got["exploratory_sensitivity"]["stratified_resurrection_sensitivity"][rule]
        if g_s["stratified_h1_verdict"] != e_s["stratified_h1_verdict"]:
            errors.append(f"study03[strat:{rule}]: verdict mismatch")
        if not math.isclose(g_s["ht_verified_resurrection_rate"], e_s["ht_verified_resurrection_rate"], rel_tol=1e-6, abs_tol=1e-8):
            errors.append(f"study03[strat:{rule}]: ht rate mismatch")


def reproduce_study04(errors):
    import math
    import tempfile

    study_dir = os.path.join(ROOT, "studies", "04-mutation-base-rate")
    expected_path = os.path.join(study_dir, "results", "summary.json")
    if not os.path.isfile(expected_path):
        return
    with open(expected_path, encoding="utf-8") as fh:
        expected = json.load(fh)
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(
            [
                sys.executable,
                os.path.join(study_dir, "scripts", "analyze.py"),
                "--data-dir",
                os.path.join(study_dir, "data"),
                "--results-dir",
                tmp,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            errors.append(f"study04: analyze.py failed: {r.stderr.strip()}")
            return
        with open(os.path.join(tmp, "summary.json"), encoding="utf-8") as fh:
            got = json.load(fh)
    for hid, e_h in expected["hypotheses"].items():
        g_h = got["hypotheses"][hid]
        for k in ("n_commits", "n_projects", "verdict"):
            if g_h[k] != e_h[k]:
                errors.append(f"study04[{hid}]: {k} mismatch (got {g_h[k]}, expected {e_h[k]})")
        for fk in ("fixed_mean", "control_mean", "diff", "diff_ci_low", "diff_ci_high", "p_twosided", "p_holm"):
            if not math.isclose(g_h[fk], e_h[fk], rel_tol=1e-6, abs_tol=1e-8):
                errors.append(f"study04[{hid}]: {fk} mismatch (got {g_h[fk]}, expected {e_h[fk]})")
    for hid, e_s in expected["diagnostics"]["strict_complete_only"].items():
        g_s = got["diagnostics"]["strict_complete_only"][hid]
        if g_s["n_commits"] != e_s["n_commits"]:
            errors.append(f"study04[strict:{hid}]: n_commits mismatch")
        if not math.isclose(g_s["diff"], e_s["diff"], rel_tol=1e-6, abs_tol=1e-8):
            errors.append(f"study04[strict:{hid}]: diff mismatch")
    e_hist = expected["diagnostics"].get("historical_v355_comparison")
    g_hist = got["diagnostics"].get("historical_v355_comparison")
    if e_hist != g_hist:
        errors.append("study04[historical_v355_comparison]: mismatch")


def reproduce_study07(errors):
    import csv
    import math
    import tempfile

    study_dir = os.path.join(ROOT, "studies", "07-proven-dead-curve")
    expected_json = os.path.join(study_dir, "results", "summary.json")
    expected_csv = os.path.join(study_dir, "results", "curve.csv")
    if not os.path.isfile(expected_json):
        return
    with tempfile.TemporaryDirectory() as tmp:
        r = subprocess.run(
            [
                sys.executable,
                os.path.join(study_dir, "scripts", "analyze.py"),
                "--data-dir",
                os.path.join(study_dir, "data"),
                "--results-dir",
                tmp,
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            errors.append(f"study07: analyze.py failed: {r.stderr.strip()}")
            return
        with open(expected_json, encoding="utf-8") as fh:
            e_sum = json.load(fh)
        with open(os.path.join(tmp, "summary.json"), encoding="utf-8") as fh:
            g_sum = json.load(fh)
        for hid, e_h in e_sum["hypotheses"].items():
            g_h = g_sum["hypotheses"][hid]
            for k, ev in e_h.items():
                gv = g_h.get(k)
                if isinstance(ev, float):
                    if gv is None or not math.isclose(gv, ev, rel_tol=1e-6, abs_tol=1e-8):
                        errors.append(f"study07[{hid}.{k}]: mismatch (got {gv}, expected {ev})")
                elif gv != ev:
                    errors.append(f"study07[{hid}.{k}]: mismatch (got {gv}, expected {ev})")
        for scope in ("pooled",):
            e_d = e_sum["direct_live"][scope]
            g_d = g_sum["direct_live"][scope]
            for k in (
                "n_total_functions",
                "n_observed_functions",
                "n_never_called",
                "n_never_called_false_cold",
                "n_proven_dead",
                "n_proven_dead_false_dead",
                "n_untracked_heldout_called",
            ):
                if g_d[k] != e_d[k]:
                    errors.append(f"study07[direct.{k}]: mismatch (got {g_d[k]}, expected {e_d[k]})")
        if os.path.isfile(expected_csv):
            with open(expected_csv, encoding="utf-8", newline="") as fh:
                e_rows = list(csv.DictReader(fh))
            with open(os.path.join(tmp, "curve.csv"), encoding="utf-8", newline="") as fh:
                g_rows = list(csv.DictReader(fh))
            if len(e_rows) != len(g_rows):
                errors.append(f"study07[curve.csv]: row count mismatch ({len(g_rows)} vs {len(e_rows)})")
            else:
                for idx, (er, gr) in enumerate(zip(e_rows, g_rows)):
                    for k, ev in er.items():
                        gv = gr.get(k)
                        if k in ("app", "model", "window_hours"):
                            if gv != ev:
                                errors.append(f"study07[curve.csv:{idx}.{k}]: mismatch")
                        elif ev == "" or ev is None:
                            if gv not in ("", None):
                                errors.append(f"study07[curve.csv:{idx}.{k}]: mismatch")
                        else:
                            if not math.isclose(float(gv), float(ev), rel_tol=1e-4, abs_tol=1e-6):
                                errors.append(f"study07[curve.csv:{idx}.{k}]: mismatch ({gv} vs {ev})")


def main():
    errors = []
    corpus_entries = check_corpus(errors)
    study_ids = check_studies(corpus_entries, errors)
    check_outcomes(study_ids, errors)
    check_ledger_sync(errors)
    check_leaks(errors)
    if "--reproduce" in sys.argv[1:]:
        reproduce_study01(errors)
        reproduce_study02(errors)
        reproduce_study03(errors)
        reproduce_study04(errors)
        reproduce_study07(errors)

    if errors:
        for e in errors:
            sys.stderr.write(f"FAIL: {e}\n")
        return 1
    mode = "with reproduction" if "--reproduce" in sys.argv[1:] else "metadata and governance"
    print(f"OK: all repository checks passed ({mode})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
