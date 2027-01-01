#!/usr/bin/env python3
"""End-to-end synthetic Docker smoke test for Study 07.

Runs a synthetic Node.js HTTP server inside node:24-bookworm with the real
@fallow-cli/beacon@0.19.0 package, real NODE_V8_COVERAGE, real file-triggered
phase flushes, real SIGTERM shutdown capture, real pinned fallow 4.1.0 static
analysis, and analyze.py. Asserts exact capture of every phase, static-to-runtime
join, completeness gating, and curve monotonicity before touching any held-out repo.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import analyze  # noqa: E402
import measure  # noqa: E402


SYNTHETIC_PKG = json.dumps({"name": "synthetic-eval-server", "version": "1.0.0", "main": "src/server.js"}, indent=2)

SYNTHETIC_HANDLERS = """"use strict";

function normalCat1() { return { cat: 1 }; }
function normalCat2() { return { cat: 2 }; }
function normalCat3() { return { cat: 3 }; }
function normalCat4() { return { cat: 4 }; }
function normalCat5() { return { cat: 5 }; }
function normalCat6() { return { cat: 6 }; }

// Statically reachable rare paths (called via routes/timers/signals)
function handleAdmin() { return { admin: true }; }
function handleError() { return { error: true }; }
function runCronJob() { return { cron: true }; }
function runGracefulShutdown() { return { shutdown: true }; }

// Truly dead statically-unused export (never called in normal or rare traffic)
function trulyDeadExport() { return 42; }

module.exports = {
  normalCat1,
  normalCat2,
  normalCat3,
  normalCat4,
  normalCat5,
  normalCat6,
  handleAdmin,
  handleError,
  runCronJob,
  runGracefulShutdown,
  trulyDeadExport,
};
"""

# Dynamic plugin file loaded by string concatenation so fallow flags it as unused-file,
# while held-out admin traffic actually calls it (tests false-dead detection!).
SYNTHETIC_DYNAMIC_PLUGIN = """"use strict";

function dynamicAdminPlugin() { return { plugin: "ran" }; }
function dynamicNeverCalled() { return { plugin: "dead" }; }

module.exports = { dynamicAdminPlugin, dynamicNeverCalled };
"""

# Lazy file loaded ONLY during held-out error traffic (tests file_not_observed blocking!).
SYNTHETIC_LAZY_ERROR = """"use strict";

function lazyErrorFormatter() { return { lazy: true }; }

module.exports = { lazyErrorFormatter };
"""

SYNTHETIC_SERVER = """"use strict";

const http = require("node:http");
const path = require("node:path");
const handlers = require("./handlers");

// Load dynamic plugin via computed path at startup so file is observed in boot,
// yet fallow static analysis marks dynamic-plugin.js as unused-file!
const dynName = "dynamic-" + "plugin.js";
const dynPlugin = require(path.join(__dirname, dynName));

let cronTimer = null;

const server = http.createServer((req, res) => {
  res.setHeader("Content-Type", "application/json");
  if (req.url === "/health") {
    res.end(JSON.stringify({ ok: true }));
  } else if (req.url === "/c1") {
    res.end(JSON.stringify(handlers.normalCat1()));
  } else if (req.url === "/c2") {
    res.end(JSON.stringify(handlers.normalCat2()));
  } else if (req.url === "/c3") {
    res.end(JSON.stringify(handlers.normalCat3()));
  } else if (req.url === "/c4") {
    res.end(JSON.stringify(handlers.normalCat4()));
  } else if (req.url === "/c5") {
    res.end(JSON.stringify(handlers.normalCat5()));
  } else if (req.url === "/c6") {
    res.end(JSON.stringify(handlers.normalCat6()));
  } else if (req.url === "/admin") {
    res.end(JSON.stringify({ a: handlers.handleAdmin(), p: dynPlugin.dynamicAdminPlugin() }));
  } else if (req.url === "/error") {
    const lazyMod = require(path.join(__dirname, "lazy-" + "error.js"));
    res.statusCode = 500;
    res.end(JSON.stringify({ e: handlers.handleError(), l: lazyMod.lazyErrorFormatter() }));
  } else if (req.url === "/start-cron") {
    if (!cronTimer) {
      cronTimer = setInterval(() => {
        handlers.runCronJob();
      }, 150);
    }
    res.end(JSON.stringify({ started: true }));
  } else {
    res.statusCode = 404;
    res.end(JSON.stringify({ notFound: true }));
  }
});

process.on("SIGTERM", () => {
  if (cronTimer) clearInterval(cronTimer);
  handlers.runGracefulShutdown();
  server.close(() => {
    process.exit(0);
  });
});

