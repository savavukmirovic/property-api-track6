/** Colour, type size and touch target shared by the web app and, later, Expo. */

export const color = {
  text: "#1A1A1A",
  textMuted: "#5C5C5C",
  surface: "#FFFFFF",
  loaded: "#146C43",
  empty: "#5E3A8C",
  stale: "#8A5A00",
  failed: "#B42318",
} as const;

export const fontSize = {
  body: 16,
} as const;

export const touchTarget = {
  min: 44,
} as const;

export const space = {
  xs: 8,
  sm: 12,
  md: 16,
  lg: 24,
} as const;

/** CSS custom properties for the values above. Inject once, at :root. */
export function cssVariables(): string {
  return [
    ":root {",
    `  --color-text: ${color.text};`,
    `  --color-text-muted: ${color.textMuted};`,
    `  --color-surface: ${color.surface};`,
    `  --color-loaded: ${color.loaded};`,
    `  --color-empty: ${color.empty};`,
    `  --color-stale: ${color.stale};`,
    `  --color-failed: ${color.failed};`,
    `  --font-body: ${fontSize.body}px;`,
    `  --touch-min: ${touchTarget.min}px;`,
    `  --space-xs: ${space.xs}px;`,
    `  --space-sm: ${space.sm}px;`,
    `  --space-md: ${space.md}px;`,
    `  --space-lg: ${space.lg}px;`,
    "}",
  ].join("\n");
}
