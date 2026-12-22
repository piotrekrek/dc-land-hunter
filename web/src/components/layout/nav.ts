import {
  Activity,
  Flag,
  Map,
  MapPinned,
  RadioTower,
  Search,
  Settings,
  Sparkles,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Shown to admins only. */
  adminOnly?: boolean;
  /** Desktop: an icon on the right of the bar instead of a labelled link on the left. */
  iconOnly?: boolean;
}

/** The built screens from brief 8.1 plus Claude (Karta lokalizacji opens from the list, so it has no nav entry). */
export const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "Mapa i lista", icon: Map },
  { to: "/kolejka", label: "Kolejka", icon: MapPinned },
  { to: "/stacje", label: "Stacje PSE (beta)", icon: RadioTower },
  { to: "/sprawdz-dzialke", label: "Sprawdź działkę", icon: Search },
  { to: "/claude", label: "Claude", icon: Sparkles },
  { to: "/zgloszenia", label: "Zgłoszenia", icon: Flag, iconOnly: true },
  { to: "/ustawienia", label: "Ustawienia", icon: Settings, iconOnly: true },
  { to: "/zadania", label: "Zadania", icon: Activity, adminOnly: true, iconOnly: true },
];

export const APP_NAME = "DC Land Hunter";

/** Screens that are not in the navigation: [path prefix, title]. */
const EXTRA_TITLES: [string, string][] = [
  ["/logowanie", "Logowanie"],
  ["/polacz-claude", "Połącz Claude"],
  ["/lokalizacje", "Karta lokalizacji"],
  // Placeholder screens: routed, but not in the navigation until they are built.
  ["/projekty", "Moje projekty"],
  ["/eksport", "Eksport"],
  ["/nowosci", "Nowości"],
];

/** The browser tab title for a path, for example "Kolejka · DC Land Hunter"; unknown paths read as the 404 page. */
export function pageTitle(pathname: string): string {
  const path = pathname.replace(/\/+$/, "") || "/";
  const nav = NAV_ITEMS.find((i) => (i.to === "/" ? path === "/" : path === i.to || path.startsWith(`${i.to}/`)));
  const extra = EXTRA_TITLES.find(([prefix]) => path === prefix || path.startsWith(`${prefix}/`));
  const title = nav?.label ?? extra?.[1] ?? "Nie znaleziono strony";
  return `${title} · ${APP_NAME}`;
}
