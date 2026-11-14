import assert from "node:assert/strict";
import { test } from "node:test";

import { toCss } from "../src/css.ts";
import { tokens } from "../src/tokens.ts";

const css = toCss(tokens);

test("colours keep their hex value under a kebab-case name", () => {
  assert.match(css, /--color-text-primary: #14161F;/);
  assert.match(css, /--color-state-failed-panel-bg: #FDECEA;/);
  assert.match(css, /--color-match-fallback-row-border: #B87A1E;/);
});

test("lengths get px, fractional space keys become dashes", () => {
  assert.match(css, /--font-size-body: 16px;/);
  assert.match(css, /--space-2-5: 10px;/);
  assert.match(css, /--radius-xl: 14px;/);
  assert.match(css, /--size-icon-alert: 28px;/);
});

test("weights and line heights stay unitless", () => {
  assert.match(css, /--font-weight-bold: 700;/);
  assert.match(css, /--font-line-height-body: 1.5;/);
});

test("every leaf token is emitted exactly once", () => {
  const countLeaves = (node: object): number =>
    Object.values(node).reduce<number>(
      (sum, value: unknown) =>
        sum + (typeof value === "object" && value !== null ? countLeaves(value) : 1),
      0,
    );
  const declarations = css.match(/^ {2}--[a-z0-9-]+: /gm) ?? [];
  assert.equal(declarations.length, countLeaves(tokens));
  assert.equal(new Set(declarations).size, declarations.length);
});
