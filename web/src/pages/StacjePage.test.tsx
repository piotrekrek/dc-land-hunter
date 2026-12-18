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
  min_lines: 2,
  line_min_voltage_kv: 220,
  line_end_within_m: 300,
  years_to_power: [3, 4],
  station_classes: ["operator_gpz"],
  best_sites: 5,
  ranking: ["qualifying_ha", "lines", "best_score"],
};

const site = (over: Partial<StationSite> & Pick<StationSite, "site_id" | "dist_km">): StationSite => ({
  score: 71,
  area_ha: 12.5,
  estimated_mw: 75,
  verdict: "green",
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
  two_lines: true,
  capacity_note: "brak danych o mocy (PSE nie publikuje dla odbiorów)",
  sites: 3,
  verdicts: { green: 1, yellow: 1, red: 1, manual: 0 },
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
    if (path === "/api/stations") return json({ rules, profile: "built", total: items.length, items });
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
    expect(text).toContain("co najmniej 2 niezależne linie");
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
    expect(within(row).getByText("2+ linie")).toBeInTheDocument();
    expect(within(row).getByText(/Brak danych o mocy/)).toBeInTheDocument();
    expect(screen.queryByTestId("station-sites")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Rozwiń działki stacji Stacja Mory" }));
    const sites = await screen.findAllByTestId("station-site");
    expect(sites.map((s) => within(s).getByRole("link", { name: /^s-/ }).textContent)).toEqual(["s-near", "s-far"]);
    expect(within(sites[0]!).getByRole("link", { name: "s-near" })).toHaveAttribute("href", "/lokalizacje/s-near");
    expect(within(sites[0]!).getByRole("link", { name: "Na mapie" })).toHaveAttribute("href", expect.stringContaining("/?lat=52.1&lon=20.9"));
    expect(within(sites[1]!).getByText("Odpada")).toBeInTheDocument();
  });

  it("marks a station with fewer lines than required as to be verified", async () => {
    mockApi([{ ...station, lines: 1, two_lines: false }]);
    renderWithProviders(<StacjePage />);
    expect(await screen.findByText("do weryfikacji")).toBeInTheDocument();
  });
});
