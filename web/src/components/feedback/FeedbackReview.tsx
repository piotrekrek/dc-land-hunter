import { useQuery } from "@tanstack/react-query";
import { Download, Image } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { api, unwrap } from "@/api/client";
import { Sheet } from "@/components/check/Sheet";
import { satelliteUrl } from "@/components/map/popup";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/lib/auth";
import {
  decisionEffect,
  FEEDBACK_REASONS,
  FEEDBACK_STATUSES,
  type FeedbackItem,
  type FeedbackReason,
  type FeedbackStatus,
  reasonLabel,
  statusLabel,
} from "@/lib/feedback";
import { formatDate, formatHa, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

import { DecisionButtons } from "./DecisionButtons";

const PAGE = 100;
const STATUS_VARIANT: Record<FeedbackStatus, BadgeProps["variant"]> = {
  new: "warn",
  confirmed: "bad",
  rejected: "neutral",
  fixed: "ok",
};
const EMPTY: Record<FeedbackStatus | "", string> = {
  new: "Nie ma zgłoszeń do przejrzenia.",
  confirmed: "Brak zatwierdzonych zgłoszeń.",
  rejected: "Brak odrzuconych zgłoszeń.",
  fixed: "Brak naprawionych zgłoszeń.",
  "": "Brak zgłoszeń.",
};

/** The review of the "Zgłoś błąd" reports: everyone reads, an admin approves or rejects. CSV for the analysis. */
export function FeedbackReview() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [status, setStatus] = useState<FeedbackStatus | "">("new");
  const [reason, setReason] = useState<FeedbackReason | "">("");
  const [offset, setOffset] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const query = { ...(status && { status }), ...(reason && { reason }) };
  const list = useQuery({
    queryKey: ["feedback", "list", status, reason, offset],
    queryFn: () => unwrap(api.GET("/api/feedback", { params: { query: { ...query, limit: PAGE, offset } } })),
  });
  const csv = `/api/feedback.csv${new URLSearchParams(query).size ? `?${new URLSearchParams(query)}` : ""}`;
  const total = list.data?.total ?? 0;
  const show = (next: FeedbackStatus | "") => {
    setStatus(next);
    setOffset(0);
    setNotice(null);
  };

  return (
    <div data-testid="feedback-review">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="Status zgłoszeń">
        {[...FEEDBACK_STATUSES, { value: "" as const, label: "Wszystkie" }].map((s) => (
          <button
            key={s.value}
            type="button"
            aria-pressed={status === s.value}
            onClick={() => show(s.value)}
            className={cn(
              "min-h-9 rounded-md px-3 py-1.5 text-sm transition-colors",
              status === s.value
                ? "bg-accent-soft font-medium text-accent-soft-foreground"
                : "text-muted-foreground hover:bg-surface-2 hover:text-foreground",
            )}
          >
            {s.label}
          </button>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
        <label className="flex items-center gap-2">
          Powód
          <select
            className="h-8 rounded-md border bg-surface px-2 text-sm"
            value={reason}
            onChange={(e) => {
              setReason(e.target.value as FeedbackReason | "");
              setOffset(0);
            }}
          >
            <option value="">Wszystkie</option>
            {FEEDBACK_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <a href={csv} download className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
          <Download aria-hidden />
          Eksportuj CSV
        </a>
      </div>
      {!isAdmin && <p className="mt-3 text-sm text-muted-foreground">Zgłoszenia zatwierdza i odrzuca administrator.</p>}
      <p role="status" className="mt-3 text-sm text-ok empty:hidden">
        {notice}
      </p>
      {list.isPending && <p className="mt-3 text-sm text-muted-foreground" role="status">Wczytuję zgłoszenia…</p>}
      {list.isError && <p role="alert" className="mt-3 text-sm text-bad">Nie udało się wczytać zgłoszeń.</p>}
      {list.data && total === 0 && <p className="mt-3 text-sm text-muted-foreground">{EMPTY[status]}</p>}
      <ul className="mt-3 flex flex-col gap-3">
        {list.data?.items.map((r) => (
          <li key={r.id}>
            <Report report={r} isAdmin={isAdmin} onDecided={(next) => setNotice(decisionEffect(r.reason, next))} />
          </li>
        ))}
      </ul>
      {total > PAGE && (
        <div className="mt-3 flex items-center gap-2 text-xs text-muted-foreground">
          <Button variant="ghost" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
            Nowsze
          </Button>
          <span>
            {offset + 1}–{Math.min(offset + PAGE, total)} z {total}
          </span>
          <Button variant="ghost" size="sm" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
            Starsze
          </Button>
        </div>
      )}
    </div>
  );
}

/** What the site looked like when it was reported (the snapshot): it may have changed or left the list since. */
function facts(snapshot: FeedbackItem["snapshot"]): string {
  const { area_ha: area, score, built_up_pct: built } = snapshot;
  return [
    typeof area === "number" && formatHa(area),
    typeof score === "number" && `punktacja przy zgłoszeniu ${formatNumber(score, 0)} pkt`,
    typeof built === "number" && `budynki wg BDOT10k: ${formatNumber(built, 1)}% terenu`,
  ]
    .filter(Boolean)
    .join(" · ");
}

function Report({ report: r, isAdmin, onDecided }: { report: FeedbackItem; isAdmin: boolean; onDecided: (s: FeedbackStatus) => void }) {
  const [photo, setPhoto] = useState(false);
  const place = [r.snapshot.gmina, r.snapshot.powiat].filter(Boolean).join(", ");
  const { lon, lat } = r.snapshot;
  return (
    <Card className="p-4" data-testid="feedback-row">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">{reasonLabel(r.reason)}</h2>
        <Badge variant={STATUS_VARIANT[r.status]}>{statusLabel(r.status)}</Badge>
      </div>
      <p className="mt-1 text-sm">
        <Link to={`/lokalizacje/${encodeURIComponent(r.site_id)}`} className="text-accent underline underline-offset-2">
          {place || "Karta lokalizacji"}
        </Link>
        {typeof lon === "number" && typeof lat === "number" && (
          <>
            {" · "}
            <a href={satelliteUrl(lon, lat)} target="_blank" rel="noopener noreferrer" className="text-accent underline underline-offset-2">
              Zdjęcie satelitarne
            </a>
          </>
        )}
      </p>
      <p className="mt-1 text-sm text-muted-foreground">{facts(r.snapshot)}</p>
      {r.comment && <p className="mt-2 text-sm break-words">„{r.comment}”</p>}
      <p className="mt-2 text-xs break-words text-muted-foreground">
        {r.author_email ?? "autor usunięty"} · {formatDate(r.created_at)}
      </p>
      {isAdmin && r.status === "new" && r.reason === "built_up" && (
        <p className="mt-2 text-sm text-muted-foreground">
          Zatwierdzenie zabiera lokalizacji wszystkie punkty i usuwa ją z listy, mapy i rankingu stacji. Decyzję można cofnąć.
        </p>
      )}
      <div className="mt-3 flex flex-wrap items-start gap-2">
        {isAdmin && <DecisionButtons report={r} onDecided={onDecided} />}
        <Button variant="outline" size="sm" aria-expanded={photo} onClick={() => setPhoto((p) => !p)}>
          <Image aria-hidden />
          {photo ? "Ukryj zdjęcie" : "Pokaż na zdjęciu"}
        </Button>
      </div>
      {photo && <SitePhoto siteId={r.site_id} />}
    </Card>
  );
}

/** The site's outline on the orthophoto, so the reviewer sees whether the land is built up without leaving the page. */
function SitePhoto({ siteId }: { siteId: string }) {
  const site = useQuery({
    queryKey: ["site", siteId],
    queryFn: () => unwrap(api.GET("/api/sites/{site_id}", { params: { path: { site_id: siteId } } })),
  });
  if (site.isPending) return <p role="status" className="mt-3 text-sm text-muted-foreground">Wczytuję obrys…</p>;
  if (site.isError) {
    const gone = (site.error as { status?: number }).status === 404;
    return (
      <p role="alert" className="mt-3 text-sm text-bad">
        {gone ? "Tej lokalizacji nie ma już w wynikach ostatniego wyszukiwania. Użyj zdjęcia satelitarnego." : "Nie udało się wczytać obrysu."}
      </p>
    );
  }
  return (
    <Sheet
      className="mt-3 max-w-xl"
      sheet={{ ...site.data.map, layers: [] }}
      photoUrl={`/api/sites/${encodeURIComponent(siteId)}/orthophoto`}
      photoFirst
    />
  );
}
