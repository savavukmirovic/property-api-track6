import { readFileSync } from "node:fs";
import { join } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

type IndexEntry = { id: string; type: "story" | "docs"; title: string; name: string };

const index = JSON.parse(
  readFileSync(join(import.meta.dirname, "..", "storybook-static", "index.json"), "utf8"),
) as { entries: Record<string, IndexEntry> };

const stories = Object.values(index.entries).filter((entry) => entry.type === "story");

/** Page-level rules do not apply to a component rendered alone in an iframe. */
const PAGE_RULES = ["region", "landmark-one-main", "page-has-heading-one", "heading-order"];

for (const story of stories) {
  test(`${story.title} / ${story.name}`, async ({ page }) => {
    await page.goto(`/iframe.html?id=${story.id}&viewMode=story`);
    const root = page.locator("#storybook-root");
    await expect(root.locator(":scope > *").first()).toBeAttached();
    await page.evaluate(() => document.fonts.ready);

    await expect(root).toHaveScreenshot(`${story.id}.png`);

    const axe = await new AxeBuilder({ page })
      .include("#storybook-root")
      .disableRules(PAGE_RULES)
      .analyze();
    expect(axe.violations, JSON.stringify(axe.violations, null, 2)).toEqual([]);
  });
}