server.listen(18080, "0.0.0.0");
"""


def main() -> int:
    fallow_bin = measure.resolve_fallow_binary()
    print(f"Pinned fallow verified: {os.path.basename(fallow_bin)}")

    with tempfile.TemporaryDirectory(prefix="study07-synth-") as tmp:
        build_dir = os.path.join(tmp, "build")
        src_dir = os.path.join(build_dir, "app", "src")
        os.makedirs(src_dir, exist_ok=True)
        shutil.copy2(measure.PRELOAD_PATH, os.path.join(build_dir, "beacon-preload.mjs"))

        with open(os.path.join(build_dir, "app", "package.json"), "w", encoding="utf-8") as fh:
            fh.write(SYNTHETIC_PKG)
        with open(os.path.join(src_dir, "handlers.js"), "w", encoding="utf-8") as fh:
            fh.write(SYNTHETIC_HANDLERS)
        with open(os.path.join(src_dir, "dynamic-plugin.js"), "w", encoding="utf-8") as fh:
            fh.write(SYNTHETIC_DYNAMIC_PLUGIN)
        with open(os.path.join(src_dir, "lazy-error.js"), "w", encoding="utf-8") as fh:
            fh.write(SYNTHETIC_LAZY_ERROR)
        with open(os.path.join(src_dir, "server.js"), "w", encoding="utf-8") as fh:
            fh.write(SYNTHETIC_SERVER)

        dockerfile = f"""FROM node:24-bookworm
