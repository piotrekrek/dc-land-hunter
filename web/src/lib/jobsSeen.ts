import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef } from "react";

import { api, unwrap, type OpsJobs } from "@/api/client";

/**
 * The nav badge is a notification counter: it clears once the Zadania page was opened and comes back only for
 * failures that happened after that. The "seen" time lives on the account (`seen_at` in GET /api/ops/jobs), so
 * reading the errors on one device clears the badge on all of them.
 */

/** Time (ms) of the newest failure in the payload, or null when nothing failed. */
export function newestFailure(ops: OpsJobs): number | null {
  const times = [
    ...ops.failing_powiats.map((p) => p.failed_at),
    ...ops.recent.filter((j) => j.status === "failed").map((j) => j.finished_at ?? j.created_at),
  ]
    .map((t) => (t ? Date.parse(t) : Number.NaN))
    .filter((t) => !Number.isNaN(t));
  return times.length ? Math.max(...times) : null;
}

/** What the badge shows: the backend's count, unless every failure is already known to the user. */
export function unseenAttention(ops: OpsJobs | undefined, seen: number): number {
  if (!ops || ops.attention <= 0) return 0;
  const newest = newestFailure(ops);
  // No timestamp to compare (should not happen while attention > 0): keep showing it rather than hide a failure.
  return newest === null || newest > seen ? ops.attention : 0;
}

/** The account's seen time (ms) from the payload; -1 when the account never opened the page. */
export function seenAt(ops: OpsJobs | undefined): number {
  const t = ops?.seen_at ? Date.parse(ops.seen_at) : Number.NaN;
  return Number.isNaN(t) ? -1 : t;
}

export function useJobsSeen(ops: OpsJobs | undefined) {
  const queryClient = useQueryClient();
  const sent = useRef(-1); // newest time already reported, so a refetch does not repeat the request
  const { mutate } = useMutation({
    mutationFn: (upTo: number) =>
      unwrap(api.POST("/api/ops/jobs/seen", { body: { up_to: new Date(upTo).toISOString() } })),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["ops-jobs"] }),
    onError: () => {
      sent.current = -1; // let the next visit try again; the badge simply stays
    },
  });
  const markSeen = useCallback(
    (data: OpsJobs) => {
      const newest = newestFailure(data);
      if (newest === null || newest <= seenAt(data) || newest <= sent.current) return;
      sent.current = newest;
      mutate(newest);
    },
    [mutate],
  );
  return { seen: seenAt(ops), markSeen };
}
