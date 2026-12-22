import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Flag } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import { api, unwrap } from "@/api/client";
import { Button } from "@/components/ui/button";
import { commentError, FEEDBACK_MAX_CHARS, FEEDBACK_REASONS, type FeedbackReason } from "@/lib/feedback";

/** "Zgłoś błąd": the team tells us the search got this site wrong. The score changes only when an admin approves "Teren zabudowany". */
export function ReportProblem({ siteId }: { siteId: string }) {
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(false);
  return (
    <>
      <Button variant="outline" className="max-sm:px-3" onClick={() => { setDone(false); setOpen(true); }}>
        <Flag aria-hidden />
        <span className="max-sm:sr-only">Zgłoś błąd</span>
      </Button>
      {done && (
        <span role="status" className="text-sm text-ok">
          Dziękujemy, zgłoszenie zapisane
        </span>
      )}
      {open && <ReportDialog siteId={siteId} onClose={() => setOpen(false)} onSent={() => { setOpen(false); setDone(true); }} />}
    </>
  );
}

function ReportDialog({ siteId, onClose, onSent }: { siteId: string; onClose: () => void; onSent: () => void }) {
  const client = useQueryClient();
  const titleId = useId();
  const [reason, setReason] = useState<FeedbackReason | null>(null);
  const [comment, setComment] = useState("");
  const [touched, setTouched] = useState(false);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => first.current?.focus(), []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const send = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/sites/{site_id}/feedback", {
          params: { path: { site_id: siteId } },
          body: { reason: reason as FeedbackReason, comment: comment.trim() || null },
        }),
      ),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["site", siteId] }),
        client.invalidateQueries({ queryKey: ["feedback"] }),
      ]);
      onSent();
    },
  });
  const missingText = commentError(reason, comment);
  const canSend = reason !== null && missingText === null && !send.isPending;

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 sm:items-center" onClick={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}
        className="max-h-[90dvh] w-full max-w-lg overflow-y-auto rounded-t-lg border bg-surface p-4 shadow-lg sm:rounded-lg"
      >
        <h2 id={titleId} className="text-base font-semibold">
          Zgłoś błąd w tej lokalizacji
        </h2>
        <form
          className="mt-3"
          onSubmit={(e) => {
            e.preventDefault();
            setTouched(true);
            if (canSend) send.mutate();
          }}
        >
          <fieldset>
            <legend className="text-sm font-medium">Co się nie zgadza?</legend>
            <div className="mt-2 flex flex-col gap-2">
              {FEEDBACK_REASONS.map((r, i) => (
                <label key={r.value} className="flex items-start gap-2 text-sm">
                  <input
                    ref={i === 0 ? first : undefined}
                    type="radio"
                    name="feedback-reason"
                    value={r.value}
                    checked={reason === r.value}
                    onChange={() => setReason(r.value)}
                    className="mt-1"
                  />
                  <span>
                    {r.label}
                    {r.hint && <span className="block text-xs text-muted-foreground">{r.hint}</span>}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="mt-3 block text-sm font-medium" htmlFor="feedback-comment">
            Opis (opcjonalnie)
          </label>
          <textarea
            id="feedback-comment"
            value={comment}
            maxLength={FEEDBACK_MAX_CHARS}
            rows={4}
            placeholder="np. na ortofoto z 2025 widać trzy hale w północnej części"
            onChange={(e) => setComment(e.target.value)}
            className="mt-1 w-full rounded-md border bg-surface p-2 text-sm"
          />
          <p className="mt-1 flex justify-between gap-2 text-xs text-muted-foreground">
            <span>
              Nie wpisuj danych osobowych (np. nazwisk właścicieli, telefonów). Zgłoszenie można usunąć w każdej chwili.
            </span>
            <span className="tabular-nums" aria-label="Liczba znaków">
              {comment.length}/{FEEDBACK_MAX_CHARS}
            </span>
          </p>
          {touched && reason === null && (
            <p role="alert" className="mt-2 text-sm text-bad">
              Wybierz, co się nie zgadza.
            </p>
          )}
          {(reason !== null && missingText) && (
            <p role="alert" className="mt-2 text-sm text-bad">
              {missingText}
            </p>
          )}
          {send.isError && (
            <p role="alert" className="mt-2 text-sm text-bad">
              Nie udało się zapisać zgłoszenia. Spróbuj ponownie.
            </p>
          )}
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={onClose}>
              Anuluj
            </Button>
            <Button type="submit" size="sm" disabled={reason !== null && !canSend}>
              Wyślij zgłoszenie
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
