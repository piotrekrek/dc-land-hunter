import { useQuery } from "@tanstack/react-query";
import { CircleHelp, Eye, EyeOff, LoaderCircle, TriangleAlert, X } from "lucide-react";
import { Link } from "react-router";

import { api, unwrap } from "@/api/client";
import { mapsUrl } from "@/components/map/popup";
import { PageScroll } from "@/components/PageScroll";
import { Fact } from "@/components/site/Fact";
import { ProfileRows } from "@/components/site/ProfileRows";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatMW, formatNumber, plural } from "@/lib/format";
import { siteTitle, type SiteDetail } from "@/lib/sites";
import { checkGroups } from "@/lib/toCheck";
import { useWatch } from "@/lib/watch";

/** How many open questions show here; the card has them all, with whom to ask. */
const CHECKS_SHOWN = 4;

function Picked({ site }: { site: SiteDetail }) {
  const watched = site.watched ?? false;
  const watch = useWatch(site.site_id, watched);
  const line = site.features.dist_line110_km?.value;
  const pse = site.nearby_grid?.pse_km ?? site.features.dist_node_220_400_km?.value;
  const checks = checkGroups(site.items, site.profiles).flatMap((g) => g.entries.map((e) => ({ ...e, deciding: g.id === "deciding" })));
  // One hidden question would cost the same line as the sentence about it.
  const shown = checks.length <= CHECKS_SHOWN + 1 ? checks : checks.slice(0, CHECKS_SHOWN);
  const hidden = checks.length - shown.length;
  const card = `/lokalizacje/${encodeURIComponent(site.site_id)}`;
  const place = [site.powiat && `pow. ${site.powiat.replace(/^powiat\s+/i, "")}`, site.voivodeship].filter(Boolean).join(", ");
  return (
    <>
      <h2 className="pr-10 text-2xl font-semibold tracking-tight">{siteTitle(site)}</h2>
      <p className="mt-1 text-sm text-muted-foreground">{place || "poza granicami województw"}</p>
      {site.excluded && (
        <Badge variant="bad" className="mt-3">
          Wykluczona
        </Badge>
      )}
      <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3">
        <Fact value={formatNumber(site.score, 0)} unit="/ 100" label="punktów" />
        <Fact value={formatNumber(site.area_ha)} unit="ha" label={`miejsce na ok. ${formatMW(Math.round(site.estimated_mw))}`} />
        {typeof line === "number" && <Fact value={formatNumber(line)} unit="km" label="do linii 110 kV (szacunek)" />}
        {typeof pse === "number" && <Fact value={formatNumber(pse)} unit="km" label="do stacji PSE (szacunek)" />}
      </dl>
      <ProfileRows profiles={site.profiles} />
      <div className="mt-4 flex flex-wrap gap-2">
        <Button asChild>
          <Link to={card}>Otwórz kartę</Link>
        </Button>
        <Button variant="outline" className="px-3" aria-pressed={watched} disabled={watch.isPending} onClick={() => watch.mutate()}>
          {watched ? <EyeOff aria-hidden /> : <Eye aria-hidden />}
          {watched ? "Przestań obserwować" : "Obserwuj"}
        </Button>
        <Button asChild variant="outline" className="px-3">
          <a href={mapsUrl(site.lon, site.lat)} target="_blank" rel="noopener noreferrer">
            Mapy Google
          </a>
        </Button>
      </div>
      {watch.isError && (
        <p role="alert" className="mt-2 text-sm text-bad">
          Nie udało się zapisać zmiany. Spróbuj ponownie.
        </p>
      )}
      <h3 className="mt-6 font-semibold">
        Do sprawdzenia <span className="font-normal text-muted-foreground">({checks.length})</span>
      </h3>
      {checks.length === 0 && <p className="mt-1 text-sm text-muted-foreground">Mamy dane do każdego kryterium.</p>}
      <ul className="mt-1.5 text-sm">
        {shown.map((c) => (
          <li key={c.key} className="flex gap-2.5 border-t py-2">
            {c.deciding ? <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden /> : <CircleHelp className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />}
            <span>
              {c.label}
              {c.deciding && <span className="text-muted-foreground"> (od tego zależy ocena)</span>}
            </span>
          </li>
        ))}
      </ul>
      {hidden > 0 && <p className="border-t pt-2 text-sm text-muted-foreground">i {plural(hidden, "kolejna sprawa", "kolejne sprawy", "kolejnych spraw")} w karcie</p>}
    </>
  );
}

/** The picked site beside the map: enough to decide whether its card is worth opening. */
export function SitePanel({ siteId, onClose, className }: { siteId: string; onClose: () => void; className?: string }) {
  // The site card's query, so opening the card afterwards does not wait again.
  const { data, isPending, isError } = useQuery({
    queryKey: ["site", siteId],
    retry: false,
    queryFn: () => unwrap(api.GET("/api/sites/{site_id}", { params: { path: { site_id: siteId } } })),
  });
  return (
    <section aria-label="Wybrana lokalizacja" className={className}>
      <Button variant="ghost" size="icon" className="absolute right-3 top-3 z-10 bg-surface" aria-label="Zamknij opis lokalizacji" onClick={onClose}>
        <X aria-hidden />
      </Button>
      <PageScroll key={siteId} label="Opis lokalizacji" className="p-5">
        {isPending && (
          <p role="status" className="flex items-center gap-2 pr-10 text-sm text-muted-foreground">
            <LoaderCircle className="size-4 animate-spin" aria-hidden /> Wczytuję lokalizację…
          </p>
        )}
        {isError && (
          <p role="alert" className="pr-10 text-sm text-bad">
            Nie udało się wczytać tej lokalizacji.
          </p>
        )}
        {data && <Picked site={data} />}
      </PageScroll>
    </section>
  );
}
