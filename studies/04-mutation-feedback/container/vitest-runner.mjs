// Records what the body of each test did, apart from its hooks and cleanup. It
// also turns off the retries that a test sets for itself.
import * as vitest from "vitest";

// Vitest 4.1 and later export `TestRunner`. Earlier versions have two subpaths.
const Base = vitest.TestRunner ?? (await import("vitest/runners")).VitestTestRunner;
const getTestFn = Base.getTestFn ?? (await import("vitest/suite")).getFn;

export default class StudyRunner extends Base {
  async onBeforeRunTask(test) {
    test.retry = 0;
    await super.onBeforeRunTask?.(test);
  }

  async runTask(test) {
    const started = performance.now();
    test.meta.studyBody = "running";
    try {
      await getTestFn(test)();
      // A soft assertion fails the test without an error.
      test.meta.studyBody = test.result?.state === "fail" ? "failed" : "passed";
    } catch (error) {
      const expired = test.timeout > 0 && performance.now() - started >= test.timeout;
      const isTimeout = expired && String(error?.message).startsWith("Test timed out in ");
      test.meta.studyBody = isTimeout ? "timeout" : "failed";
      throw error;
    }
  }

  // Vitest checks `expect.assertions` and `expect.hasAssertions` here.
  async onAfterTryTask(test, options) {
    try {
      await super.onAfterTryTask?.(test, options);
    } catch (error) {
      test.meta.studyBody = "failed";
      throw error;
    }
  }
}
