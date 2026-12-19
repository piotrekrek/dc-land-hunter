import { ChevronDown, ChevronRight, CircleAlert, FlaskConical, LoaderCircle, RadioTower, ServerCrash } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import type { StationRow } from "@/api/client";
import { EmptyState } from "@/components/EmptyState";
import { PageScroll } from "@/components/PageScroll";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { formatHa, formatKm, formatMW, formatNumber } from "@/lib/format";
import { noteLine, resLine, ruleLines, useStations, useStationSites } from "@/lib/stations";

const VERDICT = {
  green: { variant: "ok", word: "Warto" },
  yellow: { variant: "warn", word: "Warunkowo" },
  red: { variant: "bad", word: "Odpada" },
  manual: { variant: "neutral", word: "Do weryfikacji" },
} as const satisfies Record<string, { variant: BadgeProps["variant"]; word: string }>;

function VerdictBadge({ verdict }: { verdict: string | null }) {
  const v = VERDICT[(verdict ?? "manual") as keyof typeof VERDICT] ?? VERDICT.manual;
  return <Badge variant={v.variant}>{v.word}</Badge>;
}

/** The map opens on the point named in the link (see `focusFromParams`). */
function mapLink(lat: number, lon: number, zoom: number, site?: string): string {
  const query = new URLSearchParams({ lat: String(lat), lon: String(lon), zoom: String(zoom) });
  if (site) query.set("site", site);
  return `/?${query}`;
}

