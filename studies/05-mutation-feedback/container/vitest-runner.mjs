// Records what the body of each test did, apart from its hooks and cleanup. It
// also turns off the retries and repeats that a test sets for itself.
import * as vitest from "vitest";

const EARLY_MS = 5;

// A fake timer of a test cannot replace this reference.
const now = performance.now.bind(performance);

// Vitest 4.1 and later export `TestRunner`. Earlier versions have two subpaths.
const Base = vitest.TestRunner ?? (await import("vitest/runners")).VitestTestRunner;
const getTestFn = Base.getTestFn ?? (await import("vitest/suite")).getFn;

/**
 * The state of the `expect` that Vitest checks after the body. A read of
 * `context.expect` without `_local` makes Vitest check the wrong one.
 */
const expectState = (test) => (test.context._local ? test.context.expect : vitest.expect).getState();

export default class StudyRunner extends Base {
  #requirements = new WeakMap();

  async onBeforeRunTask(test) {
    test.retry = 0;
    test.repeats = 0;
    await super.onBeforeRunTask?.(test);
  }

  async runTask(test) {
    const started = now();
    const earlierErrors = test.result?.errors?.length ?? 0;
    const before = { ...expectState(test) };
    test.meta.studyBody = "running";
    try {
      await getTestFn(test)();
      // A soft assertion adds an error without a throw.
      test.meta.studyBody = (test.result?.errors?.length ?? 0) > earlierErrors ? "failed" : "passed";
    } catch (error) {
      // A timer can fire a little early. A body can also throw this message itself.
      const isTimeout =
        String(error?.message).startsWith(`Test timed out in ${test.timeout}ms`) && now() - started >= test.timeout - EARLY_MS;
      test.meta.studyBody = isTimeout ? "timeout" : "failed";
      throw error;
    }
    // `expect.assertions` and `expect.hasAssertions` make a new value for each call.
    const after = expectState(test);
    this.#requirements.set(test, {
      count: after.expectedAssertionsNumberErrorGen !== before.expectedAssertionsNumberErrorGen,
      any: after.isExpectingAssertionsError !== before.isExpectingAssertionsError,
    });
  }

  // Vitest checks the number of assertions here. Only a number that the body
  // asks for is a failure of the body.
  async onAfterTryTask(test, options) {
    try {
      await super.onAfterTryTask?.(test, options);
    } catch (error) {
      const fromBody = this.#requirements.get(test);
      const { assertionCalls, expectedAssertionsNumber: expected, isExpectingAssertions } = expectState(test);
      const missesCount = (expected ?? null) !== null && assertionCalls !== expected;
      const missesAny = isExpectingAssertions && assertionCalls === 0;
      if ((missesCount && fromBody?.count) || (missesAny && fromBody?.any)) test.meta.studyBody = "failed";
      throw error;
    }
  }
}
