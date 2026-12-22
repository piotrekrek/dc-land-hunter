import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, MapPinned } from "lucide-react";
import { useEffect } from "react";
import { Link, useParams } from "react-router";

import { api, shouldRetry, unwrap } from "@/api/client";
import { EmptyState } from "@/components/EmptyState";
import { mapsUrl, satelliteUrl } from "@/components/map/popup";
import { PageScroll } from "@/components/PageScroll";
import { Sheet } from "@/components/check/Sheet";
import { BackupGpz } from "@/components/site/BackupGpz";
import { NatureDistances } from "@/components/site/NatureDistances";
import { PlanningPath } from "@/components/site/PlanningPath";
import { RailDistance } from "@/components/site/RailDistance";
import { ConnectionCostCalculator } from "@/components/site/ConnectionCostCalculator";
import { Level2 } from "@/components/site/Level2";
import { NearestAirport } from "@/components/site/NearestAirport";
import { ParcelIds } from "@/components/site/ParcelIds";
import { PriceComparables } from "@/components/site/PriceComparables";
import { PowerEvidenceEditor } from "@/components/site/PowerEvidenceEditor";
import { ProfileCards } from "@/components/site/ProfileCards";
import { ProjectActions } from "@/components/site/ProjectActions";
import { ReportProblem } from "@/components/site/ReportProblem";
import { SiteFeedback } from "@/components/site/SiteFeedback";
import { Protokol } from "@/components/site/Protokol";
import { Ruler } from "@/components/site/Ruler";
import { ToCheck } from "@/components/site/ToCheck";
import { Badge } from "@/components/ui/badge";
import { loadHomeView, rememberOpenedSite } from "@/lib/homeView";
import { formatDate, formatHa, formatMW, formatNumber, formatPercent } from "@/lib/format";
import { reasonLabel } from "@/lib/feedback";
import { level2Active } from "@/lib/level2";
import { CONFIDENCE_LABEL, placeLine, type SiteDetail } from "@/lib/sites";

