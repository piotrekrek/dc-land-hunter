import { ChevronDown, LoaderCircle, RadioTower, ServerCrash } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import type { StationRow, StationSite } from "@/api/client";
import { EmptyState } from "@/components/EmptyState";
import { PageScroll } from "@/components/PageScroll";
import { StationDiagram } from "@/components/stations/StationDiagram";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatHa, formatKm, formatMW, formatNumber } from "@/lib/format";
import { fold } from "@/lib/powiaty";
import { SITE_GROUPS, toParams, DEFAULT_FILTERS, type SiteGroup } from "@/lib/sites";
import { noteLine, resLine, ruleLines, stationName, useStations, useStationSites } from "@/lib/stations";
import { cn } from "@/lib/utils";

const GROUP_STYLE: Record<SiteGroup, { number: string; bar: string }> = {
  promising: { number: "text-warn", bar: "bg-promising" },
  manual: { number: "text-foreground", bar: "bg-muted-foreground" },
  red: { number: "text-muted-foreground", bar: "bg-bad" },
};
const GROUPS = SITE_GROUPS.map((g) => ({ ...g, ...GROUP_STYLE[g.value] }));

const groupCount = (station: StationRow, group: SiteGroup) =>
  group === "promising" ? station.promising_sites : station.verdicts[group];

/** What a station opens on: the first group that has any site. */
const firstGroup = (station: StationRow): SiteGroup => GROUPS.find((g) => groupCount(station, g.value) > 0)?.value ?? "promising";

const voltages = (station: StationRow) => (station.voltages_kv.length ? `${station.voltages_kv.join("/")} kV` : null);
const placeLine = (station: StationRow) => [station.voivodeship, voltages(station)].filter(Boolean).join(", ");

/** The map opens on the point named in the link (see `focusFromParams`), in the PSE 100+ profile and the same verdict group. */
function mapLink(lat: number, lon: number, zoom: number, group: SiteGroup, site?: string): string {
  const query = toParams({ ...DEFAULT_FILTERS, profile: "pse100", group });
  for (const [key, value] of Object.entries({ lat, lon, zoom })) query.set(key, String(value));
  if (site) query.set("site", site);
  return `/?${query}`;
}

function StationRail({
  stations,
  selected,
  linkTo,
  onPick,
  className,
}: {
  stations: StationRow[];
  selected: StationRow;
  linkTo: (station: StationRow) => string;
  onPick: () => void;
  className?: string;
}) {
  const [query, setQuery] = useState("");
  const wanted = fold(query.trim());
  const shown = stations.filter((s) => fold(`${stationName(s.name, s.station_id)} ${s.voivodeship ?? ""}`).includes(wanted));
  return (
    <aside aria-label="Lista stacji" className={cn("min-h-0 flex-col bg-rail text-rail-foreground lg:flex lg:w-[300px] lg:shrink-0", className)}>
      <div className="px-5 pb-4 pt-5">
        <div className="flex items-center gap-2">
          <p className="text-2xl font-semibold tracking-tight">Stacje PSE</p>
          <Badge variant="warn" data-testid="beta-badge">
            beta
          </Badge>
        </div>
        <p className="mt-1 text-sm text-rail-muted" data-testid="station-count">
          {formatNumber(stations.length, 0)} stacji, od największej liczby rokujących działek
        </p>
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Nazwa lub województwo"
          aria-label="Szukaj stacji"
          className="mt-4 h-10 w-full rounded-md border border-rail-muted/40 bg-rail-2 px-3 text-sm placeholder:text-rail-muted"
        />
      </div>
      <ul className="relative min-h-0 flex-1 overflow-y-auto pb-4">
        {shown.map((s) => {
          const current = s.station_id === selected.station_id;
          return (
            <li key={s.station_id}>
              <Link
                to={linkTo(s)}
                onClick={onPick}
                aria-current={current ? "true" : undefined}
                data-testid="station-row"
                className={cn(
                  "flex items-center justify-between gap-3 px-5 py-2.5 focus-visible:outline-offset-[-2px]",
                  current ? "bg-surface text-foreground" : "hover:bg-rail-2",
                )}
              >
                <span className="min-w-0">
                  <span className="block truncate font-semibold">{stationName(s.name, s.station_id)}</span>
                  <span className={cn("block truncate text-[13px]", current ? "text-muted-foreground" : "text-rail-muted")}>{placeLine(s)}</span>
                </span>
                <span
                  className={cn(
                    "text-xl font-semibold tabular-nums",
                    s.promising_sites === 0 ? (current ? "text-muted-foreground" : "text-rail-muted") : current ? "text-warn" : "text-rail-count",
                  )}
                >
                  {formatNumber(s.promising_sites, 0)}
                  <span className="sr-only"> rokujących działek</span>
                </span>
              </Link>
            </li>
          );
        })}
        {shown.length === 0 && <li className="px-5 py-3 text-sm text-rail-muted">Żadna stacja nie pasuje. Wpisz inną nazwę lub województwo.</li>}
      </ul>
    </aside>
  );
}

