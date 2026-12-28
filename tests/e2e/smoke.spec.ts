import AxeBuilder from "@axe-core/playwright";
import { expect, test as playwrightBase, type Page } from "@playwright/test";

const EMAIL = process.env.E2E_EMAIL ?? "e2e-admin@example.org";
const PASSWORD = process.env.E2E_PASSWORD ?? "e2e-password-123";

/**
 * Content-Security-Policy (report-only for now, infra/Caddyfile): every test fails if the page reports a violation.
 * The event fires for a report-only policy too, so this proves the policy fits before it is enforced.
 */
const base = playwrightBase.extend({
  page: async ({ page }, use) => {
    // Collected on the Node side, so the list survives every navigation inside the test.
    const violations: string[] = [];
    await page.exposeFunction("__reportCsp", (line: string) => violations.push(line));
    await page.addInitScript(() => {
      document.addEventListener("securitypolicyviolation", (e) =>
        (window as unknown as { __reportCsp: (line: string) => void }).__reportCsp(
          `${e.violatedDirective} ${e.blockedURI || "(inline)"} on ${location.pathname}`,
        ),
      );
    });
    await use(page);
    expect(violations, "Content-Security-Policy violations").toEqual([]);
  },
});

/** Every test except the login tests starts signed in (through the real login form). */
const test = base.extend({
  page: async ({ page }, use) => {
    await page.goto("/logowanie");
    await page.getByLabel("E-mail").fill(EMAIL);
    await page.getByLabel("Hasło").fill(PASSWORD);
    await page.getByRole("button", { name: "Zaloguj się" }).click();
    await expect(page.getByRole("heading", { name: "Lokalizacje" })).toBeVisible();
    await use(page);
  },
});

const anonymous = base;

