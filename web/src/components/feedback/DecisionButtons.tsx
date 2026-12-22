import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Undo2, X } from "lucide-react";

import { api, unwrap } from "@/api/client";
import { Button } from "@/components/ui/button";
import type { FeedbackItem, FeedbackStatus } from "@/lib/feedback";

/** Approving "Teren zabudowany" takes the site off every list, so all queries that show sites are read again. */
const AFFECTED = ["feedback", "site", "sites", "sites-total", "site-areas", "stations"];

/** An admin's decision on a report: Zatwierdź / Odrzuć on a new one, "Cofnij decyzję" on a decided one. */
export function DecisionButtons({
  report,
  onDecided,
}: {
  report: Pick<FeedbackItem, "id" | "reason" | "status">;
  onDecided?: (status: FeedbackStatus) => void;
}) {
  const client = useQueryClient();
  const decide = useMutation({
    mutationFn: (status: FeedbackStatus) =>
      unwrap(api.PATCH("/api/feedback/{feedback_id}", { params: { path: { feedback_id: report.id } }, body: { status } })),
    onSuccess: async (_, status) => {
      onDecided?.(status);
      await Promise.all(AFFECTED.map((key) => client.invalidateQueries({ queryKey: [key] })));
    },
  });
  const button = (status: FeedbackStatus, label: string, icon: React.ReactNode, variant: "default" | "outline" | "ghost") => (
    <Button variant={variant} size="sm" disabled={decide.isPending} onClick={() => decide.mutate(status)}>
      {icon}
      {label}
    </Button>
  );
  return (
    <div className="flex flex-wrap items-center gap-2">
      {report.status === "new" ? (
        <>
          {button("confirmed", "Zatwierdź", <Check aria-hidden />, "default")}
          {button("rejected", "Odrzuć", <X aria-hidden />, "outline")}
        </>
      ) : (
        button("new", "Cofnij decyzję", <Undo2 aria-hidden />, "outline")
      )}
      {/* Not for built_up: there "confirmed" keeps the site hidden, and "fixed" would bring it back. */}
      {report.status === "confirmed" && report.reason !== "built_up" && button("fixed", "Oznacz jako naprawione", null, "ghost")}
      {decide.isError && (
        <span role="alert" className="text-sm text-bad">
          Nie udało się zapisać decyzji. Spróbuj ponownie.
        </span>
      )}
    </div>
  );
}
