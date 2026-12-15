import js from "@eslint/js";
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

// Lints the TypeScript modules. `.astro` files are checked by `astro check`.
export default defineConfig(
  { ignores: ["dist/**", "node_modules/**", ".astro/**", "public/**"] },
  js.configs.recommended,
  tseslint.configs.recommended,
  {
    files: ["**/*.ts"],
    rules: {
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_" }],
    },
  },
);
