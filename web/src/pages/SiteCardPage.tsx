import { useQuery } from "@tanstack/react-query";
import { FileText, MapPinned } from "lucide-react";
import { useEffect, type ReactNode } from "react";
import { Link, useParams } from "react-router";

import { api, shouldRetry, unwrap } from "@/api/client";
import { EmptyState } from "@/components/EmptyState";
import { mapsUrl, satelliteUrl } from "@/components/map/popup";
import { PageScroll } from "@/components/PageScroll";
import { CardSection } from "@/components/site/CardSection";
import { ConnectionCostCalculator } from "@/components/site/ConnectionCostCalculator";
import { Fact } from "@/components/site/Fact";
import { Level2 } from "@/components/site/Level2";
import { ParcelIds } from "@/components/site/ParcelIds";
import { PlanningPath } from "@/components/site/PlanningPath";
import { PowerEvidenceEditor } from "@/components/site/PowerEvidenceEditor";
import { PreparationCosts } from "@/components/site/PreparationCosts";
import { PriceComparables } from "@/components/site/PriceComparables";
import { ProfileRows } from "@/components/site/ProfileRows";
import { ProjectActions } from "@/components/site/ProjectActions";
import { ReportProblem } from "@/components/site/ReportProblem";
import { ScoreSummary } from "@/components/site/ScoreSummary";
import { SiteFeedback } from "@/components/site/SiteFeedback";
import { SitePhoto } from "@/components/site/SitePhoto";
import { SiteRail } from "@/components/site/SiteRail";
import { Surroundings } from "@/components/site/Surroundings";
import { ToCheck } from "@/components/site/ToCheck";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { connectionCost } from "@/lib/connectionCost";
import { formatDate, formatHa, formatMW, formatNumber, formatPercent, plural } from "@/lib/format";
import { loadHomeView, rememberOpenedSite } from "@/lib/homeView";
import { level2Active } from "@/lib/level2";
import { evidenceLabel } from "@/lib/rtb";
import { CATEGORY_LABEL, geoportalParcelUrl, siteTitle, type SiteDetail } from "@/lib/sites";
import { sourceLabel } from "@/lib/sources";
import { checkGroups } from "@/lib/toCheck";
import { cn } from "@/lib/utils";
import { decision, freeLand } from "@/lib/verdict";

const TONE = { bad: "bg-bad-soft", warn: "bg-warn-soft", ok: "bg-ok-soft" } as const;

const parcelCount = (n: number) => plural(n, "działka", "działki", "działek");
const checkCount = (n: number) => plural(n, "sprawa", "sprawy", "spraw");

function Facts({ site }: { site: SiteDetail }) {
  const free = freeLand(site);
  const line = site.features.dist_line110_km?.value;
  const n = (value: number, digits = 1) => formatNumber(value, digits);
  // Once every gap is filled, or too small to show, there is nothing left to gain.
  const upside = n(site.upside_score, 0);
  const gain = site.upside_score > site.score && upside !== n(site.score, 0);
  return (
    <dl className="mt-5 grid grid-cols-2 gap-x-6 gap-y-4">
      <Fact value={n(site.score, 0)} unit="/ 100" label={gain ? `punktów, do ${upside} po uzupełnieniu danych` : "punktów"} testId="score" />
      {free ? (
        <Fact value={n(free.ha)} unit="ha" label="największa część wolna od zabudowy" warn={free.tooSmall} testId="free-ha" />
      ) : (
        <Fact value={n(site.area_ha)} unit="ha" label={`powierzchni, miejsce na ok. ${formatMW(Math.round(site.estimated_mw))}`} testId="area" />
      )}
      <Fact value={n(site.project_mw)} unit="MW" label={`cel projektu, ${formatMW(site.it_mw)} mocy IT przy PUE ${n(site.pue, 2)} (szacunek)`} testId="project-mw" />
      {typeof line === "number" && <Fact value={n(line)} unit="km" label="do linii 110 kV (szacunek)" testId="line-km" />}
    </dl>
  );
}

function Outside({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="text-accent underline underline-offset-2">
      {children}
    </a>
  );
}

