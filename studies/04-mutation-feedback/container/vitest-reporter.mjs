// Writes one record per test case to $STUDY_REPORT. The judge needs more than the
// JSON reporter of Vitest gives: which phase of a test failed.
import { writeFileSync } from "node:fs";
import { relative } from "node:path";

const TIMEOUT = /^(Test|Hook) timed out in /;

/** A test body failed only when each `beforeEach` hook of the test passed. */
const failurePhase = (testCase, errors) => {
  const hooks = testCase.task?.result?.hooks ?? {};
  if (errors.some((error) => TIMEOUT.test(error.message ?? ""))) return "timeout";
  if (hooks.beforeEach && hooks.beforeEach !== "pass") return "hook";
  if (hooks.afterEach && hooks.afterEach !== "pass") return "hook";
  return "body";
};

export default class StudyReporter {
  onTestRunEnd(modules, unhandledErrors, reason) {
    const cases = [];
    const moduleErrors = [];
    for (const module of modules) {
      const file = relative(process.cwd(), module.moduleId);
      const seen = new Map();
      for (const error of module.errors()) moduleErrors.push({ file, message: error.message });
      for (const suite of module.children.allSuites()) {
        for (const error of suite.errors()) moduleErrors.push({ file, message: error.message });
      }
      for (const testCase of module.children.allTests()) {
        const title = testCase.fullName;
        const index = seen.get(title) ?? 0;
        seen.set(title, index + 1);
        const result = testCase.result();
        const errors = result.errors ?? [];
        cases.push({
          file,
          project: module.project?.name ?? "",
          title,
          index,
          state: result.state,
          ...(result.state === "failed"
            ? {
                phase: failurePhase(testCase, errors),
                errors: errors.map((error) => ({
                  name: error.name,
                  message: String(error.message ?? "").slice(0, 2000),
                })),
              }
            : {}),
        });
      }
    }
    const report = {
      reason,
      cases,
      module_errors: moduleErrors,
      unhandled_errors: unhandledErrors.map((error) => ({ message: String(error.message) })),
    };
    writeFileSync(process.env.STUDY_REPORT, JSON.stringify(report));
  }
}
