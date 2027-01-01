/**
 * Deterministic @fallow-cli/beacon@0.19.0 preload harness for Study 07.
 *
 * Loaded via NODE_OPTIONS="--import /opt/fallow-beacon/preload.mjs" with
 * NODE_V8_COVERAGE set. Writes real CoveragePayload JSON files via
 * transport: "fs" on every SIGUSR2 signal and drains final shutdown coverage
 * after the host application finishes its SIGTERM handler.
 */

import * as fs from "node:fs";
import * as path from "node:path";
import { createNodeBeacon } from "@fallow-cli/beacon";

const outDir = process.env.FALLOW_BEACON_OUT_DIR || "/data/beacon-out";
const projectId = process.env.FALLOW_PROJECT_ID || "eval-app";
const commitSha = process.env.FALLOW_COMMIT_SHA || "0000000000000000000000000000000000000000";

fs.mkdirSync(outDir, { recursive: true });

const mismatches = [];
const beacon = createNodeBeacon({
  transport: "fs",
  writeToDir: outDir,
  projectId,
  commitSha,
  coverageOrigin: "production",
  runtimeSurface: "server",
  coverageSource: "v8",
  flushIntervalMs: 0,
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
      await beacon.flush({ timeoutMs: 10_000 });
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

process.on("SIGUSR2", () => {
  void enqueueFlush("sigusr2");
});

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
