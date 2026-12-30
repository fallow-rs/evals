Write tests for these source files:

{{TARGET_FILES}}

Read the files, their callers, and the existing tests first. For each behavior,
write a test that fails when the code is wrong: a different operator, a
different constant, a removed condition, or a removed call.

Rules:

- Change only test files. Do not change source files, configuration, or
  dependencies.
- Test behavior through the public interface. Do not test implementation details.
- Follow the style and the location of the existing tests.
- Each test must pass on the current code. Run the tests with: {{TEST_COMMAND}}

Stop when the tests protect the behavior of these files.
