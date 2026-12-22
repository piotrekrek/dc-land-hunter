import { SlidersHorizontal, X } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { useAreas } from "@/lib/areas";
import { cn } from "@/lib/utils";
import { formatNumber } from "@/lib/format";
import { Button } from "@/components/ui/button";
import {
  GRID_BADGE_OPTIONS,
  MW_OPTIONS,
  PROFILE_OPTIONS,
  SITE_GROUPS,
  SORT_OPTIONS,
  clearFilters,
  countActiveFilters,
  parseNodeKm,
  resultCount,
  type SiteFilters,
  type SiteGroup,
  type SiteGroups,
} from "@/lib/sites";

interface Props {
  filters: SiteFilters;
  /** How many sites match; undefined while the list loads. */
  total?: number;
  onChange: (next: SiteFilters) => void;
}

interface BarProps extends Pick<Props, "filters" | "onChange"> {
  /** How many sites match in each verdict group; undefined while the list loads. */
  counts?: SiteGroups;
}

const selectClass = "h-11 w-full rounded-md border bg-surface px-2 text-sm lg:h-9";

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

const checkClass = "flex min-h-11 items-center gap-2 text-sm lg:min-h-9";

/** Below Tailwind's `lg` the list is the whole screen, so the filters open as a full-screen sheet. */
const PHONE = "(max-width: 1023.98px)";

interface PanelProps extends Props {
  id: string;
  onClose: () => void;
}

/** Every filter behind the "Filtry" button: a sheet over the screen on a phone, a part of the list column on a desktop. */
function FilterPanel({ id, filters, total, onChange, onClose }: PanelProps) {
  const voivodeships = useAreas("wojewodztwo");
  const powiats = useAreas("powiat").filter((a) => !filters.voivodeship || a.teryt.startsWith(filters.voivodeship));
  const ref = useRef<HTMLDialogElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  // A modal <dialog> on a phone (focus stays inside, Escape closes it), a plain open one on a desktop.
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog || dialog.open) return;
    const phone = globalThis.matchMedia?.(PHONE);
    if (phone?.matches) dialog.showModal();
    else dialog.open = true;
    // Turning a tablet crosses the breakpoint: close, because a modal cannot become a part of the column.
    const close = () => onCloseRef.current();
    phone?.addEventListener("change", close);
    return () => phone?.removeEventListener("change", close);
  }, []);

  return (
    <dialog
      ref={ref}
      id={id}
      aria-label="Filtry"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      className={cn(
        "m-0 h-dvh max-h-none w-full max-w-none flex-col bg-surface text-foreground open:flex",
        "lg:static lg:h-auto lg:border-t",
      )}
    >
      <div className="flex h-14 shrink-0 items-center justify-between border-b pl-4 pr-2 lg:hidden">
        <h2 className="text-lg font-semibold">Filtry</h2>
        <Button type="button" variant="ghost" size="icon" className="size-11" aria-label="Zamknij filtry" onClick={onClose}>
          <X />
        </Button>
      </div>
      <div className="grid min-h-0 flex-1 auto-rows-min grid-cols-2 items-end gap-3 overflow-y-auto p-4 lg:p-3">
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
        <div className="col-span-2">
          <NodeKmInput value={filters.maxNodeKm} onChange={(km) => onChange({ ...filters, maxNodeKm: km })} />
        </div>
        <div className="col-span-2 grid grid-cols-1 lg:grid-cols-2 lg:gap-x-3">
          <label className={checkClass}>
            <input type="checkbox" checked={filters.largeCampus} onChange={(e) => onChange({ ...filters, largeCampus: e.target.checked })} />
            Duży kampus
          </label>
          <label className={checkClass}>
            <input type="checkbox" checked={filters.splitSuggested} onChange={(e) => onChange({ ...filters, splitSuggested: e.target.checked })} />
            Do podziału
          </label>
          <label className={checkClass} title="Brak MPZP w rejestrze, a gmina nie ma planu ogólnego">
            <input type="checkbox" checked={filters.frozenGmina} onChange={(e) => onChange({ ...filters, frozenGmina: e.target.checked })} />
            Gmina bez planu ogólnego
          </label>
          <label className={checkClass}>
            <input type="checkbox" checked={filters.includeExcluded} onChange={(e) => onChange({ ...filters, includeExcluded: e.target.checked })} />
            Pokaż wykluczone
          </label>
        </div>
      </div>
      <div className="flex shrink-0 gap-3 border-t p-4 lg:hidden">
        <Button type="button" variant="outline" className="h-11" onClick={() => onChange(clearFilters(filters))}>
          Wyczyść
        </Button>
        <Button type="button" className="h-11 flex-1" onClick={onClose}>
          {total === undefined ? "Pokaż wyniki" : `Pokaż ${resultCount(total)}`}
        </Button>
      </div>
    </dialog>
  );
}

