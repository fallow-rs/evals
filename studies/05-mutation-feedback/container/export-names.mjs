// Prints the sorted export names of each file as JSON. A re-export of a whole
// module counts as `* from <module>`.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const globalRoot = execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim();
const { parseSync } = createRequire(`${globalRoot}/`)("oxc-parser");

const names = {};
for (const file of process.argv.slice(2)) {
  const { module, errors } = parseSync(file, readFileSync(file, "utf8"));
  if (errors.some((error) => error.severity === "Error")) {
    console.error(`${file}: ${errors[0].message}`);
    process.exit(3);
  }
  // The parser lists no exports for CommonJS.
  if (!module.hasModuleSyntax) {
    console.error(`${file}: not an ES module`);
    process.exit(3);
  }
  names[file] = module.staticExports
    .flatMap((statement) => statement.entries)
    .map((entry) => {
      if (entry.exportName.kind === "Default") return "default";
      return entry.exportName.name ?? `* from ${entry.moduleRequest?.value}`;
    })
    .sort();
}
console.log(JSON.stringify(names));
