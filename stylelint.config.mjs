/**
 * Only tokens reach the screen. Hex values live in packages/design-tokens, which has no
 * CSS of its own; everything else styles through var(--…).
 */
export default {
  rules: {
    "color-no-hex": true,
    "color-named": "never",
    "function-disallowed-list": ["rgb", "rgba", "hsl", "hsla"],
    "declaration-property-unit-disallowed-list": {
      "font-size": ["px", "rem", "em", "pt"],
      "/^font$/": ["px", "rem", "em", "pt"],
    },
  },
  overrides: [
    {
      files: ["**/*.print.css"],
      rules: { "declaration-property-unit-disallowed-list": null },
    },
  ],
};
