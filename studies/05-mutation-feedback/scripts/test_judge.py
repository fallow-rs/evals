#!/usr/bin/env python3
"""Check the test-case classification of the judge on real Vitest versions.

Usage: test_judge.py [--versions 4.0.18 4.1.12 5.1.2]
"""

import argparse
import sys

import harness

CASES = """
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
it("pass", () => expect(1).toBe(1));
it("assertion", () => expect(1).toBe(2));
it("throws", () => { throw new TypeError("x"); });
it("soft", () => { expect.soft(1).toBe(2); });
it("assertion count", () => { expect.assertions(1); });
it("early timer", () => new Promise(() => {}), 10.99);
it("fake timeout text with the real limit", () => { throw new Error("Test timed out in 50ms."); }, 50);
it("fake timeout text", () => { throw new Error("Test timed out in 5ms."); });
it("timeout", () => new Promise(() => {}), 50);
let runs = 0;
it("real timeout with fake timers", async () => { vi.useFakeTimers(); await new Promise(() => {}); }, 50);
it("own retry", { retry: 2 }, () => { expect(++runs).toBe(2); });
it("missing snapshot", () => { expect(1).toMatchSnapshot(); });
it("finished hook", () => { onTestFinished(() => { throw new Error("x"); }); });
describe("a", () => { beforeEach(() => { throw new Error("x"); }); it("before", () => {}); });
describe("b", () => { afterEach(() => { throw new Error("x"); }); it("after", () => {}); });
describe("c", () => { beforeEach(() => () => { throw new Error("x"); }); it("cleanup", () => {}); });
describe("d", () => { beforeEach(() => { expect.soft(1).toBe(2); }); it("soft in hook", () => {}); });
describe("e", () => { beforeEach(() => { expect.assertions(1); }); it("count in hook", () => {}); });
describe("f", () => { beforeEach(({ expect }) => { expect.assertions(1); }); it("local count in hook", () => {}); });
describe("g", () => { beforeEach(() => { expect.hasAssertions(); }); it("own count", () => { expect.assertions(2); expect(1).toBe(1); }); });
describe("h", () => { beforeEach(() => { expect.assertions(1); }); it("own any", () => { expect.hasAssertions(); }); });
it("local count", ({ expect }) => { expect.assertions(1); });
it("repeats", { repeats: 2 }, () => { expect(1).toBe(1); });
it.concurrent("concurrent", async ({ expect }) => { expect(1).toBe(2); });
it.each([1, 2])("each %i", (n) => expect(n).toBe(1));
it.fails("fails", () => expect(1).toBe(2));
it.extend({ value: async ({}, use) => { await use(1); } })("fixture", ({ value }) => expect(value).toBe(2));
it("same", () => {});
it("same", () => expect(1).toBe(2));
it.skip("skipped", () => {});
"""
AROUND = """
import { aroundEach, it } from "vitest";
aroundEach(async (run) => { await run(); throw new Error("x"); });
it("around", () => {});
"""
VALID = {("assertion", 0), ("throws", 0), ("soft", 0), ("assertion count", 0), ("local count", 0), ("own count", 0), ("own any", 0), ("fake timeout text with the real limit", 0), ("fake timeout text", 0),
         ("own retry", 0), ("concurrent", 0), ("each 2", 0), ("fixture", 0), ("missing snapshot", 0), ("same", 1)}
PASS = {("pass", 0), ("same", 0), ("repeats", 0), ("each 1", 0), ("fails", 0)}
CONFIG = 'export default { test: { update: true, projects: [{ extends: true, test: { name: "unit" } }] } };\n'


def check(version):
    around = version.split(".")[:2] != ["4", "0"]
    with harness.container(harness.BASE_IMAGE, network="bridge") as box:
        box.write({"package.json": b'{"type":"module"}', "vitest.config.js": CONFIG.encode(),
                   "a.test.js": CASES.encode(), "a.test.jsx": b'Promise.reject(new Error("other file"));\n',
                   "A.test.js": b'throw new Error("x");\n', "a.test.js.extra.test.js": b'throw new Error("x");\n',
                   "uses.test.js": b'import { value } from "./uses.test.js.data.test.js"; import { it, expect } from "vitest"; it("uses", () => expect(value).toBe(1));\n',
                   "uses.test.js.data.test.js": b'export const value = 1;\n',
                   "load.test.js": b'throw new Error("x");\n', "skip.test.js": b'import { it } from "vitest"; it.skip("s", () => {});\n',
                   "late.test.js": b'import { it } from "vitest"; it("late", () => { Promise.reject(new Error("x")); });\n',
                   **({"around.test.js": AROUND.encode()} if around else {})})
        box.must(f"npm install --silent --no-audit --no-fund vitest@{version}")
        where = (harness.WORK, "npx --no-install vitest run", "")

        def run(name):
            return harness.run_vitest(box, where, files=[name])

        report = run("a.test.js")
        keys = {kind: {(c["title"].split(" > ")[-1], c["index"]) for c in report["cases"] if accept(c)}
                for kind, accept in (("valid", harness.is_valid_failure), ("pass", harness.is_pass))}
        assert keys == {"valid": VALID, "pass": PASS}, keys
        assert harness.problem(report) is None, harness.problem(report)
        assert {c["file"] for c in report["cases"]} == {"a.test.js"}
        assert box.exec("ls __snapshots__")[0], "Vitest wrote a snapshot"
        assert harness.failure(run("uses.test.js"), ["uses.test.js"]) is None
        assert "did not load" in harness.problem(run("load.test.js"))
        assert "no passing case" in harness.failure(run("skip.test.js"), ["skip.test.js"])
        assert "unhandled error" in harness.problem(run("late.test.js"))
        if around:
            assert not [c for c in run("around.test.js")["cases"] if harness.is_valid_failure(c)]
    print(f"OK: Vitest {version}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--versions", nargs="+", default=["4.0.18", "4.1.12", "5.1.2"])
    for version in parser.parse_args().versions:
        check(version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