function StationSites({ station, minMw }: { station: StationRow; minMw: number }) {
  const { data, isPending, isError } = useStationSites(station.station_id, true);
  if (isPending) return <LoaderCircle className="m-3 size-4 animate-spin text-muted-foreground" aria-label="Wczytywanie" />;
  if (isError) return <p className="p-3 text-sm text-bad">Nie udało się wczytać działek tej stacji.</p>;
  return (
    <div className="border-t bg-surface-2 px-3 py-2" data-testid="station-sites">
      <p className="mb-1 text-xs text-muted-foreground">
        Działki od {formatMW(minMw)} w zasięgu stacji, od najbliższej ({formatNumber(data.total, 0)}).
      </p>
      <ul className="divide-y">
        {data.items.map((site) => (
          <li key={site.site_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-1.5 text-sm" data-testid="station-site">
            <Link to={`/lokalizacje/${site.site_id}`} className="font-mono text-xs text-accent hover:underline">
              {site.site_id}
            </Link>
            <span className="w-16 tabular-nums">{formatKm(site.dist_km)}</span>
            <span className="w-20 tabular-nums">{formatHa(site.area_ha)}</span>
            <span className="w-20 tabular-nums">{formatMW(site.estimated_mw)}</span>
            <span className="w-16 tabular-nums">{formatNumber(site.score, 0)} pkt</span>
            <VerdictBadge verdict={site.verdict} />
            <span className="text-xs text-muted-foreground" data-testid="second-station">
              {site.two_stations && site.second_station_km != null
                ? `druga stacja: ${site.second_station_name ?? `OSM ${site.second_station_id}`}, ${formatKm(site.second_station_km)}`
                : "bez drugiej stacji w zasięgu"}
            </span>
            <Link to={mapLink(site.lat, site.lon, 15, site.site_id)} className="ml-auto text-xs text-accent hover:underline">
              Na mapie
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

function StationItem({ station, minMw, maxKm }: { station: StationRow; minMw: number; maxKm: number }) {
  const [open, setOpen] = useState(false);
  const name = station.name ?? `Stacja OSM ${station.station_id}`;
  return (
    <li className="border-b last:border-0" data-testid="station-row">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2">
        <button
          type="button"
          className="flex min-w-0 flex-1 basis-60 items-center gap-2 text-left"
          aria-expanded={open}
          aria-label={`${open ? "Zwiń" : "Rozwiń"} działki stacji ${name}`}
          onClick={() => setOpen(!open)}
        >
          {open ? <ChevronDown className="size-4 shrink-0" aria-hidden /> : <ChevronRight className="size-4 shrink-0" aria-hidden />}
          <span className="min-w-0">
            <span className="block truncate font-medium">{name}</span>
            <span className="block text-xs text-muted-foreground">
              {[station.operator, station.voltages_kv.length ? `${station.voltages_kv.join("/")} kV` : null].filter(Boolean).join(" · ")}
            </span>
          </span>
        </button>
        <span className="w-24 text-sm tabular-nums" title="Odległość do najbliższej działki od progu mocy">
          {formatKm(station.nearest_km)}
        </span>
        <span className="w-28 text-sm tabular-nums" title={`Działki od ${formatMW(minMw)} w promieniu ${formatKm(maxKm)}`}>
          {formatNumber(station.qualifying_sites, 0)} dz. · {formatHa(station.qualifying_ha)}
        </span>
        <span
          className="flex w-36 items-center gap-1 text-sm tabular-nums"
          title="Działki, przy których w zasięgu jest druga niezależna stacja PSE"
          data-testid="two-stations"
        >
          {formatNumber(station.two_station_sites, 0)} dz. · {formatHa(station.two_station_ha)}
        </span>
        <span className="flex w-52 flex-wrap gap-1">
          {(["green", "yellow", "red", "manual"] as const).map((k) =>
            station.verdicts[k] ? (
              <Badge key={k} variant={VERDICT[k].variant} title={VERDICT[k].word}>
                {station.verdicts[k]}
              </Badge>
            ) : null,
          )}
        </span>
        <span className="min-w-0 basis-full text-xs text-muted-foreground lg:basis-60 lg:flex-1">
          {station.capacity_note.charAt(0).toUpperCase() + station.capacity_note.slice(1)}
          {` · linie OSM: ${formatNumber(station.lines, 0)} (szacunek)`}
          {" · "}
          <Link to={mapLink(station.lat, station.lon, 9)} className="text-accent hover:underline">
            Na mapie
          </Link>
          {station.res && (
            <span className="block" data-testid="station-res">
              {resLine(station.res)}
            </span>
          )}
          {station.notes && (
            <span className="block" data-testid="station-note">
              Notatka: {noteLine(station.notes)}
            </span>
          )}
        </span>
      </div>
      {open && <StationSites station={station} minMw={minMw} />}
    </li>
  );
}

/** "Stacje PSE (beta)": the station-first view of the PSE 100+ mode (PLAN.md E3). */
export function StacjePage() {
  const { data, isPending, isError } = useStations();
  return (
    <PageScroll label="Stacje PSE">
      <div className="mx-auto flex max-w-6xl flex-col gap-4 p-4">
        <header className="flex flex-wrap items-center gap-2">
          <RadioTower className="size-5" aria-hidden />
          <h1 className="text-xl font-semibold">Stacje PSE</h1>
          <Badge variant="warn" data-testid="beta-badge">
            <FlaskConical aria-hidden /> beta
          </Badge>
        </header>
        <p className="text-sm text-muted-foreground">
          Tryb PSE 100+ ocenia najpierw stację 220/400 kV, a dopiero potem działkę. To wersja testowa: reguły poniżej czekają na
          akceptację instrukcji i mogą się zmienić.
        </p>

        {isPending && <LoaderCircle className="size-5 animate-spin text-muted-foreground" aria-label="Wczytywanie" />}
        {isError && (
          <EmptyState icon={ServerCrash} title="Nie udało się wczytać stacji" tone="bad">
            Spróbuj odświeżyć stronę.
          </EmptyState>
        )}
        {data && (
          <>
            <Card className="p-4" aria-labelledby="zalozenia">
              <h2 id="zalozenia" className="mb-2 font-medium">
                Założenia trybu PSE 100+
              </h2>
              <ul className="list-disc space-y-1 pl-5 text-sm" data-testid="rules">
                {ruleLines(data.rules).map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
              {!data.rules.verified && (
                <p className="mt-3 flex items-start gap-2 text-xs text-muted-foreground">
                  <CircleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                  Założenia niezweryfikowane. Zmienia się je w konfiguracji (blok pse100 w scoring.yaml).
                </p>
              )}
            </Card>

            {data.items.length === 0 ? (
              <EmptyState icon={RadioTower} title="Brak stacji z działkami w zasięgu">
                Żadna stacja 220/400 kV nie ma działki od {formatMW(data.rules.min_mw)} w promieniu {formatKm(data.rules.max_km)}.
                Wyniki rosną razem z pokryciem wyszukiwania.
              </EmptyState>
            ) : (
              <Card>
                <p className="border-b px-3 py-2 text-sm" data-testid="station-count">
                  Stacje: {formatNumber(data.total, 0)}
                </p>
                <div className="hidden gap-x-4 border-b px-3 py-1.5 text-xs text-muted-foreground lg:flex">
                  <span className="flex-1 pl-6">Stacja</span>
                  <span className="w-24">Najbliższa działka</span>
                  <span className="w-28">Działki w zasięgu</span>
                  <span className="w-36">Z drugą stacją</span>
                  <span className="w-52">Oceny (Kampus PSE 100+)</span>
                  <span className="flex-1">Uwagi</span>
                </div>
                <ul>
                  {data.items.map((station) => (
                    <StationItem key={station.station_id} station={station} minMw={data.rules.min_mw} maxKm={data.rules.max_km} />
                  ))}
                </ul>
              </Card>
            )}
          </>
        )}
      </div>
    </PageScroll>
  );
}
