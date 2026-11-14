import { defineConfig, devices } from "@playwright/test";

const PORT = 6007;

/** Screenshots and axe checks of every built Storybook story. Run `build-storybook` first. */
export default defineConfig({
  testDir: "e2e",
  snapshotPathTemplate: "{testDir}/__screenshots__/{arg}-{platform}{ext}",
  fullyParallel: true,
  reporter: process.env["CI"] ? "github" : "list",
  use: { baseURL: `http://127.0.0.1:${PORT}` },
  expect: { toHaveScreenshot: { maxDiffPixelRatio: 0.01, animations: "disabled" } },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: `http-server storybook-static -p ${PORT} -a 127.0.0.1 --silent`,
    url: `http://127.0.0.1:${PORT}/index.json`,
    reuseExistingServer: !process.env["CI"],
  },
});
