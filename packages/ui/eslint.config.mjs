import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";
import jsxA11y from "eslint-plugin-jsx-a11y";

export default defineConfig([
  ...nextVitals,
  ...nextTs,
  { rules: jsxA11y.flatConfigs.recommended.rules },
  {
    files: ["src/**/*.tsx"],
    ignores: ["src/**/*.stories.tsx", "src/**/*.test.tsx"],
    rules: {
      "react/forbid-dom-props": ["error", { forbid: ["style"] }],
      "import/no-default-export": "error",
    },
  },
  {
    settings: { next: { rootDir: "." } },
    rules: { "@next/next/no-html-link-for-pages": "off" },
  },
  globalIgnores(["storybook-static/**", "test-results/**", "playwright-report/**"]),
]);
