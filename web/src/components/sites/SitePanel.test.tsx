import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { mockFetch, renderWithProviders } from "@/test/render";

import { SitePanel } from "./SitePanel";

const fact = (value: number) => ({ value, source_id: "osm_power", as_of: null, confidence: "estimated" });
const check = (key: string, blocking = false) => ({ key, text_pl: key, blocking, source_id: "x", as_of: null, confidence: "missing" });
const profile = (name: string, category: string, to_check: unknown[] = []) => ({ profile: name, category, score: 60, blockers: [], red_flags: [], positives: [], to_check });

const site = {
  site_id: "site-a",
  gmina: "Dopiewo",
  powiat: "powiat poznański",
  voivodeship: "wielkopolskie",
  area_ha: 29,
  estimated_mw: 174,
  project_mw: 60,
  score: 78.3,
  excluded: false,
  watched: false,
  lon: 16.7,
  lat: 52.36,
  items: [],
  features: { dist_line110_km: fact(0.42), dist_node_220_400_km: fact(31) },
  nearby_grid: { pse_km: 7.5 },
  profiles: {
    built: profile("built", "yellow", [check("title"), check("zoning", true), check("heritage"), check("road_access"), check("ouz"), check("zone_height")]),
    container: profile("container", "red"),
  },
};

afterEach(() => vi.restoreAllMocks());

describe("SitePanel", () => {
  it("gives what decides whether to open the card: size, grid, verdicts, open questions", async () => {
    mockFetch({ "/api/sites/site-a": site });
    renderWithProviders(<SitePanel siteId="site-a" onClose={() => {}} />);
    expect(await screen.findByRole("heading", { name: /^Dopiewo, 29\sha$/ })).toBeInTheDocument();
    expect(screen.getByText("pow. poznański, wielkopolskie")).toBeInTheDocument();
    expect(screen.getByText("do linii 110 kV (szacunek)").parentElement).toHaveTextContent("0,4 km");
    // The current station table wins over the distance stored at the search.
    expect(screen.getByText("do stacji PSE (szacunek)").parentElement).toHaveTextContent("7,5 km");
    expect(screen.getByTestId("profile-built")).toHaveTextContent("Warunkowo");
    expect(screen.getByTestId("profile-container")).toHaveTextContent("Odpada");
    // Six questions, the deciding one first, four shown.
    const questions = screen.getAllByRole("listitem").filter((li) => !li.dataset.testid);
    expect(questions).toHaveLength(4);
    expect(questions[0]).toHaveTextContent("od tego zależy ocena");
    expect(screen.getByText("i 2 kolejne sprawy w karcie")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Otwórz kartę" })).toHaveAttribute("href", "/lokalizacje/site-a");
    expect(screen.getByRole("link", { name: "Mapy Google" })).toHaveAttribute("href", "https://www.google.com/maps?q=52.360000,16.700000");
  });

  it("watches the site without leaving the map", async () => {
    const spy = mockFetch({ "/api/sites/site-a": site, "/api/sites/site-a/watch": { watched: true } });
    renderWithProviders(<SitePanel siteId="site-a" onClose={() => {}} />);
    await userEvent.click(await screen.findByRole("button", { name: "Obserwuj" }));
    await waitFor(() => expect(spy.mock.calls.some(([r]) => (r as Request).method === "PUT" && (r as Request).url.endsWith("/watch"))).toBe(true));
  });

  it("says when the site cannot be loaded, and can still be closed", async () => {
    mockFetch({});
    const onClose = vi.fn();
    renderWithProviders(<SitePanel siteId="gone" onClose={onClose} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Nie udało się wczytać tej lokalizacji.");
    await userEvent.click(screen.getByRole("button", { name: "Zamknij opis lokalizacji" }));
    expect(onClose).toHaveBeenCalled();
  });
});
