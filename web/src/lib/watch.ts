import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";

/** Turns "Obserwuj" on or off for a site, whichever it is not now. */
export function useWatch(site_id: string, watched: boolean) {
  const client = useQueryClient();
  const path = { params: { path: { site_id } } };
  return useMutation({
    mutationFn: () => unwrap(watched ? api.DELETE("/api/sites/{site_id}/watch", path) : api.PUT("/api/sites/{site_id}/watch", path)),
    onSuccess: () => client.invalidateQueries({ queryKey: ["site", site_id] }),
  });
}
