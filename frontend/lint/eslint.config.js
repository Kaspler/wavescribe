// SPDX-License-Identifier: Apache-2.0
// ESLint for the page: React's rules of hooks and typescript-eslint's recommended rules. It is a
// package of its own because typescript-eslint parses with TypeScript 6, while the page compiles
// with TypeScript 7; the page's build never needs it. Paths are the page's (frontend/):
//
//   npm ci --prefix frontend/lint && npm --prefix frontend/lint run lint

import js from "@eslint/js";
import { defineConfig } from "eslint/config";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default defineConfig({
  files: ["src/**/*.{ts,tsx}", "*.ts"],
  extends: [
    js.configs.recommended,
    tseslint.configs.recommended,
    reactHooks.configs.flat.recommended,
  ],
});
