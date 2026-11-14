/** Numeric values under these top-level groups are lengths and get a `px` unit. */
const UNITLESS_GROUPS = new Set(["font.weight", "font.lineHeight"]);

type TokenTree = { readonly [key: string]: string | number | TokenTree };

function kebab(segment: string): string {
  return segment
    .replace(/\./g, "-")
    .replace(/([a-z0-9])([A-Z])/g, "$1-$2")
    .toLowerCase();
}

function flatten(tree: TokenTree, path: string[]): [string, string][] {
  return Object.entries(tree).flatMap(([key, value]): [string, string][] => {
    const next = [...path, key];
    if (typeof value === "object") {
      return flatten(value, next);
    }
    const name = `--${next.map(kebab).join("-")}`;
    if (typeof value === "string") {
      return [[name, value]];
    }
    const unitless = UNITLESS_GROUPS.has(next.slice(0, 2).join("."));
    return [[name, unitless ? String(value) : `${value}px`]];
  });
}

/** Flattens the token object into CSS custom properties on `:root`. */
export function toCss(tree: TokenTree): string {
  const lines = flatten(tree, []).map(([name, value]) => `  ${name}: ${value};`);
  return [
    "/* Generated from src/tokens.ts by scripts/build-css.ts. Do not edit. */",
    ":root {",
    ...lines,
    "}",
    "",
  ].join("\n");
}
