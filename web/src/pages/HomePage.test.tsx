import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, Route, Routes } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { loadHomeView, rememberOpenedSite, saveHomeView } from "@/lib/homeView";
import { mockFetch, renderWithProviders } from "@/test/render";

import { HomePage } from "./HomePage";

const map = vi.hoisted(() => ({ props: {} as Record<string, unknown> }));

// MapLibre needs WebGL, which jsdom lacks: the props the page hands the map are what matters here.
vi.mock("@/components/map/MapView", () => ({
  MapView: (props: Record<string, unknown>) => {
    map.props = props;
    return <div data-testid="map" />;
  },
}));

const camera = { lng: 18.9, lat: 52.7, zoom: 14 };
const focus = { siteId: "site-a", lon: 18.95, lat: 52.71 };
const search = "?woj=04";

const site = {
  site_id: "site-a",
  lon: 18.95,
  lat: 52.71,
  area_ha: 12,
  project_mw: 60,
  score: 80,
  grid_badge: "Brak danych",
};

function renderHome(route: string) {
  mockFetch({
    "/api/sites": { total: 1, offset: 0, limit: 50, items: [site] },
    "/api/coverage": { areas: [] },
  });
  return renderWithProviders(
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route
        path="/inna"
        element={
          <Link to={`/${search}`} state={{ restore: true }}>
            wróć
          </Link>
        }
      />
    </Routes>,
    { route },
  );
}

describe("HomePage: coming back to the list", () => {
  beforeEach(() => {
    sessionStorage.clear();
    map.props = {};
  });

  it("restores the picked site and the map position, without flying or framing the area again", async () => {
    saveHomeView({ search, focus, camera, searchInView: false, mobileView: "map" });
    renderHome(`/${search}`);
    expect(await screen.findByRole("button", { pressed: true, name: /12\sha/ })).toBeInTheDocument();
    expect(map.props.initialCamera).toEqual(camera);
    expect(map.props.focus).toEqual({ ...focus, keepCamera: true });
    expect(map.props.frame).toBeNull();
  });

  it("flies to a site the map has not shown yet", async () => {
    saveHomeView({ search, focus, camera, focusIsNew: true });
    renderHome(`/${search}`);
    await screen.findByRole("button", { pressed: true, name: /12\sha/ });
    expect(map.props.focus).toEqual({ ...focus, keepCamera: false });
    expect(map.props.frame).toBeNull();
  });

  it("starts fresh and frames the area when the filters in the URL differ", async () => {
    saveHomeView({ search: "?woj=10", focus, camera });
    renderHome(`/${search}`);
    await waitFor(() => expect(map.props.frame).toEqual([{ lon: 18.95, lat: 52.71 }]));
    expect(map.props.focus).toBeNull();
    expect(map.props.initialCamera).toBeUndefined();
    expect(loadHomeView()).toMatchObject({ search, focus: null });
  });

  it("lets a newly followed map link win over the saved view, but not the way back to it", async () => {
    const link = "?lat=50&lon=19";
    saveHomeView({ search: link, focus, camera });
    renderWithProviders(
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/stacje" element={<Link to={`/${link}`}>na mapie</Link>} />
      </Routes>,
      { route: "/stacje" },
    );
    mockFetch({ "/api/sites": { total: 0, offset: 0, limit: 50, items: [] }, "/api/coverage": { areas: [] } });
    await userEvent.click(screen.getByRole("link", { name: "na mapie" }));
    expect(map.props.focus).toMatchObject({ lat: 50, lon: 19 });
    expect(map.props.initialCamera).toBeUndefined();
  });

  it("restores on the way back from another page", async () => {
    saveHomeView({ search, focus, camera });
    renderHome("/inna");
    await userEvent.click(screen.getByRole("link", { name: "wróć" }));
    expect(map.props.focus).toEqual({ ...focus, keepCamera: true });
  });

  it("remembers a site opened in its card, keeping one already picked", () => {
    saveHomeView({ search, focus, camera });
    rememberOpenedSite({ site_id: "site-a", lon: 1, lat: 2 });
    expect(loadHomeView()).toMatchObject({ focus, focusIsNew: false });
    rememberOpenedSite({ site_id: "site-b", lon: 1, lat: 2 });
    expect(loadHomeView()).toMatchObject({ search, camera, focus: { siteId: "site-b" }, focusIsNew: true });
  });

  it("lets the list follow the map from a box on the map, and remembers it", async () => {
    renderHome("/");
    const box = screen.getByLabelText("Szukaj w tym obszarze");
    expect(box).not.toBeChecked();
    expect(screen.getByRole("region", { name: "Mapa" })).toContainElement(box);
    await userEvent.click(box);
    expect(box).toBeChecked();
    expect(loadHomeView()).toMatchObject({ searchInView: true });
  });

  it("draws on the map what the list shows", async () => {
    renderHome("/?profile=pse100&woj=04");
    const query = () => Object.fromEntries(new URLSearchParams(map.props.siteQuery as string));
    expect(query()).toMatchObject({ profile: "pse100", group: "promising", voivodeship: "04", min_mw: "60" });
    await userEvent.click(within(screen.getByRole("group", { name: "Ocena" })).getByRole("button", { name: /odpada/ }));
    expect(query()).toMatchObject({ profile: "pse100", group: "red" });
  });

  it("opens the picked site beside the map, and closes it again", async () => {
    renderHome("/");
    await userEvent.click(await screen.findByRole("button", { name: /12\sha/ }));
    expect(screen.getByRole("region", { name: "Wybrana lokalizacja" })).toBeInTheDocument();
    expect(screen.getByText("1. z 1 na liście")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Zamknij opis lokalizacji" }));
    expect(screen.queryByRole("region", { name: "Wybrana lokalizacja" })).not.toBeInTheDocument();
    expect(map.props.focus).toBeNull();
  });

  it("opens fresh when the stored value is unreadable", () => {
    sessionStorage.setItem("dclh.homeView", "{");
    expect(loadHomeView()).toBeNull();
  });
});
