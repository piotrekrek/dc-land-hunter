import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { SiteFilters } from "@/lib/sites";

const PAGE = 50; // the API accepts up to 200 per request; each page starts at the cursor the last one returned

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
              sort: filters.sort,
              min_mw: filters.minMw,
              min_ha: filters.minHa,
              include_excluded: filters.includeExcluded,
              voivodeship: filters.voivodeship || undefined,
              powiat: filters.powiat || undefined,
              profile: filters.profile || undefined,
              hide_red: filters.hideRed || undefined,
              bbox: bbox ?? undefined,
              grid_badge: filters.gridBadge || undefined,
              large_campus: filters.largeCampus || undefined,
              split_suggested: filters.splitSuggested || undefined,
              frozen_gmina: filters.frozenGmina || undefined,
              max_node_km: filters.maxNodeKm ?? undefined,
              limit: PAGE,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}
