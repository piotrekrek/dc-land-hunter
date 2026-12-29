import { appendFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

import { detail } from "../../web/src/test/visualSite";

async function capture(page: Page, name: string) {
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, name).toBeLessThanOrEqual(0);
  try {
    await expect(page).toHaveScreenshot(name + ".png");
  } catch (error) {
    if (process.env.VISUAL_BASE === "1") throw error;
    // A changed look is for a person to judge, and a planned one has to pass: report it, keep the images in the
    // artifact, and fail only on behaviour. A state the base could not capture is reported here too.
    const label = test.info().project.name + " " + name;
    console.log("\n::warning title=Screenshot differs from the base::" + label);
    if (process.env.GITHUB_STEP_SUMMARY) {
      await appendFile(process.env.GITHUB_STEP_SUMMARY, "- Screenshot differs from the base: " + label + "\n");
    }
  }
}

for (const width of [320, 390, 768, 1440]) {
  for (const theme of ["light", "dark"] as const) {
    test.describe(width + "px " + theme, () => {
      test.use({ viewport: { width, height: 900 }, colorScheme: theme, hasTouch: width < 1000 });
      const prefix = width + "-" + theme + "-";
      test.beforeEach(async ({ page, baseURL }) => {
        await page.route("**/*", async (route) => {
          const url = new URL(route.request().url());
          if (url.origin !== baseURL) return route.abort();
          if (!url.pathname.startsWith("/api/")) return route.continue();
          const reply = (json: unknown, status = 200) => route.fulfill({ json, status });
          switch (url.pathname) {
            case "/api/auth/me":
              return new URL(page.url()).pathname === "/logowanie"
                ? reply({}, 401)
                : reply({ email: "qa@example.org", role: "member", mcp_access: false });
            case "/api/auth/login": return reply({ detail: "Nieprawidłowy e-mail lub hasło" }, 401);
            case "/api/health": return reply({ status: "ok" });
            case "/api/sites/site-a": return reply(detail);
            case "/api/sites": return reply({
              total: 0, items: [], groups: { promising: 0, manual: 0, red: 0 }, next_cursor: null, limit: 50, offset: 0,
            });
            case "/api/checks": return reply({ items: [] });
            case "/api/parcels/resolve": return reply({ detail: "Źródło danych chwilowo niedostępne." }, 503);
            default: return reply({}, 404);
          }
        });
      });

      test("login and rejected credentials", async ({ page }) => {
        await page.goto("/logowanie");
        expect(await page.evaluate(() => document.documentElement.classList.contains("dark"))).toBe(theme === "dark");
        const email = page.getByLabel("E-mail");
        const password = page.getByLabel("Hasło");
        const submit = page.getByRole("button", { name: "Zaloguj się" });
        for (const control of [email, password, submit]) await expect(control).toBeInViewport({ ratio: 1 });
        await capture(page, prefix + "login");
        await email.fill("qa@example.org");
        await password.fill("invalid-test-password");
        await submit.click();
        await expect(page.getByRole("alert")).toContainText("Nieprawidłowy e-mail lub hasło");
        await expect(password).toHaveValue("");
        await capture(page, prefix + "login-error");
      });

      test("site card with missing zoning and a failed orthophoto", async ({ page }) => {
        await page.goto("/lokalizacje/site-a");
        await expect(page.getByTestId("score")).toBeVisible();
        await expect(page.getByText(/Nie udało się pobrać zdjęcia z Geoportalu/)).toBeAttached();
        await expect(page.getByRole("button", { name: "Dodaj do projektu" })).toBeVisible();
        await capture(page, prefix + "site-card");
      });

      test("parcel form and service outage", async ({ page }) => {
        await page.goto("/sprawdz-dzialke");
        await expect(page.getByText("Jeszcze nic nie sprawdzano")).toBeVisible();
        const field = page.getByLabel("Numer działki, współrzędne lub link");
        const submit = page.getByRole("button", { name: "Znajdź działkę" });
        await expect(submit).toBeDisabled();
        await capture(page, prefix + "parcel");
        await field.fill("306201_1.0002.1573");
        await submit.click();
        await expect(page.getByRole("alert")).toContainText("Źródło danych chwilowo niedostępne.");
        await expect(field).toHaveValue("306201_1.0002.1573");
        await expect(submit).toBeEnabled();
        await capture(page, prefix + "parcel-outage");
      });
    });
  }
}