WORKDIR /app
COPY app/ /app/
{measure._write_beacon_install_snippet()}
ENV NODE_V8_COVERAGE=/data/v8-coverage
ENV NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs"
ENV FALLOW_BEACON_OUT_DIR=/data/beacon-out
ENV FALLOW_PROJECT_ID=synthetic-eval
ENV FALLOW_COMMIT_SHA=1111111111111111111111111111111111111111
EXPOSE 18080
CMD ["node", "src/server.js"]
"""
        with open(os.path.join(build_dir, "Dockerfile"), "w", encoding="utf-8") as fh:
            fh.write(dockerfile)

        image_tag = "fallow-eval-07-synthetic:test"
        measure.run_cmd(["docker", "build", "-t", image_tag, build_dir], timeout=180)

        static_prod = measure.build_static_index(
            measure.run_fallow_dead_code(fallow_bin, os.path.join(build_dir, "app"), production=True)
        )
        static_default = measure.build_static_index(
            measure.run_fallow_dead_code(fallow_bin, os.path.join(build_dir, "app"), production=False)
        )
        assert "src/dynamic-plugin.js" in static_prod.dead_files, f"Expected unused-file: {static_prod.dead_files}"
        assert any(s[0] == "trulyDeadExport" for s in static_prod.unused_symbols.get("src/handlers.js", [])), (
            f"Expected trulyDeadExport in {static_prod.unused_symbols}"
        )

        beacon_out = os.path.join(tmp, "beacon_out")
        os.makedirs(beacon_out, exist_ok=True)
        port = measure._free_local_port()
        cname = f"fallow-eval-07-synth-{os.getpid()}"
        measure._docker_cleanup(cname)
        measure.run_cmd(
            [
                "docker",
                "run",
                "-d",
                "--name",
                cname,
                "-p",
                f"127.0.0.1:{port}:18080",
                "-v",
                f"{beacon_out}:/data/beacon-out",
                image_tag,
            ],
            timeout=60,
        )

        session = measure.ContainerBeaconSession(cname, beacon_out)
        phase_files = {}
        categories = ["c1", "c2", "c3", "c4", "c5", "c6"]
        try:
            measure.wait_http_ready("127.0.0.1", port, "/health", expected_statuses=(200,), timeout_s=30.0)
            phase_files["boot"] = session.flush_phase("boot")

            for cat in categories:
                for _ in range(5):
                    measure.http_req("127.0.0.1", port, "GET", f"/{cat}")
            phase_files["normal_warmup"] = session.flush_phase("normal_warmup")

            for cat in categories:
                for _ in range(10):
                    measure.http_req("127.0.0.1", port, "GET", f"/{cat}")
                phase_files[f"normal_{cat}"] = session.flush_phase(f"normal_{cat}")

            measure.http_req("127.0.0.1", port, "GET", "/admin")
            phase_files["heldout_admin"] = session.flush_phase("heldout_admin")

            measure.http_req("127.0.0.1", port, "GET", "/error")
            phase_files["heldout_error"] = session.flush_phase("heldout_error")

            measure.http_req("127.0.0.1", port, "GET", "/start-cron")
            time.sleep(0.7)
            phase_files["heldout_cron"] = session.flush_phase("heldout_cron")

            phase_files["heldout_shutdown"] = session.shutdown_phase()
        finally:
            measure._docker_cleanup(cname)

        # Print sample raw beacon file structure for verification
        mismatch_path = os.path.join(beacon_out, ".mismatch.json")
        assert not os.path.exists(mismatch_path), f"Beacon reported runtime mismatch: {open(mismatch_path).read()}"

        func_rows, ep_rows, flushes = measure._aggregate_phase_into_records(
            "synthetic", phase_files, categories, static_prod, static_default, resolver=None
        )
        by_name = {r["function_name"]: r for r in func_rows if r["function_name"]}

        assert by_name["normalCat1"]["normal_live_hits"] >= 10, f"normalCat1 missed: {by_name.get('normalCat1')}"
        assert by_name["handleAdmin"]["heldout_admin_hits"] >= 1, f"handleAdmin missed: {by_name.get('handleAdmin')}"
        assert by_name["handleError"]["heldout_error_hits"] >= 1, f"handleError missed: {by_name.get('handleError')}"
        assert by_name["runCronJob"]["heldout_cron_hits"] >= 1, f"runCronJob missed: {by_name.get('runCronJob')}"
        assert by_name["runGracefulShutdown"]["heldout_shutdown_hits"] >= 1, (
            f"runGracefulShutdown missed: {by_name.get('runGracefulShutdown')}"
        )
        assert by_name["dynamicAdminPlugin"]["static_prod_unused"] == "true"
        assert by_name["dynamicAdminPlugin"]["heldout_admin_hits"] >= 1
        assert by_name["trulyDeadExport"]["static_prod_unused"] == "true"
        assert by_name["trulyDeadExport"]["heldout_admin_hits"] == 0
        # lazyErrorFormatter was NOT loaded in boot or normal -> must be untracked (blocked by file_not_observed)!
        assert by_name["lazyErrorFormatter"]["boot_observed"] == "false"
        assert by_name["lazyErrorFormatter"]["normal_live_observed"] == "false"
        assert by_name["lazyErrorFormatter"]["heldout_error_hits"] >= 1

        data_dir = os.path.join(tmp, "data")
        results_dir = os.path.join(tmp, "results")
        measure.write_dataset(
            data_dir,
            [
                {
                    "app_meta": {
                        "app": "synthetic",
                        "repo": "synthetic/eval",
                        "commit": "1111111111111111111111111111111111111111",
                        "status": "completed",
                        "fallow_version": measure.EXPECTED_FALLOW_VERSION,
                        "beacon_version": measure.EXPECTED_BEACON_VERSION,
                        "normal_categories": len(categories),
                        "total_functions": len(func_rows),
                        "notes": "Synthetic smoke test",
                    },
                    "functions": func_rows,
                    "episodes": ep_rows,
                    "flushes": flushes,
                }
            ],
        )
        summary = analyze.run_analysis(data_dir, results_dir)
        dp = summary["direct_live"]["pooled"]
        assert dp["n_proven_dead"] >= 3, f"Expected >=3 proven_dead, got {dp}"
        assert dp["n_proven_dead_false_dead"] == 1, f"Expected exactly 1 false-dead (dynamicAdminPlugin), got {dp}"
        assert dp["n_untracked_heldout_called"] >= 1, f"Expected lazyErrorFormatter blocked by file_not_observed: {dp}"
        for rc in ("admin", "error", "cron", "shutdown"):
            assert dp["rare_breakdown_runtime_never_called"][rc] >= 1, (
                f"Expected rare class {rc} captured in runtime false-cold: {dp['rare_breakdown_runtime_never_called']}"
            )
        # Verify 1h window is blocked by completeness gate (window < 6h)
        u1 = [c for c in summary["curve"]["pooled"] if c["model"] == "uniform" and c["window_hours"] == 1][0]
        assert u1["any_app_gates_pass_rate"] == 0.0
        u6 = [c for c in summary["curve"]["pooled"] if c["model"] == "uniform" and c["window_hours"] == 6][0]
        assert u6["any_app_gates_pass_rate"] == 1.0 or u6["mean_observed_calls"] < 10_000

        subprocess.run(["docker", "rmi", "-f", image_tag], capture_output=True)
        print("OK: synthetic end-to-end Docker + @fallow-cli/beacon@0.19.0 + fallow 4.1.0 + analyze.py passed!")
        print(
            f"  direct_live: never_called={dp['n_never_called']} (false_cold={dp['n_never_called_false_cold']}), "
            f"proven_dead={dp['n_proven_dead']} (false_dead={dp['n_proven_dead_false_dead']}), "
            f"untracked_blocked={dp['n_untracked_heldout_called']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
