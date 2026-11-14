import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { toCss } from "../src/css.ts";
import { tokens } from "../src/tokens.ts";

const out = join(dirname(fileURLToPath(import.meta.url)), "..", "dist", "tokens.css");
mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, toCss(tokens));
console.log(`wrote ${out}`);
