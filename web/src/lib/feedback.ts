import { useQuery } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

export type FeedbackReason = components["schemas"]["FeedbackBody"]["reason"];
export type FeedbackStatus = components["schemas"]["FeedbackStatusBody"]["status"];
export type FeedbackItem = components["schemas"]["FeedbackOut"];

export const FEEDBACK_MAX_CHARS = 1000;

/** The one place the Polish reason labels live: the dialog, the card and the review table read it. */
export const FEEDBACK_REASONS: ReadonlyArray<{ value: FeedbackReason; label: string; hint: string }> = [
  { value: "built_up", label: "Teren zabudowany", hint: "budynki, hale, magazyny na działce" },
  { value: "land_use", label: "Inne użytkowanie terenu", hint: "las, woda, osiedle, aktywna uprawa, droga" },
  { value: "zoning", label: "Błędne przeznaczenie w planie", hint: "MPZP / plan ogólny mówi co innego" },
  { value: "grid", label: "Błędne dane o sieci", hint: "GPZ lub linia 110 kV nie istnieje albo jest gdzie indziej" },
  { value: "parcels", label: "Błędne granice lub powierzchnia", hint: "działki, kształt, hektary" },
  { value: "restriction", label: "Pominięte ograniczenie", hint: "Natura 2000, powódź, teren górniczy, domy zbyt blisko" },
  { value: "unavailable", label: "Teren niedostępny", hint: "sprzedany, w budowie, inna inwestycja" },
  { value: "other", label: "Inne", hint: "" },
];

export const FEEDBACK_STATUSES: ReadonlyArray<{ value: FeedbackStatus; label: string }> = [
  { value: "new", label: "Nowe" },
  { value: "confirmed", label: "Zatwierdzone" },
  { value: "rejected", label: "Odrzucone" },
  { value: "fixed", label: "Naprawione" },
];

export const reasonLabel = (reason: FeedbackReason): string =>
  FEEDBACK_REASONS.find((r) => r.value === reason)?.label ?? reason;

export const statusLabel = (status: FeedbackStatus): string =>
  FEEDBACK_STATUSES.find((s) => s.value === status)?.label ?? status;

/** "Other" has no meaning without text, so the text is required for it. */
export const commentError = (reason: FeedbackReason | null, comment: string): string | null =>
  reason === "other" && comment.trim() === "" ? "Przy powodzie „Inne” opis jest wymagany." : null;

/** What a decision did, in one line for the reviewer. Only a confirmed "built_up" report changes the site. */
export function decisionEffect(reason: FeedbackReason, status: FeedbackStatus): string {
  if (reason === "built_up" && status === "confirmed")
    return "Zatwierdzone. Lokalizacja straciła punkty i zniknęła z wyników; na mapie może być widoczna jeszcze do 10 minut.";
  if (status === "confirmed") return "Zatwierdzone. Ten powód nie zmienia punktacji.";
  if (status === "rejected") return "Odrzucone. Punktacja bez zmian.";
  if (status === "fixed") return "Oznaczone jako naprawione.";
  return "Decyzja cofnięta. Zgłoszenie wróciło do nowych.";
}

const REFRESH_MS = 5 * 60_000;

/** How many reports wait for a decision: the badge on "Zgłoszenia", for admins (they decide). */
export function useWaitingReports(enabled: boolean): number {
  const { data } = useQuery({
    queryKey: ["feedback", "waiting"],
    queryFn: () => unwrap(api.GET("/api/feedback", { params: { query: { status: "new", limit: 1 } } })),
    enabled,
    refetchInterval: REFRESH_MS,
  });
  return data?.total ?? 0;
}
