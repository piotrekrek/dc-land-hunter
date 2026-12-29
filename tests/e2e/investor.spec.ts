import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

// Only the isolated, seeded Compose job may write project state.
test.skip(process.env.SEEDED_STACK !== "1", "requires tests.e2e.seed in the disposable stack");
test.use({ serviceWorkers: "block" }); // A service worker would bypass the routes below.
test("ranked site to a saved project and a matching RTB export", async ({ page, baseURL, isMobile }) => {
  expect(baseURL).toBe("http://localhost:8080");
  // The API would fetch the photo from Geoportal and Caddy the basemap from OpenFreeMap: tests stay offline.
  await page.route("**/orthophoto*", (route) => route.fulfill({ status: 503, json: { detail: "Offline test" } }));
  await page.route("**/basemap/**", (route) => route.abort());
  await page.goto("/logowanie");
  await page.getByLabel("E-mail").fill("e2e-admin@example.org");
  await page.getByLabel("Hasło").fill("e2e-password-123");
  await page.getByRole("button", { name: "Zaloguj się" }).click();
  await expect(page.getByRole("heading", { name: "Lokalizacje" })).toBeVisible();

  // Discover the actual group instead of assuming missing information means a positive verdict.
  const response = await page.request.get("/api/sites?min_ha=20");
  expect(response.ok()).toBeTruthy();
  const { items } = await response.json();
  expect(items).toHaveLength(1);
  const site = items[0];
  expect(site.area_ha).toBe(32);
  const categories = [site.profile_categories.built, site.profile_categories.container];
  const group = categories.some((v) => ["green", "yellow"].includes(v))
    ? "promising" : categories.every((v) => v === "red") ? "red" : "manual";
  await page.goto("/?minHa=20&ocena=" + group);
  const filters = page.getByRole("button", { name: /^Filtry/ });
  await filters.click();
  await page.getByLabel("Pojemność terenu od").selectOption("150");
  await expect(page).toHaveURL(/minMw=150/);
  if (isMobile) await page.getByRole("button", { name: "Zamknij filtry" }).click();
  else await filters.click();

  const row = page.getByTestId("site-row");
  await expect(row).toHaveCount(1);
  await row.getByRole("button").click();
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  const open = page.getByRole("link", { name: "Otwórz kartę" });
  await expect(open).toHaveAttribute("href", "/lokalizacje/" + site.site_id);
  await open.click();
  await expect(page.getByTestId("score").locator("dd")).toContainText(Math.round(site.score) + " / 100");
  for (const profile of ["built", "container", "pse100"]) {
    await expect(page.getByTestId("profile-" + profile)).toHaveAttribute("data-category", site.profile_categories[profile]);
  }

  const add = page.getByRole("button", { name: "Dodaj do projektu" });
  await add.click();
  const stage = page.getByRole("combobox", { name: "Etap projektu" });
  await expect(stage).toHaveValue("new");
  await stage.selectOption("negotiation");
  await expect(stage).toHaveValue("negotiation");
  const note = page.locator("#project-note");
  const message = "Test QA: sprawdzić warunki przyłączenia.";
  await note.fill(message);
  const save = page.getByRole("button", { name: "Zapisz notatkę" });
  const saved = page.waitForResponse((r) => r.url().endsWith("/project") && r.request().method() === "PUT" && r.ok());
  await save.click();
  await saved;
  await page.reload();
  await expect(stage).toHaveValue("negotiation");
  await expect(note).toHaveValue(message);
  await page.getByRole("link", { name: "Aneks RTB" }).click();
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "Pobierz JSON" }).click();
  const file = await downloaded;
  expect(file.suggestedFilename()).toBe("aneks-rtb-" + site.site_id + ".json");
  expect(JSON.parse(await readFile(await file.path(), "utf8")).site.site_id).toBe(site.site_id);

  // The next viewport uses the same admin account.
  await page.goto("/lokalizacje/" + site.site_id);
  await page.getByRole("button", { name: /Usuń z projektów/ }).click();
  await expect(add).toBeVisible();
});
