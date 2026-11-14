import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => document.fonts.ready);
});

test("search form is labelled and keeps the query", async ({ page }) => {
  await expect(page.getByRole("heading", { level: 1, name: "NYC Due Diligence" })).toBeVisible();
  const input = page.getByRole("searchbox", { name: "Search an address or BBL" });
  await input.fill("350 5th Ave");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(input).toHaveValue("350 5th Ave");
});

test("failed never looks like empty on the panel pattern page", async ({ page }) => {
  await page.goto("/dev/panels");
  const failed = page.getByRole("region", { name: "Violations" });
  await expect(failed.getByRole("alert")).toContainText("We could not load violations");
  await expect(failed.getByRole("button", { name: "Retry Violations" })).toBeVisible();

  const empty = page.getByRole("region", { name: "Sale history" });
  await expect(empty.getByText("No sales on record")).toBeVisible();
  await expect(empty.getByRole("alert")).toHaveCount(0);
});

test("profile panels say failed when the BFF is down", async ({ page }) => {
  await page.route("**/api/properties/**", async (route) => {
    await route.fulfill({ status: 503, body: JSON.stringify({ error: "upstream_unavailable" }) });
  });
  await page.goto("/properties/1015590019");
  await expect(page.getByText("Risk score unavailable")).toBeVisible();
  for (const name of ["Ownership", "Sale history", "Permits", "Violations"]) {
    await expect(page.getByRole("region", { name }).getByText(/could not load/i)).toBeVisible();
  }
});

test("page is axe clean", async ({ page }) => {
  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
});