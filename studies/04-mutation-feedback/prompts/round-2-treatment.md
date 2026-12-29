Continue with the tests for the same files. Find behavior that the tests do not
protect yet: a change to the code that would not make any test fail. Add or
improve tests for it.

Each change in this list survived the tests, or is in code that no test reached.
The status shows which:

{{SURVIVING_MUTANTS}}

Some changes cannot affect any valid input. Do not write a test for those.

The same rules apply. Change only test files, and run the tests with:
{{TEST_COMMAND}}
