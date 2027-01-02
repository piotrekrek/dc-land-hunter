import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Pse100Rules, StationRow, StationSite } from "@/api/client";
import { stationName } from "@/lib/stations";
import { renderWithProviders } from "@/test/render";

import { StacjePage } from "./StacjePage";

const rules: Pse100Rules = {
  verified: false,
  max_km: 20,
  min_mw: 100,
  voltage_110_qualifies: false,
  published_capacity_required: false,
  min_stations: 2,
  single_station_max_km: 10,
  min_station_separation_km: 1,
  line_min_voltage_kv: 220,
  line_end_within_m: 300,
  years_to_power: [3, 4],
  station_classes: ["operator_gpz"],
  best_sites: 5,
  ranking: ["promising_sites", "to_verify_ha", "best_score"],
};

const site = (over: Partial<StationSite> & Pick<StationSite, "site_id" | "dist_km">): StationSite => ({
  score: 71,
  area_ha: 12.5,
  estimated_mw: 75,
  verdict: "green",
  two_stations: true,
  second_station_id: 202,
  second_station_name: "Stacja Płock",
  second_station_km: 14.2,
  second_station_lat: 52.3,
  second_station_lon: 20.9,
  qualifying: true,
  gmina: "Ożarów Mazowiecki",
  lat: 52.1,
  lon: 20.9,
  ...over,
});

const station: StationRow = {
  station_id: 101,
  name: 'Stacja elektroenergetyczna 220/110kV „SE Mory”',
  operator: "PSE",
  voivodeship: "mazowieckie",
  voltages_kv: [400, 220],
  lat: 52.2,
  lon: 20.8,
  lines: 3,
  circuits: 4,
  lines_confidence: "estimated",
  capacity_note: "brak danych o mocy (PSE nie publikuje dla odbiorów)",
  res: {
    wind_mw: 120.4,
    solar_mw: 45,
    wind_objects: 60,
    solar_objects: 3,
    radius_km: 30,
    source_id: "osm_power",
    as_of: "2026-12-01",
    confidence: "estimated",
    verified: false,
  },
  notes: { modernised_year: 2019, sections: "2 sekcje 400 kV", note: "Rozbudowa w toku", date: "2026-12-10", source: "PSE" },
  sites: 3,
  verdicts: { green: 1, yellow: 1, red: 1, manual: 0 },
  promising_sites: 2,
  to_verify_ha: 0,
  two_station_sites: 2,
  two_station_ha: 25,
  qualifying_sites: 2,
  qualifying_ha: 30.5,
  nearest_km: 2.3,
  best_score: 71,
  best_sites: [],
};

const janow: StationRow = {
  ...station,
  station_id: 202,
  name: "Stacja elektroenergetyczna Janów 220/110kV",
  voivodeship: "łódzkie",
  verdicts: { green: 0, yellow: 0, red: 3, manual: 4 },
  promising_sites: 0,
  notes: null,
};

const me = { email: "ala@example.org", role: "member" };

/** `sites` answers a station's site list per verdict group; the calls made are returned. */
function mockApi(items: StationRow[], sites: Partial<Record<string, StationSite[]>> = {}) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const request = input instanceof Request ? input : new Request(String(input), init);
    const url = new URL(request.url, "http://localhost");
    const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    if (url.pathname === "/api/auth/me") return json(me);
    if (url.pathname === "/api/stations") return json({ rules, profile: "pse100", total: items.length, items });
    const match = /^\/api\/stations\/(\d+)\/sites$/.exec(url.pathname);
    if (match) {
      calls.push(`${match[1]}?${url.searchParams}`);
      const all = sites[url.searchParams.get("group") ?? ""] ?? [];
      const offset = Number(url.searchParams.get("offset"));
      return json({ station_id: Number(match[1]), total: all.length, items: all.slice(offset, offset + Number(url.searchParams.get("limit"))) });
    }
    return new Response("not found", { status: 404 });
  });
  return calls;
}

const plain = (el: Element) => (el.textContent ?? "").replaceAll("\u00a0", " ");

afterEach(() => vi.restoreAllMocks());

