import type { ProfileVerdict } from "@/api/client";
import type { SiteDetail } from "@/lib/sites";

/** Who to ask and how, per score item. Static text: the app never promises an answer (CLAUDE.md section 3). */
export const WHO_TO_ASK: Readonly<Record<string, string>> = {
  zoning:
    "Gmina (wydział planowania przestrzennego): złóż wniosek o wypis i wyrys z MPZP lub informację o planie ogólnym. Podaj numery działek.",
  grid_proximity:
    "Operator sieci (Enea, Energa, Tauron lub PGE Dystrybucja): zapytaj o linie 110 kV i GPZ przy działce, na przykład mailem do biura przyłączeń.",
  grid_n1:
    "Operator sieci: zapytaj, czy GPZ ma drugie, niezależne zasilanie 110 kV.",
  grid_node: "PSE: zapytaj o najbliższy węzeł 220/400 kV i jego plany rozbudowy (dotyczy mocy powyżej ok. 150 MW).",
  grid_planned_station: "PSE: sprawdź w planie rozwoju sieci przesyłowej, czy w okolicy jest planowana stacja.",
  grid_headroom:
    "Operator sieci: złóż zapytanie o warunki przyłączenia na żądaną moc. Opublikowane wolne moce to tylko wskazówka dla SN.",
  grid_odb: "Operator sieci: sprawdź w wykazie wydanych warunków przyłączenia (ODB), czy w pobliżu są duże przyłączenia.",
  grid_brownfield:
    "Gmina i właściciel terenu: zapytaj, czy na terenie jest własna stacja 110 kV i czy przyłącze może być użyte ponownie.",
  grid_closed: "Operator sieci (OSD): zapytaj o status stacji i pól 110 kV w pobliżu (wykaz rozdzielni zamkniętych). PSE: czy pole w stacji można współdzielić (do kilku odbiorców na jednym polu).",
  land_size: "Starostwo powiatowe (wydział geodezji): sprawdź powierzchnie działek w ewidencji gruntów.",
  land_compactness: "Starostwo powiatowe: pobierz wypis z mapy ewidencyjnej, żeby ocenić kształt terenu.",
  land_parcels: "Starostwo powiatowe: sprawdź w ewidencji gruntów, ile działek i ilu właścicieli obejmuje teren.",
  land_expansion: "Gmina: zapytaj o plan dla terenów sąsiednich (MPZP) i możliwość rozbudowy.",
  conn_telecom:
    "Operatorzy światłowodowi i UKE: odległość do węzła to szacunek z inwentaryzacji SIIS (stan na 2021 r.). Zapytaj najbliższych operatorów o trasę i wolne włókna przy działce.",
  conn_city: "Sprawdź odległość do miasta na mapie; dojazd potwierdź w zarządzie dróg.",
  bonus_heat: "Gmina i lokalny zakład ciepłowniczy: zapytaj o sieć ciepłowniczą w pobliżu (odzysk ciepła, EED art. 26).",
  bonus_psi: "Gmina (wydział rozwoju): sprawdź, czy teren leży w strefie ekonomicznej lub parku przemysłowym.",
  bonus_res: "Operator sieci i gmina: zapytaj o przyłączone OZE i stacje w pobliżu.",
  bonus_env: "Gmina: sprawdź w Bazie OOŚ decyzje środowiskowe dla działek i sąsiedztwa.",
  bonus_seller: "Właściciel lub pośrednik: ustal, czy właściciel chce sprzedać i ilu jest współwłaścicieli.",
  pen_flood_02: "RZGW (Wody Polskie): sprawdź mapy zagrożenia powodziowego dla działek.",
  pen_landscape: "Regionalna Dyrekcja Ochrony Środowiska: sprawdź park krajobrazowy i obszar chronionego krajobrazu.",
  pen_mining_terrain: "Okręgowy Urząd Górniczy: zapytaj o obszary i tereny górnicze na działkach.",
  pen_mineral_deposit:
    "Okręgowy Urząd Górniczy i geolog: uzyskaj opinię geologiczną o złożu pod działką; w gminie sprawdź, jak plan ogólny traktuje złoże. Zwolnienie CIT w PSI zweryfikuj z KSSSE.",
  pen_soil_iii: "Starostwo powiatowe: pobierz wypis z klasyfikacji gleb (klasy bonitacyjne) dla działek.",
  pen_residential: "Gmina: sprawdź zabudowę mieszkaniową w sąsiedztwie (MPZP, ewidencja budynków) i odległości.",
  pen_gas: "Operator gazociągu (Gaz-System lub OSD gazowy): zapytaj o gazociągi i strefy kontrolowane przy działce.",
  pen_airport: "Urząd Lotnictwa Cywilnego i zarządca lotniska: zapytaj o obszary ograniczeń wysokości (OLS).",
};

/** For a key the table above does not know yet, so a new score item still shows up with something to do. */
export const GENERIC_WHO_TO_ASK = "Sprawdź ręcznie w źródle tych danych albo zapytaj gminę.";

export interface ToCheckEntry {
  key: string;
  label: string;
  /** Points the site would gain if the answer is the best case; the list is sorted by it. */
  gain: number;
  who: string;
}

type Item = Pick<SiteDetail["items"][number], "key" | "label_pl" | "points" | "upside_points" | "confidence">;