function SiteRow({ site, group, active, onActive }: { site: StationSite; group: SiteGroup; active: boolean; onActive: (id: string | null) => void }) {
  const second =
    site.two_stations && site.second_station_km != null
      ? `druga stacja ${stationName(site.second_station_name, site.second_station_id)} ${formatKm(site.second_station_km)}`
      : "bez drugiej stacji w zasięgu";
  return (
    <li
      className={cn("flex items-center justify-between gap-4 border-b py-3", active && "bg-surface-2")}
      data-testid="station-site"
      onMouseEnter={() => onActive(site.site_id)}
      onMouseLeave={() => onActive(null)}
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <Link to={`/lokalizacje/${site.site_id}`} className="font-semibold text-accent underline underline-offset-2">
            {site.gmina ?? "Działka"}, {formatHa(site.area_ha)}
          </Link>
          {site.verdict === "green" && <Badge variant="ok">Warto</Badge>}
        </div>
        <p className="text-sm text-muted-foreground" data-testid="second-station">
          {formatKm(site.dist_km)} od stacji, {second}
        </p>
        <p className="text-sm text-muted-foreground">
          Teren na ok. {formatMW(Math.round(site.estimated_mw))}{" "}
          <Link to={mapLink(site.lat, site.lon, 12, group, site.site_id)} className="inline-block py-0.5 pl-2 text-accent underline underline-offset-2">
            Na mapie
          </Link>
        </p>
      </div>
      <span className="shrink-0 text-xl font-semibold tabular-nums">
        {formatNumber(site.score, 0)}
        <span className="text-sm font-normal text-muted-foreground"> pkt</span>
      </span>
    </li>
  );
}

function StationDetail({ station, group, linkTo, maxKm }: { station: StationRow; group: SiteGroup; linkTo: (group: SiteGroup) => string; maxKm: number }) {
  const { data, isPending, isError, hasNextPage, fetchNextPage, isFetchingNextPage } = useStationSites(station.station_id, group);
  const [active, setActive] = useState<string | null>(null);
  const sites = data?.pages.flatMap((page) => page.items) ?? [];
  const total = data?.pages[0]?.total ?? 0;
  return (
    <div className="grid gap-x-10 gap-y-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,320px)] xl:grid-cols-[minmax(0,1fr)_minmax(0,520px)] xl:gap-x-12">
      <div className="min-w-0">
        <h1 className="text-3xl font-semibold tracking-tight">{stationName(station.name, station.station_id)}</h1>
        <p className="mt-1 text-muted-foreground">{placeLine(station)}</p>
        <nav aria-label="Działki według oceny" className="mt-5 flex border-b">
          {GROUPS.map((g) => (
            <Link
              key={g.value}
              to={linkTo(g.value)}
              replace
              aria-current={g.value === group ? "true" : undefined}
              className="relative flex-1 py-2 pr-2 hover:bg-surface-2 sm:flex-none sm:pr-8"
            >
              <span className={cn("block text-2xl font-semibold tabular-nums", g.number)}>{formatNumber(groupCount(station, g.value), 0)}</span>
              <span className={cn("block text-sm", g.value === group ? "font-medium" : "text-muted-foreground")}>{g.label}</span>
              {g.value === group && <span className={cn("absolute inset-x-0 -bottom-px h-[3px]", g.bar)} aria-hidden />}
            </Link>
          ))}
        </nav>
      </div>
      <div className="min-w-0 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:self-start xl:sticky xl:top-0">
        <StationDiagram station={station} sites={sites} group={group} maxKm={maxKm} active={active} onActive={setActive} />
        <div className="mt-4 text-center">
          <Button asChild variant="outline">
            <Link to={mapLink(station.lat, station.lon, 10, group)}>Otwórz mapę</Link>
          </Button>
        </div>
      </div>
      <div className="min-w-0 lg:-mt-4">
        {isPending && <LoaderCircle className="mt-4 size-5 animate-spin text-muted-foreground" aria-label="Wczytywanie działek" />}
        {isError && <p className="mt-4 text-sm text-bad">Nie udało się wczytać działek tej stacji. Odśwież stronę.</p>}
        {data && total === 0 && <p className="mt-4 text-sm text-muted-foreground">Przy tej stacji nie ma takich działek.</p>}
        {sites.length > 0 && (
          <>
            <ul>
              {sites.map((s) => (
                <SiteRow key={s.site_id} site={s} group={group} active={s.site_id === active} onActive={setActive} />
              ))}
            </ul>
            <div className="mt-4 flex flex-wrap items-center gap-3">
              {hasNextPage && (
                <Button variant="outline" onClick={() => void fetchNextPage()} disabled={isFetchingNextPage}>
                  Pokaż więcej
                </Button>
              )}
              <span className="text-sm text-muted-foreground" data-testid="sites-shown">
                Pokazano {formatNumber(sites.length, 0)} z {formatNumber(total, 0)}, od najwyższej punktacji
              </span>
            </div>
          </>
        )}
      </div>
        <div className="mt-6 space-y-1 text-sm text-muted-foreground lg:col-span-2" data-testid="station-facts">
          {station.operator && <p>Operator: {station.operator}</p>}
          <p>Linie 220/400 kV: {formatNumber(station.lines, 0)} (OSM, szacunek)</p>
          {station.res && <p>{resLine(station.res)}</p>}
          <p>Wolna moc: {station.capacity_note}</p>
          {station.notes && <p>Notatka: {noteLine(station.notes)}</p>}
        </div>
    </div>
  );
}

