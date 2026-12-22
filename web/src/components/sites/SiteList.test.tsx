import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import type { components } from "@/api/schema";
import { mockFetch, renderWithProviders } from "@/test/render";

import { SiteList } from "./SiteList";

type SiteSummary = components["schemas"]["SiteSummary"];

const estimated_mw_default = 192;

const site = (over: Partial<SiteSummary>): SiteSummary => ({
  site_id: "site-a",
  zone_id: "z-a",
  area_ha: 32,
  estimated_mw: 192,
  project_mw: 60,
  spare_ha: 22,
  it_mw: 48,
  pue: 1.25,
  it_fact: { value: 48, source_id: "egib", as_of: null, confidence: "estimated" },
  score: 81.4,
  upside_score: 84,
  completeness: 0.75,
  excluded: false,
  grid_badge: "Opublikowana moc",
  large_campus: false,
  split_suggested: false,
  flags: [],
  lon: 19.9,
  lat: 52.1,
  gmina: null,
  powiat: null,
  voivodeship: null,
  weakest_label_pl: null,
  mw_fact: { value: estimated_mw_default, source_id: "egib", as_of: null, confidence: "estimated" },
  ...over,
});

afterEach(() => vi.restoreAllMocks());

/** The filters beyond the profile switch sit behind the "Filtry" button. */
const openFilters = () => userEvent.click(screen.getByRole("button", { name: /^Filtry/ }));