function SiteCard({ site }: { site: SiteDetail }) {
  const parcels = site.parcel_ids.length;
  return (
    <>
      <div className="flex flex-wrap items-start gap-4">
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold">Lokalizacja: {formatHa(site.area_ha)}</h1>
          {placeLine(site, true) && <p className="mt-1 text-sm text-muted-foreground">{placeLine(site, true)}</p>}
          <p className="mt-1 text-lg font-medium" data-testid="project-mw">
            {formatMW(site.project_mw)}
          </p>
          <p className="mt-1 flex flex-wrap items-center gap-2 text-sm" data-testid="it-mw">
            Szacowana moc IT: {formatMW(site.it_mw)} (PUE {formatNumber(site.pue, 2)})
            <Badge variant="accent">{CONFIDENCE_LABEL[site.it_fact.confidence]}</Badge>
            <span className="text-xs text-muted-foreground">moc projektu ÷ PUE, nie moc przyłączeniowa</span>
          </p>
          {site.spare_ha > 0 && (
            <p className="text-sm text-muted-foreground" data-testid="spare-ha">
              rezerwa na drugą fazę: {formatHa(site.spare_ha)}
            </p>
          )}
          <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            Pojemność terenu {formatMW(site.estimated_mw)}
            <Badge variant="accent">{CONFIDENCE_LABEL[site.mw_fact.confidence]}</Badge>
            <span className="text-xs">
              powierzchnia × gęstość z ustawień ({formatDate(site.mw_fact.as_of)})
            </span>
          </p>
          {site.weakest_label_pl && (
            <p className="mt-1 text-sm text-muted-foreground" data-testid="weakest">
              najsłabsze: {site.weakest_label_pl}
            </p>
          )}
          <p className="mt-1 text-sm">
            <a
              href={mapsUrl(site.lon, site.lat)}
              target="_blank"
              rel="noopener noreferrer"
              className="text-accent underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
            >
              Pokaż w Mapach Google
            </a>
            {" · "}
            <a
              href={satelliteUrl(site.lon, site.lat)}
              target="_blank"
              rel="noopener noreferrer"
              className="text-accent underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
            >
              Zdjęcie satelitarne
            </a>{" "}
            <span className="text-muted-foreground">(czy teren nie jest już zabudowany)</span>
          </p>
          <p className="mt-1 text-sm">
            <Link
              to={`/lokalizacje/${encodeURIComponent(site.site_id)}/rtb`}
              className="text-accent underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
            >
              Aneks RTB
            </Link>{" "}
            <span className="text-muted-foreground">(PDF i JSON do wysłania partnerowi)</span>
          </p>
          {parcels > 0 && parcels <= 20 && (
            <p className="mt-1 text-sm">
              <Link
                to={`/sprawdz-dzialke?q=${encodeURIComponent(site.parcel_ids.join("\n"))}`}
                className="text-accent underline underline-offset-2 focus-visible:outline-2 focus-visible:outline-accent"
              >
                {parcels === 1 ? "Sprawdź tę działkę" : "Sprawdź te działki"} z aktualnymi danymi
              </Link>
            </p>
          )}
          <div className="mt-2 flex flex-wrap gap-1.5">
            <Badge variant={site.grid_badge === "Opublikowana moc" ? "ok" : site.grid_badge === "Bliskość sieci" ? "accent" : "neutral"}>
              {site.grid_badge}
            </Badge>
            {site.excluded && <Badge variant="bad">Wykluczona</Badge>}
            {site.large_campus && <Badge variant="accent">Duży kampus: wymaga węzła 220/400 kV</Badge>}
            {site.split_suggested && <Badge variant="warn">Duży teren: rozważ podział</Badge>}
            {site.feedback_top_reason && (
              <Badge variant="warn">Zgłoszono: {reasonLabel(site.feedback_top_reason).toLowerCase()}</Badge>
            )}
            {site.flags.map((f) => (
              <Badge key={f}>{f}</Badge>
            ))}
          </div>
          <ProjectActions site_id={site.site_id} watched={site.watched} stage={site.stage} project_note={site.project_note}>
            <ReportProblem siteId={site.site_id} />
          </ProjectActions>
          <SiteFeedback key={`feedback-${site.site_id}`} siteId={site.site_id} />
        </div>
      </div>

      <ToCheck items={site.items} />

      <section className="mt-6" aria-label="Mapa lokalizacji">
        <Sheet sheet={{ ...site.map, layers: [] }} photoUrl={`/api/sites/${encodeURIComponent(site.site_id)}/orthophoto`} />
      </section>

      <section className="mt-6" aria-label="Wynik">
        <Ruler score={site.score} upside={site.upside_score} dim={site.excluded} />
      </section>

      <ProfileCards profiles={site.profiles} className="mt-6" />

      <Level2 siteId={site.site_id} level2={site.level2} />
      <PlanningPath features={site.features} />
      <BackupGpz features={site.features} />
      <NatureDistances features={site.features} />
      <NearestAirport features={site.features} />
      <RailDistance features={site.features} />

      <dl className="grid grid-cols-3 gap-3">
        <Fact label="Działki" value={`${parcels}`} />
        <Fact label="Kompletność danych" value={formatPercent(site.completeness)} />
        <Fact label="Dane z" value={formatDate(site.scored_at)} />
      </dl>

      <ParcelIds ids={site.parcel_ids} />

      <h2 className="mt-6 text-base font-semibold">Dlaczego ta punktacja?</h2>
      <p className="mt-1 mb-3 text-sm text-muted-foreground">
        Każda pozycja pokazuje wynik, maksimum, źródło i pewność. „Brak danych” oznacza, że dane nie zostały jeszcze
        sprawdzone, a nie że lokalizacja jest zła.
      </p>
      <Protokol site={site} />

      <PriceComparables key={`prices-${site.site_id}`} siteId={site.site_id} />
      <PowerEvidenceEditor key={site.site_id} siteId={site.site_id} evidence={site.power_evidence} />

      <ConnectionCostCalculator key={site.site_id} estimatedMw={site.project_mw} features={site.features} />
    </>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border bg-surface p-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-1 font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

/** The site card (brief 8.1 "Karta lokalizacji"): score, why, and what still needs checking. */
export function SiteCardPage() {
  const { siteId = "" } = useParams();
  const site = useQuery({
    queryKey: ["site", siteId],
    queryFn: () => unwrap(api.GET("/api/sites/{site_id}", { params: { path: { site_id: siteId } } })),
    retry: (count, error) => shouldRetry(count, error, 2),
    // While a "Sprawdź glebę i plan" job runs, look again every few seconds.
    refetchInterval: (query) => (level2Active(query.state.data?.level2) ? 5000 : false),
  });
  useEffect(() => {
    if (site.data) rememberOpenedSite(site.data);
  }, [site.data]);
  const notFound = (site.error as { status?: number } | null)?.status === 404;

  return (
    <PageScroll label="Karta lokalizacji">
      <div className="mx-auto max-w-3xl p-4 md:p-6">
        <Link
          to={{ pathname: "/", search: loadHomeView()?.search }}
          state={{ restore: true }}
          className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" aria-hidden /> Wszystkie lokalizacje
        </Link>
        {site.isPending && <p className="mt-4 text-sm text-muted-foreground" role="status">Wczytuję kartę…</p>}
        {notFound && (
          <EmptyState icon={MapPinned} title="Nie ma takiej lokalizacji">
            Lista mogła się zmienić po ostatnim przebiegu oceny.
          </EmptyState>
        )}
        {site.isError && !notFound && (
          <p role="alert" className="mt-4 text-sm text-bad">
            Nie udało się wczytać karty lokalizacji.
          </p>
        )}
        {site.data && (
          <div className="mt-4">
            <SiteCard site={site.data} />
          </div>
        )}
      </div>
    </PageScroll>
  );
}
