import { SITE_GROUPS, type SiteGroup } from "@/lib/sites";

import { LINE_BANDS, SITE_COLORS } from "./layers";

/** What is on the map right now: the sites of the picked verdict and the line voltages. */
export function MapLegend({ group }: { group: SiteGroup }) {
  return (
    <ul aria-label="Legenda" className="absolute bottom-9 right-3 hidden flex-col gap-1 rounded-md border bg-surface px-3 py-2 text-xs shadow-sm xl:flex">
      <li className="flex items-center gap-2">
        <span aria-hidden className="mx-1 size-3 rounded-full" style={{ background: SITE_COLORS[group] }} />
        Działki: {SITE_GROUPS.find((g) => g.value === group)?.label}. Koło z liczbą to wiele działek.
      </li>
      <li className="flex items-center gap-3">
        {LINE_BANDS.map((band) => (
          <span key={band.id} className="flex items-center gap-2">
            <span aria-hidden className="h-0.5 w-5 rounded" style={{ background: band.color }} />
            {band.label}
          </span>
        ))}
      </li>
    </ul>
  );
}