const COUNT_TONE: Record<SiteGroup, string> = { promising: "text-rail-count", manual: "text-rail-foreground", red: "text-rail-muted" };
const BAR_TONE: Record<SiteGroup, string> = { promising: "bg-rail-count", manual: "bg-rail-foreground", red: "bg-bad" };

/** How many sites each verdict has under the current filters; the picked one is what the list and the map show. */
function VerdictTabs({ group, counts, onPick }: { group: SiteGroup; counts?: SiteGroups; onPick: (group: SiteGroup) => void }) {
  return (
    <div role="group" aria-label="Ocena" className="flex border-b border-rail-muted/30 px-5 pt-2">
      {SITE_GROUPS.map((g) => (
        <button
          key={g.value}
          type="button"
          aria-pressed={g.value === group}
          onClick={() => onPick(g.value)}
          className="relative flex-auto py-2 pr-2 text-left hover:bg-rail-2 focus-visible:-outline-offset-2"
        >
          <span className={cn("block text-xl font-semibold tabular-nums", COUNT_TONE[g.value])}>{counts ? formatNumber(counts[g.value], 0) : "…"}</span>
          <span className={cn("block text-[13px]", g.value === group ? "font-medium" : "text-rail-muted")}>{g.label}</span>
          {g.value === group && <span className={cn("absolute inset-x-0 -bottom-px h-[3px]", BAR_TONE[g.value])} aria-hidden />}
        </button>
      ))}
    </div>
  );
}

/**
 * The profile tabs in a row of their own, the verdict tabs, then "Filtry" and the sort order. Labels are Polish; the values are
 * written to the URL by the parent. The profile says for whom the sites are judged, the filters narrow the list.
 */
export function SiteFilterBar({ filters, counts, onChange }: BarProps) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const active = countActiveFilters(filters);
  const close = () => {
    // The page behind a modal cannot take the focus, so the sheet has to be gone first.
    flushSync(() => setOpen(false));
    buttonRef.current?.focus();
  };
  return (
    <form aria-label="Filtry lokalizacji" onSubmit={(e) => e.preventDefault()}>
      <div role="group" aria-label="Profil inwestora" className="flex border-b border-rail-muted/30 px-2 sm:px-3">
        {PROFILE_OPTIONS.map((o) => (
          <button
            key={o.value}
            type="button"
            title={o.title}
            aria-pressed={filters.profile === o.value}
            onClick={() => onChange({ ...filters, profile: o.value })}
            className={cn(
              "-mb-px h-11 flex-auto whitespace-nowrap border-b-2 px-1 text-sm focus-visible:-outline-offset-2",
              filters.profile === o.value
                ? "border-rail-count font-semibold text-rail-foreground"
                : "border-transparent text-rail-muted hover:text-rail-foreground",
            )}
          >
            {o.label}
          </button>
        ))}
      </div>
      <VerdictTabs group={filters.group} counts={counts} onPick={(group) => onChange({ ...filters, group })} />
      <div className="flex items-center justify-between gap-3 px-5 pt-3">
        <Button
          ref={buttonRef}
          type="button"
          variant="ghost"
          className="border border-rail-muted/40 px-3 hover:bg-rail-2"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen(!open)}
        >
          <SlidersHorizontal /> Filtry
          {active > 0 && (
            <span aria-label={`aktywne: ${active}`} className="rounded-full bg-rail-count px-1.5 text-xs text-rail">
              {active}
            </span>
          )}
        </Button>
        <label className="flex min-w-0 items-center gap-1 text-sm text-rail-muted">
          Sortuj:
          <select
            className="h-9 min-w-0 rounded-md bg-rail text-sm font-medium text-rail-foreground"
            value={filters.sort}
            onChange={(e) => onChange({ ...filters, sort: e.target.value as SiteFilters["sort"] })}
          >
            {SORT_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {open && (
        <div className="lg:pt-3">
          <FilterPanel id={panelId} filters={filters} total={counts?.[filters.group]} onChange={onChange} onClose={close} />
        </div>
      )}
    </form>
  );
}