describe("SiteList", () => {
  it("reports the first page's points once when a voivodeship is picked, and not without one", async () => {
    mockFetch({
      "/api/sites": { total: 2, offset: 0, limit: 50, items: [site({}), site({ site_id: "site-b", lon: 16.9, lat: 51.0 })] },
      "/api/coverage": { level: "wojewodztwo", item: "all", areas: [], station_classes: [] },
    });
    const onAreaResults = vi.fn();
    renderWithProviders(<SiteList onSelect={() => {}} onAreaResults={onAreaResults} />, { route: "/?woj=02" });
    await waitFor(() => expect(onAreaResults).toHaveBeenCalledTimes(1));
    expect(onAreaResults).toHaveBeenCalledWith([
      { lon: 19.9, lat: 52.1 },
      { lon: 16.9, lat: 51.0 },
    ]);
    await screen.findAllByTestId("site-row");
    expect(onAreaResults).toHaveBeenCalledTimes(1);
  });

  it("does not frame the map when no area is picked", async () => {
    mockFetch({ "/api/sites": { total: 1, offset: 0, limit: 50, items: [site({})] } });
    const onAreaResults = vi.fn();
    renderWithProviders(<SiteList onSelect={() => {}} onAreaResults={onAreaResults} />);
    await screen.findAllByTestId("site-row");
    expect(onAreaResults).not.toHaveBeenCalled();
  });

  it("shows the ranked sites: where, how big, how many points", async () => {
    mockFetch({
      "/api/sites": {
        total: 2,
        groups: { promising: 2, manual: 0, red: 0 },
        offset: 0,
        limit: 50,
        items: [
          site({ gmina: "Brwinów", voivodeship: "mazowieckie", profile_categories: { built: "red", container: "yellow" } }),
          site({ site_id: "site-b", score: 42, area_ha: 12.5 }),
        ],
      },
    });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    const rows = await screen.findAllByTestId("site-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Brwinów, 32 hamazowieckie81 punktów, rokująca");
    expect(rows[1]).toHaveTextContent("Lokalizacja, 12,5 hapoza granicami województw42 punktów");
    expect(rows[1]).not.toHaveTextContent("rokująca");
  });

  it("selects a site on click", async () => {
    mockFetch({ "/api/sites": { total: 2, offset: 0, limit: 50, items: [site({}), site({ site_id: "site-b", lon: 20.5, lat: 51.2 })] } });
    const onSelect = vi.fn();
    renderWithProviders(<SiteList selectedId="site-b" onSelect={onSelect} />);
    const rows = await screen.findAllByTestId("site-row");

    await userEvent.click(within(rows[1]!).getByRole("button"));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect.mock.calls[0]![0]).toMatchObject({ site_id: "site-b", lon: 20.5, lat: 51.2 });

    expect(within(rows[1]!).getByRole("button")).toHaveAttribute("aria-pressed", "true");
    expect(within(rows[0]!).getByRole("button")).toHaveAttribute("aria-pressed", "false");
  });

  it("explains the empty state when the filters hide everything", async () => {
    mockFetch({ "/api/sites": { total: 0, offset: 0, limit: 50, items: [] } });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    expect(await screen.findByText("Brak lokalizacji dla tych filtrów")).toBeInTheDocument();
    expect(screen.getByText(/Poszerz filtry albo wybierz inną ocenę/)).toBeInTheDocument();
    expect(screen.queryByText(/Faza/)).not.toBeInTheDocument();
  });

  it("states once, behind the info button, that the power is an area-based estimate", async () => {
    mockFetch({ "/api/sites": { total: 2, offset: 0, limit: 50, items: [site({}), site({ site_id: "site-b" })] } });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    const rows = await screen.findAllByTestId("site-row");
    expect(screen.queryByText(/szacunek na podstawie powierzchni/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Jak czytać moc i punktację" }));
    expect(screen.getAllByText(/szacunek na podstawie powierzchni/)).toHaveLength(1);
    for (const row of rows) expect(within(row).queryByText(/szacunek/)).not.toBeInTheDocument();
  });

  it("offers more results when the page is not complete, and asks for the next page with its cursor", async () => {
    // The second page must hold a different site; the same id twice would render duplicate React keys.
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const cursor = new URL(url, "http://localhost").searchParams.get("cursor");
      const page =
        cursor === null
          ? { items: [site({ site_id: "site-a" })], next_cursor: "cursor-2" }
          : { items: [site({ site_id: "site-b" })], next_cursor: null };
      return new Response(JSON.stringify({ total: 2, offset: 0, limit: 50, ...page }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    const more = await screen.findByRole("button", { name: /Pokaż więcej \(1 z 2\)/ });
    await userEvent.click(more);
    expect(await screen.findAllByTestId("site-row")).toHaveLength(2);
    const urls = fetchSpy.mock.calls.map(([input]) => (typeof input === "string" ? input : (input as Request).url));
    expect(urls.some((u) => u.includes("cursor=cursor-2"))).toBe(true);
    expect(urls.some((u) => u.includes("offset="))).toBe(false);
  });

  it("shows a site once when two pages both list it", async () => {
    // A scoring run between the two requests can move a site across the page boundary.
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const cursor = new URL(url, "http://localhost").searchParams.get("cursor");
      const page =
        cursor === null
          ? { items: [site({ site_id: "site-a" }), site({ site_id: "site-b" })], next_cursor: "cursor-2" }
          : { items: [site({ site_id: "site-b" }), site({ site_id: "site-c" })], next_cursor: null };
      return new Response(JSON.stringify({ total: 3, offset: 0, limit: 50, ...page }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: /Pokaż więcej \(2 z 3\)/ }));
    expect(await screen.findAllByTestId("site-row")).toHaveLength(3);
  });

  it("names the active filters and clears them, keeping the profile and the sort order", async () => {
    const spy = mockFetch({ "/api/sites": { total: 1, offset: 0, limit: 50, items: [site({})] } });
    renderWithProviders(<SiteList onSelect={() => {}} />, { route: "/?minMw=100&minHa=20&profile=built&ocena=red&sort=area" });
    expect(await screen.findByText("od 100 MW, powierzchnia od 20 ha")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Filtry/ })).toHaveTextContent("2");
    await userEvent.click(screen.getByRole("button", { name: "Wyczyść filtry" }));
    expect(screen.getByTestId("filter-summary")).toBeEmptyDOMElement();
    expect(screen.queryByRole("button", { name: "Wyczyść filtry" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Budowane" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Sortuj:")).toHaveValue("area");
    await waitFor(() => {
      const last = new URL((spy.mock.calls.at(-1)![0] as Request).url, "http://localhost").searchParams;
      expect(last.get("profile")).toBe("built");
      expect(last.get("group")).toBe("red");
      expect(last.get("min_mw")).toBe("60");
    });
  });

  it("opens the filters as a modal sheet on a phone, and gives the focus back when it closes", async () => {
    mockFetch({ "/api/sites": { total: 3, groups: { promising: 3, manual: 0, red: 0 }, offset: 0, limit: 50, items: [site({})] } });
    // jsdom has neither matchMedia nor showModal.
    const showModal = vi.fn(function (this: HTMLDialogElement) {
      this.open = true;
    });
    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} }));
    const original = HTMLDialogElement.prototype.showModal;
    HTMLDialogElement.prototype.showModal = showModal;
    try {
      renderWithProviders(<SiteList onSelect={() => {}} />);
      await screen.findByTestId("site-row");
      await openFilters();
      expect(showModal).toHaveBeenCalledTimes(1);
      await userEvent.click(screen.getByRole("button", { name: "Pokaż 3 wyniki" }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(screen.getByRole("button", { name: /^Filtry/ })).toHaveFocus();
    } finally {
      HTMLDialogElement.prototype.showModal = original;
      vi.unstubAllGlobals();
    }
  });

  it("asks the API for sites near a PSE node only once a distance is typed", async () => {
    const asked: URLSearchParams[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      asked.push(new URL(url, "http://localhost").searchParams);
      return new Response(JSON.stringify({ total: 1, offset: 0, limit: 50, items: [site({})], next_cursor: null }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    await screen.findAllByTestId("site-row");
    const sitesCalls = () => asked.filter((q) => q.has("min_mw"));
    expect(sitesCalls().every((q) => !q.has("max_node_km"))).toBe(true);
    await openFilters();
    await userEvent.type(screen.getByLabelText("Węzeł 220/400 kV PSE do (km)"), "12,5");
    await waitFor(() => expect(sitesCalls().at(-1)?.get("max_node_km")).toBe("12.5"));
    expect(await screen.findByText(/węzeł 220\/400 kV PSE do 12,5 km/)).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText("Węzeł 220/400 kV PSE do (km)"));
    await waitFor(() => expect(sitesCalls().at(-1)?.has("max_node_km")).toBe(false));
  });

  it("offers one minimum-power filter and no separate area filter", async () => {
    mockFetch({ "/api/sites": { total: 1, offset: 0, limit: 50, items: [site({})] } });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    await screen.findAllByTestId("site-row");
    await openFilters();
    expect(screen.getByLabelText("Pojemność terenu od")).toHaveValue("60");
    expect(screen.queryByLabelText("Powierzchnia od")).not.toBeInTheDocument();
  });

  it("keeps the ranked list in a scrollable region", async () => {
    mockFetch({ "/api/sites": { total: 1, offset: 0, limit: 50, items: [site({})] } });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    await screen.findAllByTestId("site-row");
    expect(screen.getByRole("region", { name: "Wyniki" })).toContainElement(screen.getByRole("list", { name: "Ranking lokalizacji" }));
  });

  it("scrolls the selected row into view, so a site picked on the map shows in the list", async () => {
    // jsdom has no layout, so record which row each scroll was asked for instead of checking the position.
    const scrolled: Element[] = [];
    const original = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) {
      scrolled.push(this);
    };
    try {
      mockFetch({ "/api/sites": { total: 2, offset: 0, limit: 50, items: [site({}), site({ site_id: "site-b" })] } });
      // Stands in for the map: picking a site there changes the selected id the list receives.
      const WithMapPick = () => {
        const [selectedId, setSelectedId] = useState<string | null>(null);
        return (
          <>
            <button onClick={() => setSelectedId("site-b")}>Wybierz na mapie</button>
            <SiteList selectedId={selectedId} onSelect={() => {}} />
          </>
        );
      };
      renderWithProviders(<WithMapPick />);
      const rows = await screen.findAllByTestId("site-row");
      expect(scrolled).toHaveLength(0);

      await userEvent.click(screen.getByRole("button", { name: "Wybierz na mapie" }));
      expect(scrolled).toEqual([rows[1]]);
    } finally {
      Element.prototype.scrollIntoView = original;
    }
  });

  it("pins a site picked on the map that is not in the loaded rows, replaces it on the next pick, and never duplicates a loaded one", async () => {
    mockFetch({
      "/api/sites": { total: 2, offset: 0, limit: 50, items: [site({}), site({ site_id: "site-b" })] },
      "/api/sites/far-1": site({ site_id: "far-1", area_ha: 11.1 }),
      "/api/sites/far-2": site({ site_id: "far-2", area_ha: 22.2 }),
    });
    const WithMapPick = () => {
      const [selectedId, setSelectedId] = useState<string | null>(null);
      return (
        <>
          {["far-1", "far-2", "site-b"].map((id) => (
            <button key={id} onClick={() => setSelectedId(id)}>{`pick ${id}`}</button>
          ))}
          <SiteList selectedId={selectedId} onSelect={() => {}} />
        </>
      );
    };
    renderWithProviders(<WithMapPick />);
    expect(await screen.findAllByTestId("site-row")).toHaveLength(2);

    await userEvent.click(screen.getByRole("button", { name: "pick far-1" }));
    await waitFor(() => expect(screen.getAllByTestId("site-row")).toHaveLength(3));
    let rows = screen.getAllByTestId("site-row");
    expect(within(rows[0]!).getByText(/11,1 ha/)).toBeInTheDocument();
    expect(within(rows[0]!).getAllByRole("button")[0]).toHaveAttribute("aria-pressed", "true");

    await userEvent.click(screen.getByRole("button", { name: "pick far-2" }));
    await waitFor(() => expect(screen.getByText(/22,2 ha/)).toBeInTheDocument());
    rows = screen.getAllByTestId("site-row");
    expect(rows).toHaveLength(3);
    expect(screen.queryByText(/11,1 ha/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "pick site-b" }));
    await waitFor(() => expect(screen.getAllByTestId("site-row")).toHaveLength(2));
  });

  it("marks excluded sites and shows their upside", async () => {
    mockFetch({
      "/api/sites": {
        total: 1,
        offset: 0,
        limit: 50,
        items: [site({ excluded: true, score: 0, upside_score: 30, completeness: 0.4 })],
      },
    });
    renderWithProviders(<SiteList onSelect={() => {}} />, { route: "/?excluded=1" });
    expect(await screen.findByText(/wykluczona/)).toBeInTheDocument();
  });

  it("filters by powiat: the choice goes to the API and the address, and the list is asked again", async () => {
    const area = (teryt: string, name: string) => ({ teryt, name, sites: 3, with_data: 1, total: 4, share: 0.25, by_item: {} });
    const asked: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, "http://localhost");
      asked.push(url.pathname + url.search);
      const body =
        url.pathname === "/api/coverage"
          ? {
              level: url.searchParams.get("level"),
              item: "all",
              areas:
                url.searchParams.get("level") === "powiat"
                  ? [area("1421", "powiat pruszkowski"), area("2401", "powiat będziński")]
                  : [area("14", "mazowieckie"), area("24", "śląskie")],
            }
          : { total: 1, offset: 0, limit: 50, items: [site({})] };
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    await screen.findAllByTestId("site-row");
    await openFilters();
    await screen.findByRole("option", { name: "powiat pruszkowski" });

    await userEvent.selectOptions(screen.getByLabelText("Powiat"), "1421");
    await waitFor(() => expect(asked.some((u) => u.startsWith("/api/sites") && u.includes("powiat=1421"))).toBe(true));
    expect(screen.getByLabelText("Powiat")).toHaveValue("1421");

    // Another voivodeship leaves the powiat outside it: the powiat is cleared and its list narrowed.
    await userEvent.selectOptions(screen.getByLabelText("Województwo"), "24");
    expect(screen.getByLabelText("Powiat")).toHaveValue("");
    expect(screen.queryByRole("option", { name: "powiat pruszkowski" })).not.toBeInTheDocument();
    expect(screen.getByRole("option", { name: "powiat będziński" })).toBeInTheDocument();
  });

  it("counts every verdict group and lists the picked one, promising first", async () => {
    const spy = mockFetch({ "/api/sites": { total: 418, groups: { promising: 418, manual: 64903, red: 0 }, offset: 0, limit: 50, items: [site({})] } });
    const lastAsked = () => new URL((spy.mock.calls.at(-1)![0] as Request).url, "http://localhost").searchParams;
    renderWithProviders(<SiteList onSelect={() => {}} />, { route: "/?profile=container" });
    await screen.findByTestId("site-row");
    const first = new URL((spy.mock.calls.find(([input]) => (input as Request).url.includes("/api/sites?"))![0] as Request).url).searchParams;
    expect(first.get("group")).toBe("promising");
    expect(first.get("profile")).toBe("container");
    const tab = (name: RegExp) => within(screen.getByRole("group", { name: "Ocena" })).getByRole("button", { name });
    expect(tab(/^418\s*rokujące$/)).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(tab(/^64\s903\s*do weryfikacji$/));
    await waitFor(() => expect(lastAsked().get("group")).toBe("manual"));
    expect(tab(/do weryfikacji/)).toHaveAttribute("aria-pressed", "true");
  });

  it("points to a verdict that has sites when the picked one has none", async () => {
    const spy = mockFetch({ "/api/sites": { total: 0, groups: { promising: 0, manual: 12, red: 3 }, offset: 0, limit: 50, items: [] } });
    renderWithProviders(<SiteList onSelect={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Pokaż: do weryfikacji (12)" }));
    await waitFor(() => expect(spy.mock.calls.some(([input]) => (input as Request).url.includes("group=manual"))).toBe(true));
  });

  it("switches profiles with the tabs and keeps the verdict", async () => {
    const spy = mockFetch({ "/api/sites": { total: 1, offset: 0, limit: 50, items: [site({})] } });
    const lastAsked = () => new URL((spy.mock.calls.at(-1)![0] as Request).url, "http://localhost").searchParams;
    renderWithProviders(<SiteList onSelect={() => {}} />, { route: "/?profile=built&ocena=manual" });
    await screen.findByTestId("site-row");
    await userEvent.click(screen.getByRole("button", { name: "PSE 100+" }));
    await waitFor(() => expect(lastAsked().get("profile")).toBe("pse100"));
    expect(lastAsked().get("group")).toBe("manual");
    await userEvent.click(screen.getByRole("button", { name: "Wszystkie" }));
    await waitFor(() => expect(lastAsked().has("profile")).toBe(false));
    expect(lastAsked().get("group")).toBe("manual");
  });

  it("reports the row under the pointer and marks the row the map is hovering", async () => {
    mockFetch({ "/api/sites": { total: 2, offset: 0, limit: 50, items: [site({}), site({ site_id: "site-b", lon: 20.5, lat: 51.2 })] } });
    const onHover = vi.fn();
    renderWithProviders(<SiteList onSelect={() => {}} onHover={onHover} />);
    const rows = await screen.findAllByTestId("site-row");
    await userEvent.hover(rows[1]!);
    expect(onHover).toHaveBeenLastCalledWith(expect.objectContaining({ site_id: "site-b", lon: 20.5, lat: 51.2 }));
    await userEvent.unhover(rows[1]!);
    expect(onHover).toHaveBeenLastCalledWith(null);
    expect(rows[0]).not.toHaveAttribute("data-hovered");
  });

  it("highlights the row of the site hovered on the map", async () => {
    mockFetch({ "/api/sites": { total: 2, offset: 0, limit: 50, items: [site({}), site({ site_id: "site-b" })] } });
    renderWithProviders(<SiteList onSelect={() => {}} hoveredId="site-b" />);
    const rows = await screen.findAllByTestId("site-row");
    expect(rows[1]).toHaveAttribute("data-hovered", "true");
    expect(rows[0]).not.toHaveAttribute("data-hovered");
  });

  it("filters by grid badge, large campus and split, in the address and in the request", async () => {
    const spy = mockFetch({ "/api/sites": { total: 1, offset: 0, limit: 50, items: [site({})] } });
    renderWithProviders(<SiteList onSelect={() => {}} />, { route: "/?siec=Bliskość sieci&kampus=1&podzial=1" });
    await screen.findAllByTestId("site-row");
    await openFilters();
    expect(screen.getByLabelText("Dane o sieci")).toHaveValue("Bliskość sieci");
    expect(screen.getByLabelText("Duży kampus")).toBeChecked();
    expect(screen.getByLabelText("Do podziału")).toBeChecked();
    const urls = spy.mock.calls.map(([input]) => new URL(input instanceof Request ? input.url : String(input), "http://localhost"));
    const asked = urls.find((u) => u.pathname === "/api/sites")!.searchParams;
    expect(asked.get("grid_badge")).toBe("Bliskość sieci");
    expect(asked.get("large_campus")).toBe("true");
    expect(asked.get("split_suggested")).toBe("true");
    await userEvent.click(screen.getByLabelText("Duży kampus"));
    expect(screen.getByLabelText("Duży kampus")).not.toBeChecked();
  });

  describe("Szukaj w tym obszarze", () => {
    const BOX = "20.000,52.100,21.500,52.900";
    const asked: URLSearchParams[] = [];
    const answer = (inView: number, everywhere: number) =>
      vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
        const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, "http://localhost");
        asked.push(url.searchParams);
        const total = url.searchParams.has("bbox") ? inView : everywhere;
        const body = { total, offset: 0, limit: 50, items: total ? [site({})] : [], next_cursor: total > 50 ? "c" : null };
        return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
      });

    beforeEach(() => {
      asked.length = 0;
    });

    it("sends no box while the toggle is off", async () => {
      answer(3, 3400);
      renderWithProviders(<SiteList onSelect={() => {}} viewSearch={{ on: false, bbox: BOX, onChange: () => {} }} />);
      await screen.findAllByTestId("site-row");
      expect(asked.every((p) => !p.has("bbox"))).toBe(true);
    });

    it("switches the box off with Wyczyść, and counts all sites under the same profile", async () => {
      answer(3, 3400);
      const onChange = vi.fn();
      renderWithProviders(<SiteList onSelect={() => {}} viewSearch={{ on: true, bbox: BOX, onChange }} />, { route: "/?profile=built&ocena=manual" });
      await screen.findByText(/W widoku: 3 z 3\s?400/);
      const everywhere = asked.find((p) => p.get("limit") === "1")!;
      expect(everywhere.get("profile")).toBe("built");
      expect(everywhere.get("group")).toBe("manual");
      await userEvent.click(screen.getByRole("button", { name: "Wyczyść filtry" }));
      expect(onChange).toHaveBeenCalledWith(false);
    });

    it("asks for the box when on, and says how many of all are in view", async () => {
      answer(3, 3400);
      renderWithProviders(<SiteList onSelect={() => {}} viewSearch={{ on: true, bbox: BOX, onChange: () => {} }} />);
      expect(await screen.findByText(/W widoku: 3 z 3\s?400/)).toBeInTheDocument();
      expect(asked.some((p) => p.get("bbox") === BOX)).toBe(true);
    });

    it("starts again from the first page when the box moves", async () => {
      answer(120, 3400);
      const view = (bbox: string) => ({ on: true, bbox, onChange: () => {} });
      const ui = (bbox: string) => <SiteList onSelect={() => {}} viewSearch={view(bbox)} />;
      const { rerender } = renderWithProviders(ui(BOX));
      await screen.findAllByTestId("site-row");
      await userEvent.click(await screen.findByRole("button", { name: /Pokaż więcej/ }));
      await waitFor(() => expect(asked.some((p) => p.has("cursor"))).toBe(true));
      asked.length = 0;
      rerender(
        <QueryClientProvider client={new QueryClient()}>
          <MemoryRouter>{ui("19.000,52.000,20.000,52.500")}</MemoryRouter>
        </QueryClientProvider>,
      );
      await waitFor(() => expect(asked.some((p) => p.get("bbox") === "19.000,52.000,20.000,52.500")).toBe(true));
      expect(asked.filter((p) => p.has("bbox")).every((p) => !p.has("cursor"))).toBe(true);
    });

    it("waits for the map's box instead of listing everything as in view", async () => {
      answer(3, 3400);
      renderWithProviders(<SiteList onSelect={() => {}} viewSearch={{ on: true, bbox: null, onChange: () => {} }} />);
      expect(await screen.findByRole("status")).toBeInTheDocument();
      expect(asked.filter((p) => p.get("limit") === "50")).toHaveLength(0);
    });

    it("explains an empty view instead of blaming the filters", async () => {
      answer(0, 3400);
      renderWithProviders(<SiteList onSelect={() => {}} viewSearch={{ on: true, bbox: BOX, onChange: () => {} }} />);
      expect(await screen.findByText("Brak lokalizacji w tym obszarze")).toBeInTheDocument();
    });
  });
});

