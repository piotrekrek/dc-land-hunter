import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";
import { level2Active } from "@/lib/level2";
import type { SiteDetail } from "@/lib/sites";

/**
 * Level 2 of the search (soil classes from KIUG and the plan at the site's points from KIMPZP). The nightly
 * search leaves it to a separate job for most sites, so "nie sprawdzono" is not "źle": the score does not drop
 * for it (PLAN.md, "Search funnel").
 */
export function Level2({ siteId, level2 }: { siteId: string; level2: SiteDetail["level2"] }) {
  const client = useQueryClient();
  const ask = useMutation({
    mutationFn: async () => {
      const { response, error } = await api.POST("/api/sites/{site_id}/deepen", { params: { path: { site_id: siteId } } });
      if (!response.ok) {
        const detail = (error as { detail?: unknown } | undefined)?.detail;
        throw new Error(typeof detail === "string" ? detail : "Nie udało się zlecić sprawdzenia.");
      }
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["site", siteId] }),
  });
  const busy = level2Active(level2) || ask.isPending;
  return (
    <section className="mt-6 rounded-md border bg-surface p-4" aria-labelledby="level2-title" data-testid="level2">
      <h2 id="level2-title" className="text-base font-semibold">
        Gleba i plan
      </h2>
      {level2.depth >= 2 ? (
        <p className="mt-2 text-sm">
          Sprawdzono glebę (KIUG) i plan w punktach działki (KIMPZP){level2.deepened_at ? `: ${formatDate(level2.deepened_at)}` : ""}.
        </p>
      ) : (
        <>
          <p className="mt-2 text-sm">Gleba i plan: nie sprawdzono (poziom 2)</p>
          <p className="mt-1 text-xs text-muted-foreground">
            Brak tego sprawdzenia nie obniża wyniku. Sprawdzenie pyta publiczne serwisy o klasy gleb i plan miejscowy i trwa
            kilka minut.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <Button size="sm" variant="outline" disabled={busy} onClick={() => ask.mutate()}>
              Sprawdź glebę i plan
            </Button>
            {busy && (
              <span className="text-sm text-muted-foreground" role="status">
                {level2.job_status === "running" ? "Trwa sprawdzanie…" : "Czeka w kolejce…"}
              </span>
            )}
            {!busy && level2.job_status === "failed" && (
              <span className="text-sm text-bad">Ostatnie sprawdzenie się nie powiodło. Spróbuj ponownie.</span>
            )}
          </div>
          {ask.isError && (
            <p role="alert" className="mt-2 text-sm text-bad">
              {ask.error.message}
            </p>
          )}
        </>
      )}
    </section>
  );
}
