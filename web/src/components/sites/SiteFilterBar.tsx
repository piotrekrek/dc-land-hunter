import { useQuery } from "@tanstack/react-query";
import { SlidersHorizontal } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { api, unwrap } from "@/api/client";
import { cn } from "@/lib/utils";
import { formatNumber } from "@/lib/format";
import { Button } from "@/components/ui/button";
import { GRID_BADGE_OPTIONS, MW_OPTIONS, countActiveFilters, PROFILE_OPTIONS, SORT_OPTIONS, parseNodeKm, type SiteFilters } from "@/lib/sites";

interface Props {
  filters: SiteFilters;
  onChange: (next: SiteFilters) => void;
}

const selectClass = "h-9 w-full rounded-md border bg-surface px-2 text-sm";

/** Areas that hold at least one kept site, by name; the coverage endpoint already leaves the empty ones out. */
function useAreas(level: "wojewodztwo" | "powiat") {
  const areas = useQuery({
    queryKey: ["site-areas", level],
    queryFn: () => unwrap(api.GET("/api/coverage", { params: { query: { level, item: "all" } } })),
    staleTime: 10 * 60_000,
  });
  return [...(areas.data?.areas ?? [])].sort((a, b) => a.name.localeCompare(b.name, "pl"));
}

/**
 * Kilometres to the nearest PSE 220/400 kV node, typed with a Polish comma ("12,5"); empty switches the filter off.
 * The draft keeps what is typed ("12," on the way to "12,5") while the URL holds only valid values.
 */
function NodeKmInput({ value, onChange }: { value: number | null; onChange: (km: number | null) => void }) {
  const shown = value === null ? "" : formatNumber(value, 2);
  const [draft, setDraft] = useState(shown);
  useEffect(() => {
    setDraft((current) => (parseNodeKm(current) === value ? current : shown));
  }, [value, shown]);
  const invalid = draft.trim() !== "" && parseNodeKm(draft) === null;
  return (
    <label
      className="flex flex-col gap-1 text-xs text-muted-foreground"
      title="Dla projektów od ok. 200 MW ekspert radzi szukać 10–15 km od dużych stacji PSE"
    >
      Węzeł 220/400 kV PSE do (km)
      <input
        type="text"
        inputMode="decimal"
        placeholder="dowolnie"
        aria-invalid={invalid || undefined}
        className={cn(selectClass, invalid && "border-bad")}
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
          const km = parseNodeKm(e.target.value);
          if (km !== null || e.target.value.trim() === "") onChange(km);
        }}
      />
    </label>
  );
}

/**
 * Filters for the ranked list. Labels are Polish; the values are written to the URL by the parent.
 * The profile switch stays on screen; everything else sits behind "Filtry" so the list gets the room.
 */
