import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ProfileVerdict } from "@/api/client";
import { detail } from "@/test/visualSite";
import { saveHomeView } from "@/lib/homeView";
import { mockFetch, renderWithProviders } from "@/test/render";

import { SiteCardPage } from "./SiteCardPage";

const renderCard = (route: string) =>
  renderWithProviders(
    <Routes>
      <Route path="/lokalizacje/:siteId" element={<SiteCardPage />} />
    </Routes>,
    { route },
  );

const verdict = (profile: "built" | "container" | "pse100", patch: Partial<ProfileVerdict> = {}): ProfileVerdict => ({
  profile,
  category: "green",
  score: 81,
  blockers: [],
  to_check: [],
  positives: [],
  red_flags: [],
  ...patch,
});
const fact = (value: number | string) => ({ value, source_id: "osm_power", as_of: null, confidence: "estimated" as const });

beforeEach(() => sessionStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("SiteCardPage", () => {
  it("shows the project power with the estimated IT power apart from it", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    const power = await screen.findByTestId("project-mw");
    expect(power).toHaveTextContent(/^cel projektu, 48\sMW mocy IT przy PUE 1,25 \(szacunek\)60 MW$/);
  });

  it("shows the reports under the title, and offers Zgłoś błąd", async () => {
    const report = { id: 5, site_id: "site-a", reason: "built_up", comment: "hale", snapshot: {}, status: "new", created_at: "2026-12-22T08:00:00+00:00", can_delete: false };
    mockFetch({ "/api/sites/site-a": { ...detail, feedback_open: 1, feedback_top_reason: "built_up" }, "/api/sites/site-a/feedback": [report] });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByTestId("site-feedback")).toHaveTextContent("Teren zabudowany: hale");
    expect(screen.getByRole("button", { name: "Zgłoś błąd" })).toBeInTheDocument();
  });

  it("says soil and plan are not checked yet, and asks for them on demand", async () => {
    const fetchSpy = mockFetch({
      "/api/sites/site-a": { ...detail, level2: { depth: 1 } },
      "/api/sites/site-a/deepen": { depth: 1, job_id: 7, job_status: "pending" },
    });
    renderCard("/lokalizacje/site-a");
    const box = await screen.findByTestId("level2");
    expect(box).toHaveTextContent("Gleba i plan: nie sprawdzono (poziom 2)");
    await userEvent.click(within(box).getByRole("button", { name: "Sprawdź glebę i plan" }));
    await waitFor(() =>
      expect(fetchSpy.mock.calls.some(([req]) => (req as Request).method === "POST")).toBe(true),
    );
  });

  it("shows a running check and the date of a finished one", async () => {
    mockFetch({ "/api/sites/site-a": { ...detail, level2: { depth: 1, job_id: 7, job_status: "running" } } });
    const { unmount } = renderCard("/lokalizacje/site-a");
    expect(await screen.findByText("Trwa sprawdzanie…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sprawdź glebę i plan" })).toBeDisabled();
    unmount();
    mockFetch({ "/api/sites/site-a": { ...detail, level2: { depth: 2, deepened_at: "2026-12-21T09:00:00+00:00" } } });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByText(/Sprawdzono glebę \(KIUG\).*21\.12\.2026/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sprawdź glebę i plan" })).not.toBeInTheDocument();
  });

  it("shows no report box when nothing is reported", async () => {
    mockFetch({ "/api/sites/site-a": detail, "/api/sites/site-a/feedback": [] });
    renderCard("/lokalizacje/site-a");
    await screen.findByTestId("project-mw");
    expect(screen.queryByTestId("site-feedback")).not.toBeInTheDocument();
  });

  it("does not promise more points when there is nothing left to gain", async () => {
    mockFetch({ "/api/sites/site-a": { ...detail, upside_score: detail.score } });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByTestId("score")).not.toHaveTextContent("po uzupełnieniu");
  });

  it("shows the score per category, and every criterion with its source behind a tap", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByRole("heading", { level: 1, name: /^Brwinów, 32.ha$/ })).toBeInTheDocument();
    expect(screen.getByTestId("score")).toHaveTextContent("punktów, do 84 po uzupełnieniu danych81 / 100");
    expect(screen.getByText("Duży kampus: wymaga węzła 220/400 kV")).toBeInTheDocument();
    expect(screen.getByTestId("spare-ha")).toHaveTextContent(/Ponad cel 60.MW zostaje 22.ha własnego terenu/);
    expect(screen.queryByTestId("gates-group")).not.toBeInTheDocument();
    expect(screen.getByTestId("score-summary")).toHaveTextContent("Sieć energetyczna40 z 45 pkt");

    const groups = screen.getAllByTestId("breakdown-group");
    expect(within(groups[0]!).getByRole("heading", { name: "Sieć energetyczna" })).toBeInTheDocument();
    expect(within(groups[0]!).getByText("+27 / 27")).toBeInTheDocument();
    expect(within(groups[0]!).getByText(/źródło: OpenStreetMap/)).toBeInTheDocument();
    expect(within(groups[1]!).getByText("Brak danych")).toBeInTheDocument();
  });

  it("leads with what decides about the site: buildings on a plant's land and the power that fits without demolition", async () => {
    const check = { key: "built_up", text_pl: "sprawdź, czy zakład działa", blocking: true };
    const profiles = {
      built: verdict("built", { category: "manual", to_check: [check] }),
      container: verdict("container", { category: "manual", to_check: [check] }),
      pse100: verdict("pse100", { category: "red", blockers: [{ key: "area", text_pl: "za mała powierzchnia", source_id: null, as_of: null }] }),
    };
    mockFetch({ "/api/sites/site-a": { ...detail, profiles, features: { built_up_pct: fact(15.2), built_free_ha: fact(2.4) } } });
    renderCard("/lokalizacje/site-a");
    const box = await screen.findByTestId("decision");
    expect(box).toHaveTextContent("Najpierw sprawdź, czy zakład na działce działa");
    expect(box).toHaveTextContent(/Budynki zajmują 15% terenu, a największa wolna część ma 2,4.ha\. Bez rozbiórki to ok\. 14.MW zamiast 60.MW\./);
    expect(screen.getByTestId("free-ha")).toHaveTextContent("2,4 ha");
    expect(screen.getByTestId("profile-built")).toHaveTextContent("Do weryfikacji");
    expect(screen.getByTestId("profile-pse100")).toHaveTextContent("Odpada");
    expect(within(screen.getByTestId("to-check")).getByText("Zabudowa na działce")).toBeInTheDocument();
  });

  it("shows no profile cards for a site stored before profiles existed", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    await screen.findByRole("heading", { level: 1, name: /32.ha/ });
    expect(screen.queryByTestId("profiles")).not.toBeInTheDocument();
  });

  it("links to a check of the same parcels with live layers (the id goes into the address)", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    const link = await screen.findByRole("link", { name: "Sprawdź te działki z aktualnymi danymi" });
    expect(link).toHaveAttribute("href", `/sprawdz-dzialke?q=${encodeURIComponent("1\n2")}`);
  });

  it("links to the RTB annex and carries the power evidence editor", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    const link = await screen.findByRole("link", { name: "Aneks RTB" });
    expect(link).toHaveAttribute("href", "/lokalizacje/site-a/rtb");
    expect(screen.getByTestId("power-evidence")).toHaveTextContent("Plotka (nic nie wpisano)");
  });

  it("links to the satellite photo at the site, to see whether it is already built on", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    const link = await screen.findByRole("link", { name: "Zdjęcie satelitarne" });
    const href = new URL(link.getAttribute("href") ?? "");
    expect(href.searchParams.get("basemap")).toBe("satellite");
    expect(href.searchParams.get("center")).toBe(`${detail.lat.toFixed(6)},${detail.lon.toFixed(6)}`);
  });

  it("offers the check for a single parcel in the singular", async () => {
    mockFetch({ "/api/sites/site-a": { ...detail, parcel_ids: ["306201_1.0002.1573"] } });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByRole("link", { name: "Sprawdź tę działkę z aktualnymi danymi" })).toBeInTheDocument();
  });

  it("names the place in the header", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByText("pow. pruszkowski, mazowieckie, 2 działki")).toBeInTheDocument();
  });

  it("lists the plot ids with a copy button and a Geoportal link each", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mockFetch({ "/api/sites/site-a": { ...detail, parcel_ids: ["146501_8.0001.12/3", "146501_8.0001.14"] } });
    renderCard("/lokalizacje/site-a");
    const section = await screen.findByRole("region", { name: "Numery działek" });
    expect(within(section).getByRole("heading", { name: "Numery działek (2)" })).toBeInTheDocument();
    const links = within(section).getAllByRole("link", { name: /Geoportal/ });
    expect(links[0]).toHaveAttribute("href", `https://mapy.geoportal.gov.pl/imap/Imgp_2.html?identifyParcel=${encodeURIComponent("146501_8.0001.12/3")}`);
    await userEvent.click(within(section).getByRole("button", { name: "Kopiuj numer działki 146501_8.0001.14" }));
    expect(writeText).toHaveBeenCalledWith("146501_8.0001.14");
    await userEvent.click(within(section).getByRole("button", { name: "Kopiuj wszystkie numery działek" }));
    expect(writeText).toHaveBeenLastCalledWith("146501_8.0001.12/3\n146501_8.0001.14");
  });

  it("shows the aerial photo from the site's own endpoint at once, with the drawing one tap away", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    const region = await screen.findByRole("region", { name: "Zdjęcie i fakty" });
    const photo = region.querySelector("image")!;
    expect(photo.getAttribute("href")).toBe("/api/sites/site-a/orthophoto");
    fireEvent.error(photo);
    expect(within(region).getByRole("alert")).toHaveTextContent("Nie udało się pobrać zdjęcia z Geoportalu");
    expect(within(region).getByRole("img", { name: /Rysunek/ })).toBeInTheDocument();
    await userEvent.click(within(region).getByRole("button", { name: "Zdjęcie" }));
    expect(region.querySelector("image")).not.toBeNull();
    await userEvent.click(within(region).getByRole("button", { name: "Rysunek" }));
    expect(region.querySelector("image")).toBeNull();
  });

  it("lists exclusion reasons for an excluded site", async () => {
    mockFetch({
      "/api/sites/site-a": {
        ...detail,
        excluded: true,
        exclusions: [{ key: "area_below_min", reason_pl: "Powierzchnia poniżej 10 ha.", mode: "exclude", penalty_points: 30 }],
      },
    });
    renderCard("/lokalizacje/site-a");
    expect((await screen.findAllByText("Powierzchnia poniżej 10 ha."))[0]).toBeInTheDocument();
    const gates = screen.getByTestId("gates-group");
    expect(within(gates).getByRole("heading", { name: "Warunki konieczne" })).toBeInTheDocument();
    expect(within(gates).getByText("niespełnione: 1")).toBeInTheDocument();
    expect(within(gates).getByRole("img", { name: "nie spełnia warunku" })).toBeInTheDocument();
    expect(within(gates).getByText("−30 pkt")).toBeInTheDocument();
    expect(screen.getByTestId("decision")).toHaveTextContent("Lokalizacja wykluczona z listy");
  });

  it("says so when the site is not in the list any more", async () => {
    mockFetch({});
    renderCard("/lokalizacje/site-gone");
    expect(await screen.findByText("Nie ma takiej lokalizacji")).toBeInTheDocument();
  });

  it("does not retry a 401: the expired session is reported at once", async () => {
    const siteCalls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const path = new URL(url, "http://localhost").pathname;
      if (path === "/api/auth/me") {
        return new Response(JSON.stringify({ email: "ala@example.org", role: "member" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (path.startsWith("/api/sites/")) siteCalls.push(path);
      return new Response(JSON.stringify({ detail: "Wymagane logowanie" }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      });
    });
    renderCard("/lokalizacje/site-a");
    // A retry would keep the card in "Wczytuję kartę…" for a second or more before this alert appears.
    expect(await screen.findByText("Nie udało się wczytać karty lokalizacji.")).toBeInTheDocument();
    expect(screen.queryByText("Wczytuję kartę…")).not.toBeInTheDocument();
    expect(siteCalls).toEqual(["/api/sites/site-a"]);
  });

  it("lists what is left to check once, by whom to ask", async () => {
    mockFetch({ "/api/sites/site-a": detail });
    renderCard("/lokalizacje/site-a");
    const block = await screen.findByTestId("to-check");
    expect(within(block).getByRole("heading", { name: "Gmina (1)" })).toBeInTheDocument();
    expect(within(block).getByText("Plan miejscowy")).toBeInTheDocument();
    expect(within(block).getByText("do +5 pkt")).toBeInTheDocument();
    expect(within(block).getByText(/Gmina \(wydział planowania/)).toBeInTheDocument();
    expect(screen.getByText("1 sprawa")).toBeInTheDocument();
  });

  it("says there is nothing to check when every item has data", async () => {
    mockFetch({ "/api/sites/site-a": { ...detail, items: detail.items.map((i) => ({ ...i, confidence: "estimated" as const })) } });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByText("brak otwartych spraw")).toBeInTheDocument();
    expect(screen.queryByTestId("to-check")).not.toBeInTheDocument();
  });

  it("calculates the connection cost from the estimate and lets the user change the power", async () => {
    mockFetch({ "/api/sites/site-a": { ...detail, project_mw: 60 } });
    renderCard("/lokalizacje/site-a");
    const calc = await screen.findByTestId("cost-calculator");
    expect(within(calc).getByText("wymaga weryfikacji prawnej")).toBeInTheDocument();
    expect(within(calc).getByTestId("frozen-total")).toHaveTextContent(/5.400.000 zł/);
    const input = within(calc).getByRole("textbox", { name: /Moc przyłączeniowa/ });
    await userEvent.clear(input);
    await userEvent.type(input, "10");
    expect(within(calc).getByTestId("frozen-total")).toHaveTextContent(/900.000 zł/);
    expect(within(calc).getByText(/spółce celowej \(SPV\)/)).toBeInTheDocument();
    const line = within(calc).getByTestId("line-build");
    expect(within(line).getByText("orientacyjnie")).toBeInTheDocument();
    expect(within(line).getByText(/Brak danych o odległości/)).toBeInTheDocument();
    const timing = within(calc).getByTestId("timing");
    expect(within(timing).getByText("orientacyjnie, wymaga weryfikacji")).toBeInTheDocument();
    expect(within(timing).getByTestId("timing-conditions")).toHaveTextContent(/ok\. 150 dni/);
    expect(within(timing).getByTestId("timing-build")).toHaveTextContent("6–12 mies.");
    expect(within(timing).getByTestId("timing-design")).toHaveTextContent("ok. 12 mies.");
    expect(within(timing).getByTestId("timing-transformer")).toHaveTextContent("ok. 24 mies.");
    expect(within(timing).getByTestId("timing-cable")).toHaveTextContent("ok. 18 mies.");
    expect(within(timing).getByTestId("timing-switchgear")).toHaveTextContent("ok. 18 mies.");
    expect(within(timing).getByTestId("timing-mpzp")).toHaveTextContent("do 36 mies.");
    expect(timing).toHaveTextContent(/ścieżką krytyczną jest zwykle transformator/);
    expect(timing).toHaveTextContent(/110 kV \(OSD\) i 220\/400 kV \(PSE\)/);
    expect(timing).toHaveTextContent(/nie\s+jest termin/);
  });

  it("estimates the line build from the nearer of the 110 kV line and the operator GPZ", async () => {
    const fact = (value: number) => ({ value, source_id: "osm_power", as_of: null, confidence: "estimated" });
    mockFetch({
      "/api/sites/site-a": {
        ...detail,
        features: { dist_line110_km: fact(2.5), dist_gpz110_operator_km: fact(4.1) },
      },
    });
    renderCard("/lokalizacje/site-a");
    const line = await screen.findByTestId("line-build");
    expect(line).toHaveTextContent(/2,5.km do najbliższej linii 110 kV × 4.000.000 zł\/km \(linia napowietrzna\)/);
    expect(line).toHaveTextContent(/do 6.700.000 zł\/km \(kabel aluminiowy\)/);
    expect(within(line).getByTestId("line-build-pln")).toHaveTextContent(/ok\. 10.000.000–16.750.000 zł/);
    expect(within(line).getByTestId("cable-note")).toHaveTextContent(/bez decyzji\s+środowiskowej/);
    expect(line).toHaveTextContent(/linii prostej/);
    expect(line).toHaveTextContent(/1,5–2 roku/);
  });

  it("says which GPZ the published MW belongs to and that a nearer one has no data", async () => {
    const text_pl = "Dane dotyczą stacji GPZ Dolina (3,0 km od terenu). Bliżej jest GPZ Olszyna (1,2 km), ale nie mamy dla niego danych o mocy.";
    const published_gpz = { label: "GPZ Dolina", km: 3, match: "name", source_id: "energa", confidence: "estimated", nearer_label: "GPZ Olszyna", nearer_km: 1.2, text_pl };
    mockFetch({ "/api/sites/site-a": { ...detail, features: { published_gpz_headroom_mw: fact(12) }, published_gpz } });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByTestId("published-gpz")).toHaveTextContent(text_pl);
  });

  it("labels legacy Enea MW as a low or medium voltage estimate without attributing a station", async () => {
    const mw = { ...fact(12), source_id: "enea", as_of: "2026-12-29" };
    mockFetch({ "/api/sites/site-a": { ...detail, features: { published_gpz_headroom_mw: mw }, published_gpz: null } });
    renderCard("/lokalizacje/site-a");
    const note = await screen.findByTestId("grid-headroom");
    expect(note).toHaveTextContent(/Enea Operator.*29.12.2026.*12.MW.*SN.*nN/);
    expect(note).toHaveTextContent("Brak informacji o stacji");
    expect(screen.queryByTestId("published-gpz")).not.toBeInTheDocument();
  });

  it("does not describe a published zero as a reserve at one station", async () => {
    const mw = { ...fact(0), source_id: "tauron" };
    const published_gpz = { group: "A", text_pl: "GPZ Dolina, grupa A." };
    mockFetch({ "/api/sites/site-a": { ...detail, features: { published_gpz_headroom_mw: mw }, published_gpz } });
    renderCard("/lokalizacje/site-a");
    const note = await screen.findByTestId("grid-headroom");
    expect(note).toHaveTextContent(/0.MW.*grupy GPZ/);
    expect(note).not.toHaveTextContent("sygnał rezerwy");
    expect(note).toHaveTextContent("110 kV");
  });

  it("distinguishes missing headroom from a published zero", async () => {
    mockFetch({ "/api/sites/site-a": { ...detail, features: {} } });
    renderCard("/lokalizacje/site-a");
    expect(await screen.findByTestId("grid-headroom")).toHaveTextContent("Brak danych o mocy");
  });

  it("watches and unwatches, and moves the site through the stages", async () => {
    let state: { watched: boolean; stage: string | null; project_note: string | null } = {
      watched: false,
      stage: null,
      project_note: null,
    };
    const calls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = input instanceof Request ? input : new Request(input, init);
      const path = new URL(req.url, "http://localhost").pathname;
      if (!path.startsWith("/api/sites/site-a")) return new Response("not found", { status: 404 });
      calls.push(`${req.method} ${path}`);
      if (path === "/api/sites/site-a/watch") state = { ...state, watched: req.method === "PUT" };
      if (path === "/api/sites/site-a/project") {
        if (req.method === "PUT") state = { ...state, stage: ((await req.json()) as { stage: string }).stage };
        else state = { ...state, stage: null, project_note: null };
        if (req.method === "DELETE") return new Response(null, { status: 204 });
      }
      const body = path === "/api/sites/site-a" ? { ...detail, ...state } : state;
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    renderCard("/lokalizacje/site-a");
    const watch = await screen.findByRole("button", { name: "Obserwuj" });
    expect(watch).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(watch);
    expect(await screen.findByRole("button", { name: "Przestań obserwować" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Przestań obserwować" }));
    expect(await screen.findByRole("button", { name: "Obserwuj" })).toBeInTheDocument();

    expect(screen.queryByRole("combobox", { name: "Etap projektu" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dodaj do projektu" }));
    const select = await screen.findByRole("combobox", { name: "Etap projektu" });
    expect(select).toHaveValue("new");
    expect(screen.getByText(/dane osobowe \(RODO\)/)).toBeInTheDocument();
    await userEvent.selectOptions(select, "Negocjacje");
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Etap projektu" })).toHaveValue("negotiation"));
    await userEvent.click(screen.getByRole("button", { name: /Usuń z projektów/ }));
    expect(await screen.findByRole("button", { name: "Dodaj do projektu" })).toBeInTheDocument();
    expect(calls).toContain("DELETE /api/sites/site-a/project");
  });

  it("names the operator's GPZ of today, and says so when the score counted another station", async () => {
    mockFetch({
      "/api/sites/site-a": { ...detail, features: { dist_gpz110_km: fact(1.02) }, nearby_grid: { operator_gpz_km: 8.12, customer_station_km: 1.02 } },
    });
    renderCard("/lokalizacje/site-a");
    const around = await screen.findByTestId("surroundings");
    expect(within(around).getByText("GPZ operatora").closest("li")).toHaveTextContent(/8,1.km/);
    expect(within(around).getByText("Stacja zakładowa 110 kV").closest("li")).toHaveTextContent(/1.km/);
    expect(screen.getByTestId("stale-gpz")).toHaveTextContent(/najbliższy GPZ operatora jest 8,1.km stąd/);
  });
});

describe("SiteCardPage: the list beside the card", () => {
  const row = (id: string, gmina: string, category: "yellow" | "red") => ({ ...detail, site_id: id, gmina, profile_categories: { built: category, container: "red" } });
  const page = { items: [row("site-b", "Dopiewo", "yellow"), row("site-a", "Brwinów", "red")], total: 2, next_cursor: null };

  it("keeps the filters and the order the map was left with", async () => {
    saveHomeView({ search: "?sort=area&woj=30&profile=built", searchInView: true, bbox: "1,2,3,4" });
    const fetchSpy = mockFetch({ "/api/sites/site-a": detail, "/api/sites": page });
    renderCard("/lokalizacje/site-a");
    const rows = await screen.findAllByTestId("rail-site");
    expect(rows.map((r) => r.textContent)).toEqual([expect.stringMatching(/^Dopiewo, 32.ha.*rokująca$/), expect.stringMatching(/^Brwinów, 32.ha.*punktów$/)]);
    expect(rows[1]).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("2. na liście")).toBeInTheDocument();
    const listCall = fetchSpy.mock.calls.map(([req]) => new URL((req as Request).url, "http://localhost")).find((u) => u.pathname === "/api/sites")!;
    expect(Object.fromEntries(listCall.searchParams)).toMatchObject({ sort: "area", voivodeship: "30", profile: "built", bbox: "1,2,3,4" });
    expect(screen.getByTestId("rail-summary")).toHaveTextContent("2 rokujące, profil Budowane, wybrane województwo, w widoku mapy, od największej powierzchni");
    expect(screen.getByRole("link", { name: "Zmień filtry na mapie" })).toHaveAttribute("href", "/?sort=area&woj=30&profile=built");
  });

  it("opens another site from the list and keeps the list", async () => {
    mockFetch({ "/api/sites/site-a": detail, "/api/sites/site-b": { ...detail, site_id: "site-b", gmina: "Dopiewo" }, "/api/sites": page });
    renderCard("/lokalizacje/site-a");
    await screen.findByRole("heading", { level: 1, name: /Brwinów/ });
    await userEvent.click((await screen.findAllByTestId("rail-site"))[0]!);
    expect(await screen.findByRole("heading", { level: 1, name: /Dopiewo/ })).toBeInTheDocument();
    expect(screen.getAllByTestId("rail-site")).toHaveLength(2);
    expect(screen.getAllByTestId("rail-site")[0]).toHaveAttribute("aria-current", "page");
  });

  it("pins a site opened from a link that the default list does not hold", async () => {
    mockFetch({ "/api/sites/site-a": detail, "/api/sites": { ...page, items: [page.items[0]], total: 1 } });
    renderCard("/lokalizacje/site-a");
    await screen.findByRole("heading", { level: 1 });
    await waitFor(() => expect(screen.getAllByTestId("rail-site")).toHaveLength(2));
    expect(screen.getAllByTestId("rail-site")[0]).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("Spoza listy")).toBeInTheDocument();
  });
});
