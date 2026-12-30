import { useState } from "react";

import type { ResolveOut } from "@/api/client";
import { formatDate, formatHa, formatNumber } from "@/lib/format";

const path = (ring: number[][]) => "M" + ring.map(([x, y]) => x + " " + y).join("L") + "Z";

const styles = {
  below_minimum: { fill: "var(--bad)" },
  no_fit_found: { fill: "var(--warn)", strokeDasharray: "2 2" },
  neutral: { fill: "var(--accent-soft)" },
  selected: { fill: "var(--accent)" },
  omitted: { fill: "none", strokeDasharray: "4 4" },
  footprint: { fill: "var(--accent)", fillOpacity: 0.4, strokeWidth: 2 },
};

type Mark = keyof typeof styles;

function LegendItem({ mark, label }: { mark: Mark; label: string }) {
  return (
    <li className="flex items-start gap-2">
      <svg width="24" height="20" className="shrink-0" aria-hidden="true">
        <rect x="2" y="4" width="20" height="12" stroke="var(--ink)" fillOpacity="0.35" {...styles[mark]} />
      </svg>
      {label}
    </li>
  );
}

export function LayoutPanel({ layout }: { layout: ResolveOut["layout"] }) {
  const [showPurchase, setShowPurchase] = useState(false);
  if (!layout) return <p className="mt-3 text-sm text-muted-foreground">Brak symulacji dla tego zestawu. Sprawdź kompletność i granice działek.</p>;
  const { outlines, footprint, losses, minimum_ha: minimum, largest_ha: largest } = layout;
  const purchase = footprint && Object.keys(outlines).length > 1 ? layout.purchase : null;
  const selected = showPurchase && purchase ? new Set(purchase.parcel_ids) : null;
  const points = Object.values(outlines).flat(2);
  const xs = points.map(([x]) => x!);
  const ys = points.map(([, y]) => y!);
  const x = Math.min(...xs);
  const y = Math.min(...ys);
  const w = Math.max(...xs) - x;
  const h = Math.max(...ys) - y;
  const pad = Math.max(w, h) * 0.05;
  const risks = losses.filter((loss) => loss.effect !== "retained");
  const effects = new Map(risks.map((r) => [r.parcel_id, r.effect]));
  const parcels = Object.entries(outlines).map(([id, rings]) => {
    const effect = effects.get(id);
    const mark: Mark = selected ? (selected.has(id) ? "selected" : "omitted")
      : effect === "below_minimum" || effect === "no_fit_found" ? effect : "neutral";
    return { id, rings, mark };
  });
  const visible = new Set(parcels.map(({ mark }) => mark));
  const size = formatNumber(layout.width_m) + " × " + formatNumber(layout.depth_m) + " m";
  return (
    <section className="mt-4 border p-4 text-sm" aria-label="Symulacja zabudowy">
      <h3 className="font-semibold">Symulacja zabudowy · {size}</h3>
      <p className="mt-1">Największa spójna część ma {formatNumber(largest, 3)} ha. Próg dla standardowego terenu wynosi {formatHa(minimum)}.</p>
      {purchase && (
        <button type="button" aria-pressed={Boolean(selected)} onClick={() => setShowPurchase(!showPurchase)}
          className="mt-3 rounded border border-ink px-3 py-2 text-sm font-medium hover:bg-surface-2">
          {selected ? "Pokaż ryzyka pominięcia działek" : "Pokaż wariant zakupu na rysunku"}
        </button>
      )}
      <svg viewBox={[x-pad,y-pad,w+2*pad,h+2*pad].join(" ")} className="my-3 h-56 w-full bg-paper" role="img" aria-label={selected ? "Wariant zakupu z zaznaczoną powierzchnią i obrysem" : "Granice działek i wynik próby dopasowania prostokąta"}>
        {parcels.map(({ id, rings, mark }) => (
          <path key={id} d={rings.map(path).join(" ")} fillRule="evenodd" vectorEffect="non-scaling-stroke"
            {...styles[mark]}
            fillOpacity="0.35" stroke="var(--ink)">
            <title>{id}</title>
          </path>
        ))}
        {footprint && <path d={path(footprint)} {...styles.footprint} stroke="var(--ink)" vectorEffect="non-scaling-stroke" />}
      </svg>
      <ul className="space-y-1 text-sm" aria-label="Legenda rysunku" aria-live="polite">
        {footprint && <LegendItem mark="footprint" label={`Przykładowe położenie prostokąta · ${size}`} />}
        {visible.has("below_minimum") && <LegendItem mark="below_minimum" label={`Bez tej działki największa spójna część ma mniej niż ${formatHa(minimum)}.`} />}
        {visible.has("no_fit_found") && <LegendItem mark="no_fit_found" label="Bez tej działki powierzchnia wystarcza, ale nie znaleziono miejsca na prostokąt." />}
        {visible.has("neutral") && <LegendItem mark="neutral" label={risks.length ? "Pozostałe działki" : "Granice działek"} />}
        {visible.has("selected") && <LegendItem mark="selected" label="Działki w wariancie zakupu" />}
        {visible.has("omitted") && <LegendItem mark="omitted" label="Działki poza zakupem" />}
      </ul>
      {!footprint && <p className="mt-2">{largest < minimum ? "Brakuje wymaganej powierzchni w jednym kawałku. Nie badano wariantów zakupu." :
        "W sprawdzonych położeniach nie znaleziono miejsca na prostokąt. Inny układ może się zmieścić."}</p>}
      {purchase && (
        <div className="mt-3 space-y-1 border-t pt-2">
          <h4 className="font-medium">Zakup dla pokazanego obrysu · {purchase.parcel_ids.length} z {Object.keys(outlines).length} działek</h4>
          <p>Powierzchnia zakupu {formatNumber(purchase.area_ha, 3)} ha, w tym {formatNumber(purchase.contiguous_ha, 3)} ha w części z obrysem.
            {" "}Poza zakupem {formatNumber(purchase.omitted_ha, 3)} ha.</p>
          <p className="text-muted-foreground">{purchase.method === "exhaustive"
            ? "Najmniej działek dla tego położenia. Przy remisie wybieramy mniejszą powierzchnię."
            : "Wariant przybliżony. Mniejszy zestaw może być możliwy."}
            {" "}Sprawdź dojazd i przebieg przyłączy. Wariant nie uwzględnia cen.</p>
          <details>
            <summary className="cursor-pointer py-1 font-medium">Numery działek w wariancie zakupu</summary>
            <ul>{purchase.parcel_ids.map((id) => <li className="break-all font-cond" key={id}>{id}</li>)}</ul>
          </details>
        </div>
      )}
      {losses.length > 0 && (
        <div className="mt-3 border-t pt-2">
          <h4 className="font-medium">Co się zmieni bez jednej działki?</h4>
          {risks.length ? <ul className="mt-1 space-y-1">
            {risks.map((r) => <li key={r.parcel_id}>
              <strong className="break-all">{r.parcel_id}</strong>{" · "}{r.effect === "below_minimum"
                ? "Poniżej progu. Największa część po usunięciu ma " + formatNumber(r.remaining_ha, 3) + " ha."
                : `Areał wystarcza (${formatNumber(r.remaining_ha, 3)} ha), ale w sprawdzonych położeniach nie znaleziono miejsca na prostokąt.`}
            </li>)}
          </ul> : <p>{footprint ? "Po usunięciu każdej działki z osobna pozostaje wymagany areał i miejsce na prostokąt." : "Po usunięciu każdej działki z osobna pozostaje wymagany areał."}</p>}
        </div>
      )}
      <p className="mt-3 text-xs text-muted-foreground">Szacunek na podstawie granic z ULDK, pobranych {formatDate(layout.as_of)}. Bez odstępów, zabudowy, planu, dojazdu i ograniczeń terenu. Wynik nie potwierdza możliwości budowy ani liczby właścicieli.</p>
    </section>
  );
}
