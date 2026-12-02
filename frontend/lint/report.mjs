// SPDX-License-Identifier: Apache-2.0
// What ESLint finds on the page, shown without failing while the page still has findings
// (`npm run lint` fails on them). It fails when ESLint can't run, and when it looked at none of
// the page's TypeScript sources: ESLint opens .js and .mjs files by default, so a count of all
// the files it opened would pass even when the config's globs match nothing.
//
//   npm --prefix frontend/lint run report

import { ESLint } from "eslint";
import { fileURLToPath } from "node:url";

const page = fileURLToPath(new URL("..", import.meta.url));
const eslint = new ESLint({
  cwd: page,
  overrideConfigFile: "lint/eslint.config.js",
});
const results = await eslint.lintFiles(["."]);
const formatter = await eslint.loadFormatter("stylish");
process.stdout.write(await formatter.format(results));

const sources = results.filter((file) => /\.tsx?$/.test(file.filePath));
if (sources.length === 0) {
  console.error(
    "ESLint looked at none of the page's .ts or .tsx files: the files in " +
      "lint/eslint.config.js match nothing under frontend/.",
  );
  process.exit(1);
}
const errors = results.reduce((sum, file) => sum + file.errorCount, 0);
const warnings = results.reduce((sum, file) => sum + file.warningCount, 0);
console.log(
  `ESLint looked at ${sources.length} of the page's .ts and .tsx files: ${errors} errors ` +
    `and ${warnings} warnings, shown without failing yet.`,
);
