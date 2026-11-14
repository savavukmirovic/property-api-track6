import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await page.evaluate(() => document.fonts.ready);
});

test("search form is labelled and keeps the query", async ({ page }) => {
  await expect(page.getByRole("heading", { level: 1, name: "Find a property" })).toBeVisible();
  const input = page.getByRole("searchbox", { name: "Search an address or BBL" });
  await input.fill("350 5th Ave");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/\?q=350\+5th\+Ave/);
  await expect(input).toHaveValue("350 5th Ave");
});

test("failed never looks like empty", async ({ page }) => {
  const failed = page.getByRole("region", { name: "Violations" });
  await expect(failed.getByRole("alert")).toContainText("We could not load violations");
  await expect(failed.getByText("could not load", { exact: true })).toBeVisible();
  await expect(failed.getByRole("button", { name: "Retry Violations" })).toBeVisible();

  const empty = page.getByRole("region", { name: "Sale history" });
  await expect(empty.getByText("No sales on record")).toBeVisible();
  await expect(empty.getByRole("alert")).toHaveCount(0);
  await expect(empty.getByRole("button")).toHaveCount(0);
});

test("every settled panel shows its own as-of date or says it failed", async ({ page }) => {
  for (const name of ["Ownership", "Sale history", "Permits"]) {
    await expect(page.getByRole("region", { name }).getByText(/^as of /)).toBeVisible();
  }
  await expect(page.getByRole("region", { name: "Zoning" }).getByRole("status")).toHaveAttribute(
    "aria-busy",
    "true",
  );
});

test("page is axe clean", async ({ page }) => {
  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
});

test("page matches the design", async ({ page }) => {
  await expect(page).toHaveScreenshot("home.png", { fullPage: true });
});
