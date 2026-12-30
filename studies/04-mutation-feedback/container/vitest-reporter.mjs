// Writes one record per test case, and sets the controls of the judge on each
// project of the workspace. A command-line option does not reach each project.
import { writeFileSync } from "node:fs";
import { relative } from "node:path";

// The variables are gone before a worker starts, so a test cannot read them.
const { STUDY_REPORT: reportPath, STUDY_RUNNER: runnerPath, STUDY_FILES: fileList } = process.env;
delete process.env.STUDY_REPORT;
delete process.env.STUDY_RUNNER;
delete process.env.STUDY_FILES;

/** A path filter of Vitest also matches longer names. Keep only the exact files. */
function selectFiles(project, files) {
  const glob = project.globTestFiles.bind(project);
  project.globTestFiles = async (filters) =>
    Object.fromEntries(Object.entries(await glob(filters)).map(([kind, found]) => [kind, found.filter((f) => files.has(f))]));
}

const describeError = ({ name, message }) => ({ name, message: String(message ?? "").slice(0, 2000) });

export default class StudyReporter {
  onInit(vitest) {
    if (fileList) for (const project of vitest.projects) selectFiles(project, new Set(JSON.parse(fileList)));
    for (const { config, name } of vitest.projects) {
      if (config.runner) throw new Error(`project ${name} has its own test runner`);
      config.runner = runnerPath;
    }
    // Vitest reads some options from the workspace, not from the project.
    for (const { config } of [vitest, ...vitest.projects]) {
      config.retry = 0;
      config.snapshotOptions.updateSnapshot = "none";
    }
  }

  onTestRunEnd(modules, unhandledErrors, reason) {
    const cases = [];
    const files = [];
    for (const module of modules) {
      const file = relative(process.cwd(), module.moduleId);
      const project = module.project?.name ?? "";
      const seen = new Map();
      const suites = [...module.children.allSuites()];
      const errors = [module, ...suites].flatMap((part) => part.errors()).map(describeError);
      files.push({ file, project, state: module.state(), errors });
      for (const testCase of module.children.allTests()) {
        const title = testCase.fullName;
        const index = seen.get(title) ?? 0;
        seen.set(title, index + 1);
        const { state, errors: caseErrors = [] } = testCase.result();
        cases.push({
          file,
          project,
          title,
          index,
          state,
          body: testCase.meta().studyBody ?? "not run",
          reruns: (testCase.diagnostic()?.retryCount ?? 0) + (testCase.diagnostic()?.repeatCount ?? 0),
          errors: caseErrors.map(describeError),
        });
      }
    }
    const report = { reason, files, cases, unhandled_errors: unhandledErrors.map(describeError) };
    writeFileSync(reportPath, JSON.stringify(report));
  }
}
