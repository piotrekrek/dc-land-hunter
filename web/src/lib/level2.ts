import type { SiteDetail } from "@/lib/sites";

/** True while an on-demand deepening of this site is queued or running (the card polls then). */
export function level2Active(level2: SiteDetail["level2"] | undefined): boolean {
  return level2?.job_status === "pending" || level2?.job_status === "running";
}
