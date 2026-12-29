import { defineConfig } from "@playwright/test";

const reference = process.env.VISUAL_BASE === "1";
const port = reference ? 4174 : 4173;

export default defineConfig({
  testMatch: "**/visual.pw.ts",
  timeout: 45_000,
  workers: 2,
  retries: 0,
  reporter: "line",
  outputDir: "visual-results",
  snapshotPathTemplate: "{testDir}/visual-reference/{projectName}/{arg}{ext}",
  webServer: {
    command: "pnpm exec vite preview --host 127.0.0.1 --strictPort --port " + port,
    cwd: reference ? "../../qa-base/web" : "../../web",
    url: "http://127.0.0.1:" + port,
    reuseExistingServer: false,
  },
  use: {
    baseURL: "http://127.0.0.1:" + port,
    locale: "pl-PL",
    timezoneId: "Europe/Warsaw",
    contextOptions: { reducedMotion: "reduce" },
    serviceWorkers: "block",
    trace: "retain-on-failure",
  },
  expect: {
    toHaveScreenshot: { animations: "disabled", caret: "hide", threshold: 0.15, maxDiffPixelRatio: 0.001 },
  },
  projects: [
    { name: "chromium", use: { browserName: "chromium" } },
    { name: "webkit", use: { browserName: "webkit" } },
  ],
});