export function SiteFilterBar({ filters, onChange }: Props) {
  const voivodeships = useAreas("wojewodztwo");
  const powiats = useAreas("powiat").filter((a) => !filters.voivodeship || a.teryt.startsWith(filters.voivodeship));
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const active = countActiveFilters(filters);
  return (
    <form className="flex flex-col gap-3" aria-label="Filtry lokalizacji" onSubmit={(e) => e.preventDefault()}>
      <div className="flex items-center gap-2">
        {/* Pressing the chosen profile again clears it: no profile chosen means "all". */}
        <span role="group" aria-label="Profil inwestora" className="inline-flex overflow-hidden rounded-md border">
          {PROFILE_OPTIONS.filter((o) => o.value !== "").map((o) => (
            <button
              key={o.value}
              type="button"
              aria-pressed={filters.profile === o.value}
              onClick={() =>
                filters.profile === o.value
                  ? onChange({ ...filters, profile: "", hideRed: false })
                  : onChange({ ...filters, profile: o.value })
              }
              className={cn(
                "h-8 px-3 text-sm text-foreground",
                filters.profile === o.value ? "bg-accent-soft font-medium text-accent-soft-foreground" : "bg-surface hover:bg-surface-2",
              )}
            >
              {o.label}
            </button>
          ))}
        </span>
        <Button type="button" variant="outline" size="sm" className="ml-auto" aria-expanded={open} aria-controls={panelId} onClick={() => setOpen(!open)}>
          <SlidersHorizontal /> Filtry
          {active > 0 && (
            <span aria-label={`aktywne: ${active}`} className="rounded-full bg-accent px-1.5 text-xs text-accent-foreground">
              {active}
            </span>
          )}
        </Button>
      </div>
      {filters.profile && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={filters.hideRed} onChange={(e) => onChange({ ...filters, hideRed: e.target.checked })} />
          Ukryj odrzucone
        </label>
      )}
      {open && (
        <div id={panelId} className="grid grid-cols-2 items-end gap-x-3 gap-y-3">
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Sortuj według
            <select className={selectClass} value={filters.sort} onChange={(e) => onChange({ ...filters, sort: e.target.value as SiteFilters["sort"] })}>
              {SORT_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Pojemność terenu od
            <select className={selectClass} value={filters.minMw} onChange={(e) => onChange({ ...filters, minMw: Number(e.target.value) })}>
              {MW_OPTIONS.map((mw) => (
                <option key={mw} value={mw}>
                  {mw === 0 ? "dowolna" : `${mw} MW`}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Województwo
            <select
              className={selectClass}
              value={filters.voivodeship}
              // Another voivodeship leaves the chosen powiat outside it, so the powiat goes back to "any".
              onChange={(e) => onChange({ ...filters, voivodeship: e.target.value, powiat: "" })}
            >
              <option value="">dowolne</option>
              {voivodeships.map((a) => (
                <option key={a.teryt} value={a.teryt}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Powiat
            <select className={selectClass} value={filters.powiat} onChange={(e) => onChange({ ...filters, powiat: e.target.value })}>
              <option value="">dowolny</option>
              {powiats.map((a) => (
                <option key={a.teryt} value={a.teryt}>
                  {a.name}
                </option>
              ))}
            </select>
          </label>
          <NodeKmInput value={filters.maxNodeKm} onChange={(km) => onChange({ ...filters, maxNodeKm: km })} />
          <label className="flex flex-col gap-1 text-xs text-muted-foreground">
            Dane o sieci
            <select
              className={selectClass}
              value={filters.gridBadge}
              onChange={(e) => onChange({ ...filters, gridBadge: e.target.value as SiteFilters["gridBadge"] })}
            >
              <option value="">dowolne</option>
              {GRID_BADGE_OPTIONS.map((badge) => (
                <option key={badge} value={badge}>
                  {badge}
                </option>
              ))}
            </select>
          </label>
          <label className="flex h-9 items-center gap-2 text-sm">
            <input type="checkbox" checked={filters.largeCampus} onChange={(e) => onChange({ ...filters, largeCampus: e.target.checked })} />
            Duży kampus
          </label>
          <label className="flex h-9 items-center gap-2 text-sm">
            <input type="checkbox" checked={filters.splitSuggested} onChange={(e) => onChange({ ...filters, splitSuggested: e.target.checked })} />
            Do podziału
          </label>
          <label className="flex h-9 items-center gap-2 text-sm" title="Brak MPZP w rejestrze, a gmina nie ma planu ogólnego">
            <input type="checkbox" checked={filters.frozenGmina} onChange={(e) => onChange({ ...filters, frozenGmina: e.target.checked })} />
            Gmina bez planu ogólnego
          </label>
          <label className="flex h-9 items-center gap-2 text-sm">
            <input type="checkbox" checked={filters.includeExcluded} onChange={(e) => onChange({ ...filters, includeExcluded: e.target.checked })} />
            Pokaż wykluczone
          </label>
        </div>
      )}
    </form>
  );
}
