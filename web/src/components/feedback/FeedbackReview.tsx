import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { api, unwrap } from "@/api/client";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/lib/auth";
import {
  FEEDBACK_REASONS,
  FEEDBACK_STATUSES,
  type FeedbackReason,
  type FeedbackStatus,
  reasonLabel,
  statusLabel,
} from "@/lib/feedback";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

const PAGE = 100;

/** Ustawienia → "Zgłoszenia błędów": everyone reads, only an admin changes the status. CSV for the analysis. */
export function FeedbackReview() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const client = useQueryClient();
  const [status, setStatus] = useState<FeedbackStatus | "">("");
  const [reason, setReason] = useState<FeedbackReason | "">("");
  const [offset, setOffset] = useState(0);
  const query = { ...(status && { status }), ...(reason && { reason }) };
  const list = useQuery({
    queryKey: ["feedback", "list", status, reason, offset],
    queryFn: () => unwrap(api.GET("/api/feedback", { params: { query: { ...query, limit: PAGE, offset } } })),
  });
  const change = useMutation({
    mutationFn: ({ id, next }: { id: number; next: FeedbackStatus }) =>
      unwrap(api.PATCH("/api/feedback/{feedback_id}", { params: { path: { feedback_id: id } }, body: { status: next } })),
    onSuccess: () => client.invalidateQueries({ queryKey: ["feedback"] }),
  });
  const csv = `/api/feedback.csv${new URLSearchParams(query).size ? `?${new URLSearchParams(query)}` : ""}`;
  const total = list.data?.total ?? 0;
  const pick = "h-8 rounded-md border bg-surface px-2 text-sm";

  return (
    <Card className="mt-4" data-testid="feedback-review">
      <CardHeader>
        <CardTitle>Zgłoszenia błędów</CardTitle>
      </CardHeader>
      <CardContent className="text-sm">
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1">
            Status
            <select
              className={pick}
              value={status}
              onChange={(e) => { setStatus(e.target.value as FeedbackStatus | ""); setOffset(0); }}
            >
              <option value="">Wszystkie</option>
              {FEEDBACK_STATUSES.map((s) => (
                <option key={s.value} value={s.value}>{s.label}</option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            Powód
            <select
              className={pick}
              value={reason}
              onChange={(e) => { setReason(e.target.value as FeedbackReason | ""); setOffset(0); }}
            >
              <option value="">Wszystkie</option>
              {FEEDBACK_REASONS.map((r) => (
                <option key={r.value} value={r.value}>{r.label}</option>
              ))}
            </select>
          </label>
          <a href={csv} download className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
            <Download aria-hidden />
            Eksportuj CSV
          </a>
        </div>
        {list.isPending && <p className="mt-3 text-muted-foreground" role="status">Wczytuję zgłoszenia…</p>}
        {list.isError && <p role="alert" className="mt-3 text-bad">Nie udało się wczytać zgłoszeń.</p>}
        {change.isError && <p role="alert" className="mt-3 text-bad">Nie udało się zmienić statusu.</p>}
        {list.data && total === 0 && <p className="mt-3 text-muted-foreground">Brak zgłoszeń.</p>}
        {list.data && total > 0 && (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[40rem] text-left">
              <thead className="text-xs text-muted-foreground">
                <tr>
                  <th className="py-1 pr-3 font-medium">Data</th>
                  <th className="py-1 pr-3 font-medium">Lokalizacja</th>
                  <th className="py-1 pr-3 font-medium">Powód</th>
                  <th className="py-1 pr-3 font-medium">Opis</th>
                  <th className="py-1 pr-3 font-medium">Autor</th>
                  <th className="py-1 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((r) => {
                  const place = [r.snapshot.gmina, r.snapshot.powiat].filter(Boolean).join(", ");
                  return (
                    <tr key={r.id} className="border-t align-top" data-testid="feedback-row">
                      <td className="py-1.5 pr-3 whitespace-nowrap">{formatDate(r.created_at)}</td>
                      <td className="py-1.5 pr-3">
                        <Link
                          to={`/lokalizacje/${encodeURIComponent(r.site_id)}`}
                          className="text-accent underline underline-offset-2"
                        >
                          {place || "Karta lokalizacji"}
                        </Link>
                      </td>
                      <td className="py-1.5 pr-3">{reasonLabel(r.reason)}</td>
                      <td className="max-w-[16rem] py-1.5 pr-3 break-words">{r.comment ?? "—"}</td>
                      <td className="py-1.5 pr-3 break-all">{r.author_email ?? "—"}</td>
                      <td className="py-1.5">
                        {isAdmin ? (
                          <select
                            aria-label={`Status zgłoszenia ${r.id}`}
                            className={pick}
                            value={r.status}
                            disabled={change.isPending}
                            onChange={(e) => change.mutate({ id: r.id, next: e.target.value as FeedbackStatus })}
                          >
                            {FEEDBACK_STATUSES.map((s) => (
                              <option key={s.value} value={s.value}>{s.label}</option>
                            ))}
                          </select>
                        ) : (
                          statusLabel(r.status)
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {total > PAGE && (
              <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
                <button type="button" className="underline disabled:no-underline disabled:opacity-50" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
                  Nowsze
                </button>
                <span>{offset + 1}–{Math.min(offset + PAGE, total)} z {total}</span>
                <button type="button" className="underline disabled:no-underline disabled:opacity-50" disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>
                  Starsze
                </button>
              </div>
            )}
          </div>
        )}
        {!isAdmin && <p className="mt-3 text-xs text-muted-foreground">Status zgłoszenia zmienia administrator.</p>}
      </CardContent>
    </Card>
  );
}
