/**
 * Deterministic @fallow-cli/beacon@0.19.0 preload harness for Study 07.
 *
 * Loaded via NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs" with
 * NODE_V8_COVERAGE set. Only activates on the Node.js main thread so ESM
 * loader worker threads (such as tsx) never hijack flush requests.
 */

import * as fs from "node:fs";
import * as path from "node:path";
import { isMainThread } from "node:worker_threads";
import { createNodeBeacon } from "@fallow-cli/beacon";

if (isMainThread) {
  const outDir = process.env.FALLOW_BEACON_OUT_DIR || "/data/beacon-out";
  const projectId = process.env.FALLOW_PROJECT_ID || "eval-app";
  const commitSha = process.env.FALLOW_COMMIT_SHA || "0000000000000000000000000000000000000000";
  const allowWorkspaceNodeModules = process.env.FALLOW_ALLOW_WORKSPACE_NODE_MODULES === "1";

  fs.mkdirSync(outDir, { recursive: true });

  const denyPaths = allowWorkspaceNodeModules
    ? [
        /^\/app\/node_modules\//,
        /\/opt\/fallow-beacon\//,
        /^\/usr\//,
        /^node:/,
      ]
    : undefined;

  const mismatches = [];
  const beacon = createNodeBeacon({
    transport: "fs",
    writeToDir: outDir,
    projectId,
    commitSha,
    coverageOrigin: "production",
    runtimeSurface: "server",
    coverageSource: "v8",
    snapshotSchedule: "manual",
    flushIntervalMs: 0,
    ...(denyPaths ? { denyPaths } : {}),
    onRuntimeMismatch: (detail) => {
      mismatches.push(detail);
      try {
        fs.writeFileSync(
          path.join(outDir, ".mismatch.json"),
          JSON.stringify(mismatches, null, 2),
          "utf8",
        );
      } catch {
        // Ignore diagnostic write error.
      }
    },
  });

  beacon.start();

  let flushSeq = 0;
  let flushInFlight = Promise.resolve();

  function writeAck(seq, tag) {
    const ackPath = path.join(outDir, `.flush-ack-${seq}.json`);
    const tmpPath = `${ackPath}.tmp`;
    fs.writeFileSync(
      tmpPath,
      JSON.stringify({ seq, tag, ts: new Date().toISOString(), pid: process.pid }),
      "utf8",
    );
    fs.renameSync(tmpPath, ackPath);
  }

  function enqueueFlush(tag) {
    flushInFlight = flushInFlight
      .then(async () => {
        flushSeq += 1;
        const mySeq = flushSeq;
        await beacon.flush({ timeoutMs: 15_000 });
        writeAck(mySeq, tag);
      })
      .catch((err) => {
        try {
          fs.writeFileSync(
            path.join(outDir, ".flush-error.txt"),
            String(err && err.stack ? err.stack : err),
            "utf8",
          );
        } catch {
          // Ignore diagnostic write error.
        }
      });
    return flushInFlight;
  }

  let nextReqSeq = 1;
  const reqTimer = setInterval(() => {
    const reqPath = path.join(outDir, `.flush-req-${nextReqSeq}`);
    if (fs.existsSync(reqPath)) {
      const seq = nextReqSeq;
      nextReqSeq += 1;
      try {
        fs.unlinkSync(reqPath);
      } catch {
        // Ignore cleanup error.
      }
      void enqueueFlush(`file_req_${seq}`);
    }
  }, 50);
  if (typeof reqTimer.unref === "function") reqTimer.unref();

  let shuttingDown = false;
  let drainedOnExit = false;
  const originalExit = process.exit.bind(process);

  process.on("SIGTERM", () => {
    shuttingDown = true;
  });

  process.exit = function patchedExit(code) {
    if (!shuttingDown || drainedOnExit) {
      return originalExit(code);
    }
    drainedOnExit = true;
    const exitCode = code === undefined ? process.exitCode || 0 : code;
    const timer = setTimeout(() => {
      originalExit(exitCode);
    }, 8_000);
    if (typeof timer.unref === "function") timer.unref();

    Promise.resolve()
      .then(() => enqueueFlush("shutdown_exit"))
      .then(() => beacon.stop({ timeoutMs: 5_000 }))
      .catch(() => undefined)
      .finally(() => {
        clearTimeout(timer);
        originalExit(exitCode);
      });
  };

  process.on("beforeExit", () => {
    if (shuttingDown && !drainedOnExit) {
      drainedOnExit = true;
      void enqueueFlush("shutdown_before_exit").then(() => beacon.stop({ timeoutMs: 5_000 }));
    }
  });
}
