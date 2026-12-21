import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Pse100Rules, StationRow, StationSite } from "@/api/client";
import { renderWithProviders } from "@/test/render";

import { StacjePage } from "./StacjePage";

const rules: Pse100Rules = {
  verified: false,
  max_km: 20,
  min_mw: 100,
  voltage_110_qualifies: false,
  published_capacity_required: false,
  min_stations: 2,
  min_station_separation_km: 1,
  line_min_voltage_kv: 220,
  line_end_within_m: 300,
  years_to_power: [3, 4],
  station_classes: ["operator_gpz"],
  best_sites: 5,
  ranking: ["two_station_ha", "qualifying_ha", "best_score"],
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
  qualifying: true,
  lat: 52.1,
  lon: 20.9,
  ...over,
});

const station: StationRow = {
  station_id: 101,
  name: "Stacja Mory",
  operator: "PSE",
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
  two_station_sites: 2,
  two_station_ha: 25,
  qualifying_sites: 2,
  qualifying_ha: 30.5,
  nearest_km: 2.3,
  best_score: 71,
  best_sites: [],
};

const me = { email: "ala@example.org", role: "member" };

function mockApi(items: StationRow[]) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const request = input instanceof Request ? input : new Request(String(input), init);
    const path = new URL(request.url, "http://localhost").pathname;
    const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    if (path === "/api/auth/me") return json(me);
    if (path === "/api/stations") return json({ rules, profile: "pse100", total: items.length, items });
    if (path === "/api/stations/101/sites") {
      return json({
        station_id: 101,
        total: 2,
        items: [site({ site_id: "s-near", dist_km: 2.3 }), site({ site_id: "s-far", dist_km: 14.8, verdict: "red", qualifying: false })],
      });
    }
    return new Response("not found", { status: 404 });
  });
}

afterEach(() => vi.restoreAllMocks());

describe("StacjePage", () => {
  it("shows the beta badge and every rule read from the config, even with no stations", async () => {
    mockApi([]);
    renderWithProviders(<StacjePage />);
    expect(screen.getByTestId("beta-badge")).toHaveTextContent("beta");
    expect(await screen.findByText("Brak stacji z działkami w zasięgu")).toBeInTheDocument();
    const rulesBlock = screen.getByTestId("rules");
    expect(screen.getByText("Założenia trybu PSE 100+")).toBeInTheDocument();
    const text = (rulesBlock.textContent ?? "").replaceAll("\u00a0", " ");
    expect(text).toContain("w promieniu 20 km");
    expect(text).toContain("od 100 MW");
    expect(text).toContain("Sama sieć 110 kV nie kwalifikuje");
    expect(text).toContain("Brak opublikowanej mocy nie wyklucza stacji");
    expect(text).toContain("dwie niezależne stacje PSE 220/400 kV w promieniu 20 km");
    expect(text).toContain("w linię nie można się wciąć");
    expect(text).toContain("tylko informacja");
    expect(text).toContain("co najmniej 1 km od pierwszej");
    expect(text).not.toContain("niezależne linie");
    expect(text).toContain("teren z drugą stacją w zasięgu, potem teren w zasięgu");
    expect(text).toContain("co najmniej 3–4 lata");
    expect(text).toContain("stacje operatorskie (PSE)");
    expect(screen.getByText(/Założenia niezweryfikowane/)).toBeInTheDocument();
  });

  it("lists a station and opens its sites sorted by distance, with links to the card and the map", async () => {
    mockApi([station]);
    const user = userEvent.setup();
    renderWithProviders(<StacjePage />);
    const row = await screen.findByTestId("station-row");
    expect(screen.getByTestId("station-count")).toHaveTextContent("Stacje: 1");
    expect(within(row).getByText("Stacja Mory")).toBeInTheDocument();
    expect(within(row).getByText("PSE · 400/220 kV")).toBeInTheDocument();
    expect(within(row).getByText("2,3 km")).toBeInTheDocument();
    expect(within(row).getByText("2 dz. · 30,5 ha")).toBeInTheDocument();
    expect(within(row).getByTestId("two-stations")).toHaveTextContent("2 dz. · 25 ha");
    expect(within(row).getByText(/linie OSM: 3 \(szacunek\)/)).toBeInTheDocument();
    expect(within(row).getByText(/Brak danych o mocy/)).toBeInTheDocument();
    expect(within(row).getByTestId("station-res").textContent?.replaceAll("\u00a0", " ")).toBe(
      "OZE w promieniu 30 km (OSM, szacunek): wiatr 120,4 MW, PV 45 MW",
    );
    expect(within(row).getByTestId("station-note")).toHaveTextContent(
      "Notatka: modernizacja 2019 · sekcje: 2 sekcje 400 kV · Rozbudowa w toku",
    );
    expect(screen.queryByTestId("station-sites")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Rozwiń działki stacji Stacja Mory" }));
    const sites = await screen.findAllByTestId("station-site");
    expect(sites.map((s) => within(s).getByRole("link", { name: /^s-/ }).textContent)).toEqual(["s-near", "s-far"]);
    expect(within(sites[0]!).getByRole("link", { name: "s-near" })).toHaveAttribute("href", "/lokalizacje/s-near");
    expect(within(sites[0]!).getByRole("link", { name: "Na mapie" })).toHaveAttribute("href", expect.stringContaining("/?lat=52.1&lon=20.9"));
    expect(within(sites[1]!).getByText("Odpada")).toBeInTheDocument();
    expect(within(sites[0]!).getByTestId("second-station").textContent?.replaceAll("\u00a0", " ")).toBe(
      "druga stacja: Stacja Płock, 14,2 km",
    );
  });

  it("says so on a site with no second station in range", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const request = input instanceof Request ? input : new Request(String(input), init);
      const path = new URL(request.url, "http://localhost").pathname;
      const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
      if (path === "/api/auth/me") return json(me);
      if (path === "/api/stations") return json({ rules, profile: "pse100", total: 1, items: [{ ...station, two_station_sites: 0, two_station_ha: 0 }] });
      const alone = site({ site_id: "s-alone", dist_km: 3, two_stations: false, second_station_id: null, second_station_name: null, second_station_km: null, verdict: "red", qualifying: false });
      return json({ station_id: 101, total: 1, items: [alone] });
    });
    renderWithProviders(<StacjePage />);
    expect(await screen.findByTestId("two-stations")).toHaveTextContent("0 dz.");
    await user.click(screen.getByRole("button", { name: "Rozwiń działki stacji Stacja Mory" }));
    expect(await screen.findByTestId("second-station")).toHaveTextContent("bez drugiej stacji w zasięgu");
  });
});
