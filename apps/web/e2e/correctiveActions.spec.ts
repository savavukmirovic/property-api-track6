import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

import {
  EXAMPLE_BBL,
  PUBLIC_APPROVED,
  REVIEWER_AWAITING,
} from "../src/features/correctiveActions/fixtures";

const PROFILE = `/properties/${EXAMPLE_BBL}`;
const TOKEN = "e2e-reviewer-token";
const REVIEWER = { id: "reviewer", email: "reviewer@example.com", role: "reviewer", displayName: "E2E Reviewer" };
// Only in the draft: never on screen for anyone but the reviewer.
const DRAFT_ONLY = "AC 28-301.1";

/**
 * The BFF, mocked. Like the real one, it answers by the session: the reviewer's answer only
 * for the reviewer's token, the public answer otherwise. The profile itself is down, which
 * the corrective-actions panel does not depend on.
 */
async function mockBff(page: Page, options: { reviewer: boolean; failing?: boolean }): Promise<void> {
  let signedIn = options.reviewer;
  await page.route("**/api/properties/**", (route) =>
    route.fulfill({ status: 503, json: { error: "upstream_unavailable", message: "down" } }),
  );
  await page.route("**/api/properties/*/corrective-actions", (route) => {
    if (options.failing) {
      return route.fulfill({ status: 503, json: { error: "upstream_unavailable", message: "down" } });
    }
    const asReviewer = route.request().headers()["authorization"] === `Bearer ${TOKEN}`;
    return route.fulfill({ json: asReviewer ? REVIEWER_AWAITING : PUBLIC_APPROVED });
  });
  await page.route("**/api/auth/refresh", (route) =>
    signedIn ? route.fulfill({ json: { accessToken: TOKEN } }) : route.fulfill({ status: 401, json: {} }),
  );
  await page.route("**/api/auth/me", (route) => route.fulfill({ json: { user: REVIEWER } }));
  await page.route("**/api/auth/logout", (route) => {
    signedIn = false;
    return route.fulfill({ status: 204, body: "" });
  });
}

function panel(page: Page) {
  return page.getByRole("region", { name: "Corrective actions" });
}

test("a viewer sees the approved report, no Generate and no draft", async ({ page }) => {
  await mockBff(page, { reviewer: false });
  await page.goto(PROFILE);
  await expect(panel(page).getByText("AC 27-2005 — Duties of owner")).toBeVisible();
  await expect(page.getByRole("button", { name: "Generate draft" })).toHaveCount(0);
  await expect(page.getByText(DRAFT_ONLY)).toHaveCount(0);
});

test("failed never looks like none", async ({ page }) => {
  await mockBff(page, { reviewer: false, failing: true });
  await page.goto(PROFILE);
  await expect(panel(page).getByRole("alert")).toContainText("We could not load corrective actions");
  await expect(panel(page).getByText("No corrective-action report has been approved")).toHaveCount(0);
});

test("the reviewer sees the draft and its review form, with a reason Generate is off", async ({ page }) => {
  await mockBff(page, { reviewer: true });
  await page.goto(PROFILE);
  await expect(page.getByRole("form", { name: /Review of draft/ })).toBeVisible();
  await expect(page.getByText(DRAFT_ONLY).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Generate draft" })).toBeDisabled();
  await expect(page.getByText("The newest draft awaits review")).toBeVisible();
});

test("the reviewer sees the judge's advice beside each finding; nobody else does", async ({ page }) => {
  await mockBff(page, { reviewer: true });
  await page.goto(PROFILE);
  const form = page.getByRole("form", { name: /Review of draft/ });
  await expect(form.getByText(/Second opinion from qwen3:14b-q4_K_M, advice only: no concerns/)).toBeVisible();
  await expect(form.getByText(/advice only: may fail R3/)).toBeVisible();

  await page.emulateMedia({ media: "print" });
  await page.goto(`${PROFILE}/report`);
  await expect(page.getByText(/Second opinion/)).toHaveCount(0);
});

test("a viewer never sees the judge's advice", async ({ page }) => {
  await mockBff(page, { reviewer: false });
  await page.goto(PROFILE);
  await expect(panel(page).getByText("AC 27-2005 — Duties of owner")).toBeVisible();
  await expect(page.getByText(/Second opinion/)).toHaveCount(0);
});

test("no draft is left on screen after the reviewer signs out", async ({ page }) => {
  await mockBff(page, { reviewer: true });
  await page.goto(PROFILE);
  await expect(page.getByText(DRAFT_ONLY).first()).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL("/");
  await page.goBack();
  await expect(panel(page).getByText("AC 27-2005 — Duties of owner")).toBeVisible();
  await expect(page.getByText(DRAFT_ONLY)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Generate draft" })).toHaveCount(0);
});

test("print shows only the approved report, and says the draft is left out", async ({ page }) => {
  await mockBff(page, { reviewer: true });
  await page.emulateMedia({ media: "print" });
  await page.goto(`${PROFILE}/report`);
  const section = page.getByRole("region", { name: "Corrective actions" });
  await expect(section.getByText(/AC 27-2005/).first()).toBeVisible();
  await expect(section.getByText(/A newer draft \(4\) awaits review and is not included/)).toBeVisible();
  await expect(page.getByText(DRAFT_ONLY)).toHaveCount(0);
});

test("the panel and the state reference page are axe clean", async ({ page }) => {
  await mockBff(page, { reviewer: true });
  await page.goto(PROFILE);
  await expect(page.getByRole("form", { name: /Review of draft/ })).toBeVisible();
  const profile = await new AxeBuilder({ page }).include("main").analyze();
  expect(profile.violations, JSON.stringify(profile.violations, null, 2)).toEqual([]);

  await page.goto("/dev/corrective-actions");
  const reference = await new AxeBuilder({ page }).analyze();
  expect(reference.violations, JSON.stringify(reference.violations, null, 2)).toEqual([]);
});

test("every state on the reference page, for the screenshots", async ({ page }) => {
  await page.goto("/dev/corrective-actions");
  await page.evaluate(() => document.fonts.ready);
  for (const title of ["Loading", "Approved, out of date", "Reviewer: running", "Reviewer: worker offline"]) {
    await expect(page.getByRole("heading", { name: title })).toBeVisible();
  }
  await expect(page.getByText("Generating the draft: 3 of 8 violations done.")).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("corrective-actions-states.png"), fullPage: true });
});
