import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";

import { api, unwrap } from "@/api/client";
import { DecisionButtons } from "@/components/feedback/DecisionButtons";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { formatDate } from "@/lib/format";
import { reasonLabel, statusLabel } from "@/lib/feedback";

/**
 * "Zgłoszenia (n)": the open reports of this site and the approved "Teren zabudowany" that hides it. An admin decides
 * here too. Hidden when there are none or the list cannot be read.
 */
export function SiteFeedback({ siteId }: { siteId: string }) {
  const { user } = useAuth();
  const client = useQueryClient();
  const path = { params: { path: { site_id: siteId } } };
  const reports = useQuery({
    queryKey: ["feedback", "site", siteId],
    queryFn: () => unwrap(api.GET("/api/sites/{site_id}/feedback", path)),
  });
  const remove = useMutation({
    mutationFn: async (id: number) => {
      const { response } = await api.DELETE("/api/feedback/{feedback_id}", { params: { path: { feedback_id: id } } });
      if (!response.ok) throw new Error(`API ${response.status}`);
    },
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["feedback"] }),
        client.invalidateQueries({ queryKey: ["site", siteId] }),
      ]),
  });
  const open = (Array.isArray(reports.data) ? reports.data : []).filter(
    (r) => r.status === "new" || (r.status === "confirmed" && r.reason === "built_up"),
  );
  if (open.length === 0) return null;

  return (
    <section className="mt-3 rounded-md border bg-surface p-3" aria-labelledby="feedback-title" data-testid="site-feedback">
      <h2 id="feedback-title" className="text-sm font-semibold">
        Zgłoszenia ({open.length})
      </h2>
      <ul className="mt-2 flex flex-col gap-2 text-sm">
        {open.map((r) => (
          <li key={r.id} className="flex flex-wrap items-start gap-x-2 gap-y-1">
            <div className="min-w-0 flex-1">
              <span className="font-medium">{reasonLabel(r.reason)}</span>
              {r.comment && <span className="break-words">: {r.comment.length > 140 ? `${r.comment.slice(0, 140)}…` : r.comment}</span>}
              <p className="text-xs text-muted-foreground">
                {r.author_email ?? "autor usunięty"} · {formatDate(r.created_at)} · {statusLabel(r.status)}
              </p>
            </div>
            {user?.role === "admin" && <DecisionButtons report={r} />}
            {r.can_delete && r.status === "new" && (
              <Button variant="ghost" size="sm" disabled={remove.isPending} onClick={() => remove.mutate(r.id)}>
                <Trash2 aria-hidden />
                Usuń
              </Button>
            )}
          </li>
        ))}
      </ul>
      {remove.isError && (
        <p role="alert" className="mt-2 text-sm text-bad">
          Nie udało się usunąć zgłoszenia. Spróbuj ponownie.
        </p>
      )}
    </section>
  );
}
