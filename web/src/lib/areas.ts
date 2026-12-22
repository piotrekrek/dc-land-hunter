import { useQuery } from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";

/** Areas that hold at least one kept site, by name; the coverage endpoint already leaves the empty ones out. */
export function useAreas(level: "wojewodztwo" | "powiat") {
  const areas = useQuery({
    queryKey: ["site-areas", level],
    queryFn: () => unwrap(api.GET("/api/coverage", { params: { query: { level, item: "all" } } })),
    staleTime: 10 * 60_000,
  });
  return [...(areas.data?.areas ?? [])].sort((a, b) => a.name.localeCompare(b.name, "pl"));
}