/** Penalties that need a manual answer once they fire (the data is there, the consequence is not). */
const CHECK_WHEN_HIT: ReadonlySet<string> = new Set(["pen_mineral_deposit"]);

/** Every score item without data, plus the penalties above that fired, biggest possible gain first (ties keep the engine's order). */
export function toCheck(items: readonly Item[]): ToCheckEntry[] {
  return items
    .filter((i) => i.confidence === "missing" || (CHECK_WHEN_HIT.has(i.key) && i.points < 0))
    .map((i) => ({
      key: i.key,
      label: i.label_pl,
      gain: i.confidence === "missing" ? Math.max(0, i.upside_points - i.points) : -i.points,
      who: WHO_TO_ASK[i.key] ?? GENERIC_WHO_TO_ASK,
    }))
    .sort((a, b) => b.gain - a.gain);
}

/** Checks of the investor profiles: a short name and what to do. A key that is not here shows the profile's own text. */
const PROFILE_CHECK: Readonly<Record<string, { label: string; who?: string }>> = {
  built_up: { label: "Zabudowa na działce" },
  built_neighbour: { label: "Sąsiedni zakład" },
  clear_area: { label: "Spójny wolny teren" },
  closed_area: { label: "Teren zamknięty lub strefa ochronna MON", who: "Starostwo powiatowe lub urząd wojewódzki: publicznych danych brak." },
  heritage: { label: "Rejestr zabytków", who: "Wojewódzki konserwator zabytków: zapytaj o wpisy dla działek." },
  mpzp_text: { label: "Zapisy planu miejscowego" },
  ouz: { label: "Obszar uzupełnienia zabudowy (OUZ)" },
  plan_validity: { label: "Ważność planu ogólnego" },
  planning_path: { label: "Ścieżka planistyczna" },
  planning_rent: { label: "Renta planistyczna" },
  pse_capacity: { label: "Moc przyłączeniowa stacji PSE" },
  pse_second_station: { label: "Druga stacja PSE" },
  road_access: { label: "Dojazd do drogi publicznej" },
  score_range: { label: "Brakujące dane, od których zależy werdykt" },
  soil_i_ii: { label: "Gleby klas I–II" },
  title: { label: "Tytuł prawny do nieruchomości", who: "Księga wieczysta działek: właściciel, udziały, hipoteki i służebności." },
  zone_height: { label: "Limit wysokości zabudowy" },
};

/** The same gap under two names: the profile's key and the score item that already asks about it. */
const SAME_AS: Readonly<Record<string, string>> = {
  zoning: "zoning",
  zoning_frozen: "zoning",
  housing: "pen_residential",
  gpz110: "grid_proximity",
  headroom: "grid_headroom",
  pse_stations: "grid_node",
  soil: "pen_soil_iii",
};

const GROUPS = [
  { id: "deciding", title: "Od tego zależy ocena" },
  { id: "owner", title: "Właściciel i księga wieczysta" },
  { id: "gmina", title: "Gmina" },
  { id: "grid", title: "Operator sieci i PSE" },
  { id: "office", title: "Urzędy i rejestry" },
] as const;
type GroupId = (typeof GROUPS)[number]["id"];

const OWNER = new Set(["title", "road_access", "built_up", "built_neighbour", "clear_area", "bonus_seller", "grid_brownfield"]);
const GMINA = new Set([
  "zoning", "mpzp_text", "ouz", "plan_validity", "planning_path", "planning_rent", "zone_height",
  "bonus_env", "bonus_heat", "bonus_psi", "land_expansion", "pen_residential",
]);

function groupOf(key: string): GroupId {
  if (OWNER.has(key)) return "owner";
  if (GMINA.has(key)) return "gmina";
  return key.startsWith("grid_") || key.startsWith("pse_") || key === "pen_gas" ? "grid" : "office";
}

export interface CheckGroup {
  id: GroupId;
  title: string;
  entries: ToCheckEntry[];
}

/**
 * Everything the site still needs an answer to, once: the score items without data and the checks of every profile
 * that is still open, grouped by whom to ask. What a verdict waits for comes first.
 */
export function checkGroups(items: readonly Item[], profiles?: Record<string, ProfileVerdict> | null): CheckGroup[] {
  const entries = new Map(toCheck(items).map((e) => [e.key, e]));
  const deciding = new Set<string>();
  // A rejected profile has nothing left to check: its answer is known.
  for (const profile of Object.values(profiles ?? {}).filter((p) => p.category !== "red")) {
    for (const check of profile.to_check) {
      const key = SAME_AS[check.key] ?? check.key;
      if (check.blocking) deciding.add(key);
      if (entries.has(key)) continue;
      const known = PROFILE_CHECK[check.key];
      const label = known?.label ?? check.text_pl;
      const who = known ? (known.who ?? `${check.text_pl}.`.replace(/\.\.$/, ".")) : (WHO_TO_ASK[key] ?? GENERIC_WHO_TO_ASK);
      entries.set(key, { key, label, gain: 0, who });
    }
  }
  const all = [...entries.values()];
  return GROUPS.map(({ id, title }) => ({
    id,
    title,
    entries: all.filter((e) => (deciding.has(e.key) ? "deciding" : groupOf(e.key)) === id),
  })).filter((g) => g.entries.length > 0);
}