async function expectNoSeriousA11yViolations(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .exclude(".maplibregl-canvas") // WebGL canvas: covered by the map region's label
    .analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`)).toEqual([]);
}

test("home shows the Polish shell, the map and an empty list", async ({ page, isMobile }) => {
  await page.goto("/");
  await expect(page).toHaveTitle("Mapa i lista · DC Land Hunter");
  if (isMobile) {
    await expect(page.getByText("Brak lokalizacji dla tych filtrów")).toBeVisible();
    await page.getByRole("button", { name: "Pokaż mapę" }).click();
  } else {
    await expect(page.getByRole("navigation", { name: "Główna nawigacja" })).toContainText("Kolejka");
    await expect(page.getByText("Brak lokalizacji dla tych filtrów")).toBeVisible();
    await expect(page.getByTestId("api-status")).toContainText("Połączono z API");
  }
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await expect(page).toHaveURL(/#mapa=/); // map position is kept in the URL
  await expectNoSeriousA11yViolations(page);
});

test("the list can follow the map, and the layers panel remembers how it was left", async ({ page, isMobile }) => {
  await page.goto("/");
  await expect(page.getByLabel("Szukaj w tym obszarze")).not.toBeChecked();
  await expect(page.getByLabel("Dane o sieci")).toHaveCount(0); // the filters are collapsed
  await page.getByRole("button", { name: /^Filtry/ }).click();
  await expect(page.getByLabel("Dane o sieci")).toBeVisible();
  await expect(page.getByLabel("Duży kampus")).not.toBeChecked();
  if (isMobile) {
    await page.getByRole("button", { name: "Zamknij filtry" }).click(); // on a phone the filters cover the screen
    await page.getByRole("button", { name: "Pokaż mapę" }).click();
  }
  const panel = page.getByRole("button", { name: "Warstwy mapy" });
  const wasOpen = (await panel.getAttribute("aria-expanded")) === "true";
  await panel.click();
  await page.reload();
  if (isMobile) await expect(page.getByRole("button", { name: "Pokaż listę" })).toBeVisible(); // still on the map
  await expect(page.getByRole("button", { name: "Warstwy mapy" })).toHaveAttribute("aria-expanded", String(!wasOpen));
  if (!wasOpen) await expect(page.getByLabel("Sieć energetyczna")).toBeVisible();
});

test("a long list scrolls in its own column, never the page", async ({ page, isMobile }) => {
  // The test database is empty, so the list's answer is made up. Its rows hold `sr-only` labels, which are placed
  // absolutely: once they stretched the document, and the wheel over the picked site scrolled into empty space.
  const items = Array.from({ length: 50 }, (_, i) => ({
    site_id: `site-e2e-${i}`,
    area_ha: 12,
    estimated_mw: 72,
    project_mw: 60,
    score: 70,
    lon: 17,
    lat: 52,
    flags: [],
    profile_categories: { built: "yellow", container: "yellow", pse100: "red" },
  }));
  const groups = { promising: 50, manual: 0, red: 0 };
  await page.route(/\/api\/sites(\?|$)/, (route) => route.fulfill({ json: { total: 50, groups, offset: 0, limit: 50, items, next_cursor: null } }));
  for (const path of ["/", "/lokalizacje/site-e2e-0"]) {
    await page.goto(path);
    if (isMobile && path !== "/") await page.getByRole("button", { name: "Zmień lokalizację" }).click();
    await expect(page.getByText("punktów, rokująca").nth(40)).toBeAttached();
    const [height, view] = await page.evaluate(() => [document.documentElement.scrollHeight, window.innerHeight]);
    expect(height, path).toBeLessThanOrEqual(view);
  }
});

test("settings page lists every configured source", async ({ page, isMobile }) => {
  await page.goto("/ustawienia");
  await expect(page.getByRole("heading", { name: "Źródła danych" })).toBeVisible();
  if (!isMobile) {
    await expect(page.getByTestId("source-row")).toHaveCount(31);
    await expect(page.getByTestId("source-row").filter({ hasText: "egib" })).toContainText("kluczowe");
  }
  await expectNoSeriousA11yViolations(page);
});

test("Sprawdź działkę shows the form and the recent list, and explains a check that does not exist", async ({ page }) => {
  await page.goto("/sprawdz-dzialke");
  await expect(page.getByRole("heading", { name: "Sprawdź działkę", level: 1 })).toBeVisible();
  await expect(page.getByLabel("Numer działki, współrzędne lub link")).toBeVisible();
  await expect(page.getByRole("button", { name: "Znajdź działkę" })).toBeDisabled();
  await expect(page.getByText("Jeszcze nic nie sprawdzano")).toBeVisible();
  await expectNoSeriousA11yViolations(page);
  await page.goto("/sprawdz-dzialke/00000000-0000-4000-8000-000000000000");
  await expect(page.getByText("Nie ma takiego sprawdzenia")).toBeVisible();
});

test("settings page shows the scoring weights", async ({ page }) => {
  await page.goto("/ustawienia");
  await expect(page.getByText("Sieć elektroenergetyczna").first()).toBeVisible();
  await expect(page.getByText("60 MW").first()).toBeVisible();
});

test("theme toggle switches to dark mode", async ({ page }) => {
  await page.goto("/ustawienia");
  const html = page.locator("html");
  const wasDark = (await html.getAttribute("class"))?.includes("dark") ?? false;
  await page.getByRole("button", { name: wasDark ? "Włącz jasny motyw" : "Włącz ciemny motyw" }).click();
  await expect(html).toHaveClass(wasDark ? /^(?!.*dark)/ : /dark/);
  await expectNoSeriousA11yViolations(page);
});


test("admin sees 'Uruchom teraz' and can queue a check", async ({ page }, testInfo) => {
  // Discovery is one shared job: while the desktop run's job is pending, a second queue is refused (409).
  test.skip(testInfo.project.name !== "desktop", "queues the shared discovery job once; desktop covers it");
  await page.goto("/ustawienia");
  await page.getByRole("button", { name: "Uruchom teraz" }).click();
  // Other loading indicators on the page are also role="status": pick the message by its text.
  await expect(page.getByRole("status").filter({ hasText: "dodane do kolejki" })).toBeVisible();
});

test("logging out returns to the login page and protects the app", async ({ page }) => {
  await page.getByRole("button", { name: "Wyloguj się" }).click();
  await expect(page.getByRole("heading", { name: "Logowanie" })).toBeVisible();
  await page.goto("/zrodla");
  await expect(page).toHaveURL(/\/logowanie$/);
  const api = await page.request.get("/api/sources");
  expect(api.status()).toBe(401);
});

anonymous("anonymous visitors are redirected to the login page, which has no a11y violations", async ({ page }) => {
  await page.goto("/ustawienia");
  await expect(page).toHaveURL(/\/logowanie$/);
  await expect(page.getByRole("heading", { name: "Logowanie" })).toBeVisible();
  await expectNoSeriousA11yViolations(page);
});

anonymous("fields on a phone do not make iOS zoom and are easy to tap", async ({ page, isMobile }) => {
  test.skip(!isMobile, "touch screens only");
  await page.goto("/logowanie");
  const email = page.getByLabel("E-mail");
  await expect(email).toHaveCSS("font-size", "16px");
  await expect(email).toHaveCSS("height", "44px");
  await expect(page.getByRole("button", { name: "Zaloguj się" })).toHaveCSS("height", "44px");
});

anonymous("a wrong password shows an error and does not log in", async ({ page }) => {
  await page.goto("/logowanie");
  await page.getByLabel("E-mail").fill(EMAIL);
  await page.getByLabel("Hasło").fill("definitely-wrong-password");
  await page.getByRole("button", { name: "Zaloguj się" }).click();
  await expect(page.getByRole("alert")).toContainText("Nieprawidłowy e-mail lub hasło");
  await expect(page).toHaveURL(/\/logowanie$/);
});

test("a failed site search is distinct from an empty result and recovers on reload", async ({ page }) => {
  const sites = /\/api\/sites(\?|$)/;
  const empty = page.getByText("Brak lokalizacji dla tych filtrów");
  const error = page.getByRole("alert").filter({ hasText: "Nie udało się wczytać lokalizacji." });

  // Keep failing through automatic retries. A full navigation starts with a fresh query cache.
  await page.route(sites, (route) => route.fulfill({ status: 503, json: { detail: "Service unavailable" } }));
  await page.goto("/");
  await expect(error).toBeVisible({ timeout: 15_000 });
  await expect(empty).not.toBeVisible();

  await page.unroute(sites);
  await page.reload();
  await expect(empty).toBeVisible();
  await expect(error).not.toBeVisible();
});

anonymous("login controls fit the viewport at each supported width", async ({ page }) => {
  await page.goto("/logowanie");
  const controls = [page.getByLabel("E-mail"), page.getByLabel("Hasło"), page.getByRole("button", { name: "Zaloguj się" })];
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    for (const control of controls) {
      await expect(control).toBeVisible();
      await expect(control).toBeInViewport({ ratio: 1 });
    }
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, `login page at ${width}px`).toBeLessThanOrEqual(0);
  }
});