function SiteCard({ site }: { site: SiteDetail }) {
  const parcels = site.parcel_ids.length;
  const firstParcel = site.parcel_ids[0];
  const key = decision(site);
  const checks = checkGroups(site.items, site.profiles);
  const checkTotal = checks.reduce((n, g) => n + g.entries.length, 0);
  const deciding = checks.find((g) => g.id === "deciding")?.entries.length ?? 0;
  const place = [site.powiat && `pow. ${site.powiat.replace(/^powiat\s+/i, "")}`, site.voivodeship, parcelCount(parcels)].filter(Boolean).join(", ");
  const gap = site.categories
    .filter((c) => c.max_points - c.points >= 1)
    .sort((a, b) => b.max_points - b.points - (a.max_points - a.points))[0];
  const headroom = site.features.published_gpz_headroom_mw;
  const zoning = site.items.find((i) => i.key === "zoning");
  const neighbours = site.features.expansion_ha?.value;

  return (
    <div className="grid gap-x-10 gap-y-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,380px)] xl:grid-rows-[auto_1fr] 2xl:grid-cols-[minmax(0,1fr)_minmax(0,430px)]">
      <div className="min-w-0">
        <h1 className="text-3xl font-semibold tracking-tight">{siteTitle(site)}</h1>
        <p className="mt-1 text-muted-foreground">{place}</p>
        {(site.excluded || site.large_campus || site.split_suggested) && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {site.excluded && <Badge variant="bad">Wykluczona</Badge>}
            {site.large_campus && <Badge variant="accent">Duży kampus: wymaga węzła 220/400 kV</Badge>}
            {site.split_suggested && <Badge variant="warn">Duży teren: rozważ podział</Badge>}
          </div>
        )}
        <SiteFeedback siteId={site.site_id} />
        {key && (
          <div className={cn("mt-4 rounded-md px-4 py-3.5", TONE[key.tone])} data-testid="decision" data-tone={key.tone}>
            <p className="font-semibold">{key.title}</p>
            <p className="mt-1 text-sm">{key.text}</p>
          </div>
        )}
        <ProfileRows profiles={site.profiles} />
        <ProjectActions site_id={site.site_id} watched={site.watched} stage={site.stage} project_note={site.project_note}>
          <Button asChild variant="outline" className="max-sm:px-3">
            <Link to={`/lokalizacje/${encodeURIComponent(site.site_id)}/rtb`}>
              <FileText aria-hidden />
              <span className="max-sm:sr-only">Aneks RTB</span>
            </Link>
          </Button>
          <ReportProblem siteId={site.site_id} />
        </ProjectActions>
      </div>

      <div className="min-w-0 xl:col-start-2 xl:row-span-2 xl:row-start-1">
        <section aria-label="Zdjęcie i fakty">
          <SitePhoto map={site.map} photoUrl={`/api/sites/${encodeURIComponent(site.site_id)}/orthophoto`} />
          <p className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-[13px]">
            <Outside href={mapsUrl(site.lon, site.lat)}>Mapy Google</Outside>
            <Outside href={satelliteUrl(site.lon, site.lat)}>Zdjęcie satelitarne</Outside>
            {firstParcel && <Outside href={geoportalParcelUrl(firstParcel)}>Geoportal</Outside>}
            <Link to={{ pathname: "/", search: loadHomeView()?.search }} state={{ restore: true }} className="text-accent underline underline-offset-2">
              Mapa i lista
            </Link>
          </p>
          <Facts site={site} />
        </section>
        <Surroundings site={site} />
      </div>

      <div className="min-w-0">
        <CardSection title="Do sprawdzenia" open summary={checkTotal === 0 ? "brak otwartych spraw" : `${checkCount(checkTotal)}${deciding > 0 ? `, ${plural(deciding, "decyduje", "decydują", "decyduje")} o ocenie` : ""}`}>
          <ToCheck groups={checks} />
        </CardSection>
        <CardSection
          title="Punktacja"
          summary={`${formatNumber(site.score, 0)} z 100${gap ? `, najwięcej brakuje: ${(CATEGORY_LABEL[gap.category] ?? gap.category).toLowerCase()} (${formatNumber(gap.max_points - gap.points, 0)} pkt)` : ""}`}
        >
          <ScoreSummary site={site} />
        </CardSection>
        <CardSection title="Plan i gleba" summary={site.level2.depth < 2 ? "gleby i planu w punktach jeszcze nie sprawdzono" : (zoning?.explanation_pl.split(":").slice(0, 2).join(":") ?? "sprawdzono")}>
          {zoning && <p className="text-sm">{zoning.explanation_pl}</p>}
          <PlanningPath features={site.features} />
          <Level2 siteId={site.site_id} level2={site.level2} />
        </CardSection>
        <CardSection title="Przyłączenie i ceny" summary={`${formatNumber(connectionCost(site.project_mw).frozen / 1_000_000)} mln zł zamrożone przy ${formatMW(site.project_mw)}`}>
          <p className="text-sm" data-testid="grid-headroom">
            {typeof headroom?.value === "number" && headroom.confidence !== "missing" ? (
              <>
                {sourceLabel(headroom.source_id)}{headroom.as_of && ` (${formatDate(headroom.as_of)})`} podaje szacunek{" "}
                <b className="font-semibold">{headroom.value > 0 && headroom.value < 0.1 ? `poniżej ${formatMW(0.1)}` : formatMW(headroom.value)}</b>{" "}
                {site.published_gpz?.group ? "dla grupy GPZ." : "dla GPZ lub grupy GPZ."}{" "}
                {headroom.source_id === "enea" && "Dane dotyczą tylko odbiorców SN/nN. "}
                {site.published_gpz ? <span data-testid="published-gpz">{site.published_gpz.text_pl} </span> : "Brak informacji o stacji. "}
                Ta wartość nie rozstrzyga, czy teren można przyłączyć do sieci 110 kV.
              </>
            ) : "Brak danych o mocy dla odbiorców przy pobliskim GPZ."}
          </p>
          <ConnectionCostCalculator estimatedMw={site.project_mw} features={site.features} />
          <PriceComparables siteId={site.site_id} />
          <PreparationCosts key={site.site_id} site={site} />
        </CardSection>
        <CardSection title="Dowód mocy" summary={site.power_evidence.recorded ? evidenceLabel(site.power_evidence.level) : "plotka, nic nie wpisano"}>
          <PowerEvidenceEditor siteId={site.site_id} evidence={site.power_evidence} />
        </CardSection>
        <CardSection title="Działki" summary={`${parcelCount(parcels)}, ${formatHa(site.area_ha)}`}>
          <p className="text-sm" data-testid="spare-ha">
            Teren mieści ok. {formatMW(Math.round(site.estimated_mw))}.{" "}
            {site.spare_ha > 0 ? `Ponad cel ${formatMW(site.project_mw)} zostaje ${formatHa(site.spare_ha)} własnego terenu.` : "Cel projektu zajmuje cały teren."}
            {typeof neighbours === "number" && neighbours > 0 && ` Obok, do 20 m od granicy, jest ${formatHa(neighbours)} sąsiednich działek; ich przeznaczenia i dostępności nie sprawdzono.`}
          </p>
          <ParcelIds ids={site.parcel_ids} />
          {parcels > 0 && parcels <= 20 && (
            <p className="mt-3 text-sm">
              <Link to={`/sprawdz-dzialke?q=${encodeURIComponent(site.parcel_ids.join("\n"))}`} className="text-accent underline underline-offset-2">
                {parcels === 1 ? "Sprawdź tę działkę" : "Sprawdź te działki"} z aktualnymi danymi
              </Link>
            </p>
          )}
        </CardSection>
        <p className="border-t pt-4 text-sm text-muted-foreground">
          Dane z {formatDate(site.scored_at)}, kompletność {formatPercent(site.completeness)}. Moc z sieci to szacunek. Wiążą tylko warunki przyłączenia od
          operatora.
        </p>
      </div>
    </div>
  );
}

/** The site card (brief 8.1 "Karta lokalizacji"): is this site worth a call, why, and what still needs checking. */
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
    <div className="relative flex h-full flex-col lg:flex-row">
      <SiteRail siteId={siteId} site={site.data} />
      {/* The key opens every site at the top, with its own drafts and open sections. */}
      <PageScroll key={siteId} label="Karta lokalizacji" className="min-h-0 flex-1 bg-surface">
        <div className="max-w-[1240px] p-4 pb-24 sm:p-5 sm:pb-24 lg:px-9 lg:py-7">
          {site.isPending && (
            <p className="text-sm text-muted-foreground" role="status">
              Wczytuję kartę…
            </p>
          )}
          {notFound && (
            <EmptyState icon={MapPinned} title="Nie ma takiej lokalizacji">
              Lista mogła się zmienić po ostatnim przebiegu oceny.
            </EmptyState>
          )}
          {site.isError && !notFound && (
            <p role="alert" className="text-sm text-bad">
              Nie udało się wczytać karty lokalizacji.
            </p>
          )}
          {site.data && <SiteCard site={site.data} />}
        </div>
      </PageScroll>
    </div>
  );
}
