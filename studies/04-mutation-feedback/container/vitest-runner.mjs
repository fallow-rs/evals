// Records what the body of each test did, apart from its hooks and cleanup. It
// also turns off the retries and repeats that a test sets for itself.
import * as vitest from "vitest";

// Vitest 4.1 and later export `TestRunner`. Earlier versions have two subpaths.
const Base = vitest.TestRunner ?? (await import("vitest/runners")).VitestTestRunner;
const getTestFn = Base.getTestFn ?? (await import("vitest/suite")).getFn;

// A fake timer of a test cannot replace this reference.
const now = performance.now.bind(performance);

/**
 * True when a hook or the config already asks for a number of assertions.
 * `_local` tells which `expect` Vitest checks. A read of `context.expect`
 * without it makes Vitest check the wrong one.
 */
const expectsAssertions = (test) => {
  const state = (test.context._local ? test.context.expect : vitest.expect).getState();
  return state.isExpectingAssertions || (state.expectedAssertionsNumber ?? null) !== null;
};

export default class StudyRunner extends Base {
  #outsideCount = new WeakSet();

  async onBeforeRunTask(test) {
    test.retry = 0;
    test.repeats = 0;
    await super.onBeforeRunTask?.(test);
  }

  async runTask(test) {
    const started = now();
    const earlierErrors = test.result?.errors?.length ?? 0;
    if (expectsAssertions(test)) this.#outsideCount.add(test);
    test.meta.studyBody = "running";
    try {
      await getTestFn(test)();
      // A soft assertion adds an error without a throw.
      test.meta.studyBody = (test.result?.errors?.length ?? 0) > earlierErrors ? "failed" : "passed";
    } catch (error) {
      const expired = test.timeout > 0 && now() - started >= test.timeout;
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
      if (!this.#outsideCount.has(test)) test.meta.studyBody = "failed";
      throw error;
    }
  }
}
