/**
 * What "Mapa i lista" looked like when the user left it, so that coming back (a link on the site card or the
 * browser's back button) does not lose the filters, the picked site or the map position, and so that the list beside
 * the card shows the same sites in the same order. Kept per browser tab.
 */
import type { MapFocus } from "@/lib/sites";

export interface Camera {
  lng: number;
  lat: number;
  zoom: number;
}

export interface HomeView {
  /** The URL query, which holds the filters. */
  search: string;
  focus: MapFocus | null;
  camera: Camera | null;
  /** The map has not arrived at `focus` yet (or has never shown it): fly there on return instead of staying put. */
  focusIsNew: boolean;
  searchInView: boolean;
  /** The map's visible box when it was left: with `searchInView` it is one of the list's filters. */
  bbox: string | null;
  mobileView: "list" | "map";
}

const KEY = "dclh.homeView";
const EMPTY: HomeView = { search: "", focus: null, camera: null, focusIsNew: false, searchInView: false, bbox: null, mobileView: "list" };

export function loadHomeView(): HomeView | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? { ...EMPTY, ...(JSON.parse(raw) as Partial<HomeView>) } : null;
  } catch {
    return null; // storage blocked or unreadable: the list just opens fresh
  }
}

export function saveHomeView(patch: Partial<HomeView>): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ ...EMPTY, ...loadHomeView(), ...patch }));
  } catch {
    // storage blocked or full: nothing to remember
  }
}

/** A site opened in its card becomes the picked one, so the list shows it on return. */
export function rememberOpenedSite(site: { site_id: string; lon: number; lat: number }): void {
  if (loadHomeView()?.focus?.siteId === site.site_id) return;
  saveHomeView({ focus: { siteId: site.site_id, lon: site.lon, lat: site.lat }, focusIsNew: true });
}