/** "Stacje PSE (beta)": pick a station, see its best sites and where they lie (PLAN.md E3). The URL holds the choice. */
export function StacjePage() {
  const { data, isPending, isError } = useStations();
  const [params] = useSearchParams();
  const [listOpen, setListOpen] = useState(false);

  if (isPending) {
    return (
      <p className="flex items-center gap-2 p-6 text-muted-foreground" role="status">
        <LoaderCircle className="size-5 animate-spin" aria-hidden /> Wczytuję stacje, to może potrwać kilka sekund.
      </p>
    );
  }
  if (isError) {
    return (
      <EmptyState icon={ServerCrash} title="Nie udało się wczytać stacji" tone="bad">
        Spróbuj odświeżyć stronę.
      </EmptyState>
    );
  }

  const { rules, items } = data;
  const assumptions = (
    <details className="group mt-10 border-t pt-4 text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-2 font-medium [&::-webkit-details-marker]:hidden">
        <ChevronDown className="size-4 transition-transform group-open:rotate-180" aria-hidden />
        Założenia: do {formatKm(rules.max_km)}, od {formatMW(rules.min_mw)}
        {rules.min_stations > 1 && ", dwie niezależne stacje PSE"}
        {rules.min_stations > 1 && rules.single_station_max_km > 0 && ` lub jedna do ${formatKm(rules.single_station_max_km)}`}
      </summary>
      <ul className="mt-3 max-w-[80ch] list-disc space-y-1 pl-6 text-muted-foreground" data-testid="rules">
        {ruleLines(rules).map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {!rules.verified && <p className="mt-3 text-muted-foreground">To wersja testowa. Założenia nie są jeszcze zatwierdzone i mogą się zmienić.</p>}
    </details>
  );

  const selected = items.find((s) => String(s.station_id) === params.get("stacja")) ?? items[0];
  if (!selected) {
    return (
      <PageScroll label="Stacje PSE" className="p-6">
        <h1 className="mb-4 text-2xl font-semibold tracking-tight">Stacje PSE</h1>
        <EmptyState icon={RadioTower} title="Brak stacji z działkami w zasięgu">
          Żadna stacja 220/400 kV nie ma działki od {formatMW(rules.min_mw)} w promieniu {formatKm(rules.max_km)}. Wyniki rosną razem z
          pokryciem wyszukiwania.
        </EmptyState>
        {assumptions}
      </PageScroll>
    );
  }
  const group = GROUPS.find((g) => g.value === params.get("ocena"))?.value ?? firstGroup(selected);

  return (
    <div className="flex h-full flex-col lg:flex-row">
      <div className="flex items-center justify-between bg-rail px-4 py-1.5 text-rail-foreground lg:hidden">
        <span className="text-sm">
          Stacja {items.indexOf(selected) + 1} z {items.length}
        </span>
        <button type="button" className="py-2 font-semibold" aria-expanded={listOpen} onClick={() => setListOpen(!listOpen)}>
          {listOpen ? "Zamknij listę" : "Zmień stację"}
        </button>
      </div>
      <StationRail
        stations={items}
        selected={selected}
        linkTo={(s) => `/stacje?stacja=${s.station_id}`}
        onPick={() => setListOpen(false)}
        className={listOpen ? "flex flex-1 lg:flex-none" : "hidden"}
      />
      <PageScroll key={selected.station_id} label="Wybrana stacja" className={cn("min-h-0 flex-1 bg-surface", listOpen && "hidden lg:block")}>
        <div className="max-w-[1240px] p-5 lg:px-10 lg:py-8">
          <StationDetail
            key={`${selected.station_id}-${group}`}
            station={selected}
            group={group}
            linkTo={(g) => `/stacje?stacja=${selected.station_id}&ocena=${g}`}
            maxKm={rules.max_km}
          />
          {assumptions}
        </div>
      </PageScroll>
    </div>
  );
}
