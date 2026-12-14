import { useCallback, useSyncExternalStore } from "react";

import type { OpsJobs } from "@/api/client";

/**
 * The nav badge is a notification counter: it clears once the Zadania page was opened and comes back only for
 * failures that happened after that. The backend has no "seen" state, so the newest failure time the user has
 * looked at is kept in localStorage, per signed-in user (enough for a team of 2-5 on their own browsers).
 */
const EVENT = "dclh:jobs-seen";
const storageKey = (email: string) => `dclh.jobsSeen.${email}`;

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

function read(email: string | undefined): number {
  if (!email) return -1;
  try {
    const n = Number(localStorage.getItem(storageKey(email)));
    return Number.isFinite(n) && n > 0 ? n : -1;
  } catch {
    return -1;
  }
}

function subscribe(onChange: () => void) {
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function useJobsSeen(email: string | undefined) {
  const seen = useSyncExternalStore(subscribe, () => read(email), () => -1);
  const markSeen = useCallback(
    (ops: OpsJobs) => {
      const newest = newestFailure(ops);
      if (!email || newest === null || newest <= read(email)) return;
      try {
        localStorage.setItem(storageKey(email), String(newest));
      } catch {
        return; // storage unavailable: the badge simply stays
      }
      window.dispatchEvent(new Event(EVENT));
    },
    [email],
  );
  return { seen, markSeen };
}