describe("StacjePage", () => {
  it("says what to expect with no stations and still lists every rule from the config", async () => {
    mockApi([]);
    renderWithProviders(<StacjePage />);
    expect(await screen.findByText("Brak stacji z działkami w zasięgu")).toBeInTheDocument();
    const text = plain(screen.getByTestId("rules"));
    expect(text).toContain("w promieniu 20 km");
    expect(text).toContain("od 100 MW");
    expect(text).toContain("Sama sieć 110 kV nie kwalifikuje");
    expect(text).toContain("dwie niezależne stacje PSE 220/400 kV w promieniu 20 km");
    expect(text).toContain("co najmniej 1 km od pierwszej");
    expect(text).toContain("Jedna stacja do 10 km od działki daje najwyżej „Warunkowo”");
    expect(text).toContain("co najmniej 3–4 lata");
    expect(text).toContain("liczba rokujących działek („Warto” i „Warunkowo”), potem teren działek do weryfikacji");
    expect(screen.getByText(/Założenia nie są jeszcze zatwierdzone/)).toBeInTheDocument();
  });

  it("opens the first station on its promising sites, with the facts and links", async () => {
    const calls = mockApi([station, janow], { promising: [site({ site_id: "s-1", dist_km: 2.3 })] });
    renderWithProviders(<StacjePage />);
    expect(await screen.findByRole("heading", { level: 1, name: "Mory" })).toBeInTheDocument();
    expect(screen.getByTestId("beta-badge")).toBeInTheDocument();
    const row = await screen.findByTestId("station-site");
    expect(calls).toEqual(["101?group=promising&limit=20&offset=0"]);
    expect(plain(within(row).getByRole("link", { name: /Ożarów/ }))).toBe("Ożarów Mazowiecki, 12,5 ha");
    expect(within(row).getByRole("link", { name: /Ożarów/ })).toHaveAttribute("href", "/lokalizacje/s-1");
    expect(within(row).getByRole("link", { name: "Na mapie" })).toHaveAttribute("href", expect.stringMatching(/profile=pse100&lat=52\.1&lon=20\.9&zoom=12&site=s-1/));
    expect(plain(within(row).getByTestId("second-station"))).toBe("2,3 km od stacji, druga stacja Płock 14,2 km");
    const facts = plain(screen.getByTestId("station-facts"));
    expect(facts).toContain("Linie 220/400 kV: 3 (OSM, szacunek)");
    expect(facts).toContain("wiatr 120,4 MW, PV 45 MW");
    expect(facts).toContain("PSE nie publikuje");
    expect(facts).toContain("Notatka: modernizacja 2019 · sekcje: 2 sekcje 400 kV · Rozbudowa w toku");
  });

  it("opens a station without promising sites on those to verify, and shows rejected ones on request", async () => {
    const user = userEvent.setup();
    const calls = mockApi([station, janow], {
      manual: [site({ site_id: "s-m", dist_km: 1, verdict: "manual" })],
      red: [site({ site_id: "s-r", dist_km: 1, verdict: "red", two_stations: false, second_station_km: null, gmina: null })],
    });
    renderWithProviders(<StacjePage />);
    await user.click(await screen.findByRole("link", { name: /^Janów/ }));
    expect(await screen.findByRole("heading", { level: 1, name: "Janów" })).toBeInTheDocument();
    await screen.findByTestId("station-site");
    expect(calls.at(-1)).toBe("202?group=manual&limit=20&offset=0");
    await user.click(within(screen.getByRole("navigation", { name: "Działki według oceny" })).getByRole("link", { name: /odpada/ }));
    expect(await screen.findByText(/bez drugiej stacji w zasięgu/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^Działka/ })).toHaveAttribute("href", "/lokalizacje/s-r");
  });

  it("restores the station and the group from the address, and falls back when they are unknown", async () => {
    const calls = mockApi([station, janow]);
    const first = renderWithProviders(<StacjePage />, { route: "/stacje?stacja=202&ocena=red" });
    expect(await screen.findByRole("heading", { level: 1, name: "Janów" })).toBeInTheDocument();
    expect(await screen.findByText("Przy tej stacji nie ma takich działek.")).toBeInTheDocument();
    expect(calls).toEqual(["202?group=red&limit=20&offset=0"]);
    first.unmount();
    renderWithProviders(<StacjePage />, { route: "/stacje?stacja=999&ocena=x" });
    expect(await screen.findByRole("heading", { level: 1, name: "Mory" })).toBeInTheDocument();
  });

  it("pages through every site and says how many are shown", async () => {
    const user = userEvent.setup();
    mockApi([station], { promising: Array.from({ length: 25 }, (_, i) => site({ site_id: `s-${i}`, dist_km: i })) });
    renderWithProviders(<StacjePage />);
    expect(await screen.findAllByTestId("station-site")).toHaveLength(20);
    expect(screen.getByTestId("sites-shown")).toHaveTextContent("Pokazano 20 z 25");
    await user.click(screen.getByRole("button", { name: "Pokaż więcej" }));
    expect(await screen.findByText(/Pokazano 25 z 25/)).toBeInTheDocument();
    expect(screen.getAllByTestId("station-site")).toHaveLength(25);
    expect(screen.queryByRole("button", { name: "Pokaż więcej" })).not.toBeInTheDocument();
  });

  it("finds a station by name or voivodeship without Polish letters", async () => {
    const user = userEvent.setup();
    mockApi([station, janow]);
    renderWithProviders(<StacjePage />);
    const search = await screen.findByRole("searchbox", { name: "Szukaj stacji" });
    await user.type(search, "lodzkie");
    expect(screen.getAllByTestId("station-row").map((r) => r.textContent)).toEqual([expect.stringContaining("Janów")]);
    await user.clear(search);
    await user.type(search, "zzz");
    expect(screen.queryByTestId("station-row")).not.toBeInTheDocument();
    expect(screen.getByText(/Żadna stacja nie pasuje/)).toBeInTheDocument();
  });

  it("draws a second station only when it lies inside the range", async () => {
    mockApi([station], {
      promising: [
        site({ site_id: "s-1", dist_km: 2 }), // Płock, about 13 km away
        site({ site_id: "s-2", dist_km: 2, second_station_id: 303, second_station_name: "Stacja Daleka", second_station_lat: 52.5 }),
      ],
    });
    renderWithProviders(<StacjePage />);
    await screen.findAllByTestId("station-site");
    const diagram = within(screen.getByTestId("station-diagram"));
    expect(diagram.getByText("Płock")).toBeInTheDocument();
    expect(diagram.queryByText("Daleka")).not.toBeInTheDocument();
  });
});

describe("stationName", () => {
  it.each([
    ["Stacja elektroenergetyczna 220/110kV „SE Blachownia”", "Blachownia"],
    ['Stacja elektroenergetyczna "Jasiniec" 220/110 kV', "Jasiniec"],
    ["Stacja elektroenergetyczna Kromolice 400/110kV", "Kromolice"],
    ["Stacja elektroenergetyczna 220/110/15 kV Poznań Południe", "Poznań Południe"],
    ["Stacja elektroenergetyczna „Toruń - Elana” 220/110 kV", "Toruń - Elana"],
    ["Stacja Mory", "Mory"],
    [null, "Stacja OSM 7"],
  ])("%s reads %s", (name, short) => expect(stationName(name, 7)).toBe(short));
});
