import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { paths } from "@/api/schema";
import type { SiteFilters } from "@/lib/sites";

const PAGE = 50; // the API accepts up to 200 per request; each page starts at the cursor the last one returned

/** The filters as the API takes them, for the list and the map tiles alike: both must show the same sites. */
export function apiFilters(filters: SiteFilters) {
  return {
    min_mw: filters.minMw,
    min_ha: filters.minHa,
    include_excluded: filters.includeExcluded,
    voivodeship: filters.voivodeship || undefined,
    powiat: filters.powiat || undefined,
    profile: filters.profile || undefined,
    group: filters.group,
    grid_badge: filters.gridBadge || undefined,
    large_campus: filters.largeCampus || undefined,
    split_suggested: filters.splitSuggested || undefined,
    frozen_gmina: filters.frozenGmina || undefined,
    max_node_km: filters.maxNodeKm ?? undefined,
  } satisfies NonNullable<paths["/api/sites"]["get"]["parameters"]["query"]>;
}

/** The same filters as the query string of the map's site tiles. */
export function tileQuery(filters: SiteFilters): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(apiFilters(filters))) if (value !== undefined) query.set(key, String(value));
  return query.toString();
}

/**
 * The ranked sites for these filters. "Mapa i lista" and the list beside the site card share it, so the card shows the
 * pages already loaded on the list, in the same order.
 *
 * Filters and the box change the key, which starts again from the first page. Pages follow a keyset cursor, so a
 * scoring run between two requests cannot shift rows into or out of the next page.
 */
export function useSites(filters: SiteFilters, bbox: string | null, enabled = true) {
  return useInfiniteQuery({
    queryKey: ["sites", filters, bbox],
    enabled,
    // Panning keeps the previous rows on screen until the new box answers, so the list does not blink.
    placeholderData: bbox ? keepPreviousData : undefined,
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/sites", {
          params: {
            query: {
              ...apiFilters(filters),
              sort: filters.sort,
              bbox: bbox ?? undefined,
              limit: PAGE,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}
