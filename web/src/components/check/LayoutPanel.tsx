import { useState } from "react";

import type { ResolveOut } from "@/api/client";
import { formatDate, formatHa, formatNumber } from "@/lib/format";

const path = (ring: number[][]) => "M" + ring.map(([x, y]) => x + " " + y).join("L") + "Z";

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
        {Object.entries(outlines).map(([id,rings]) => (
          <path key={id} d={rings.map(path).join(" ")} fillRule="evenodd" vectorEffect="non-scaling-stroke"
            fill={selected ? (selected.has(id) ? "var(--accent)" : "none")
              : risks.some((r) => r.parcel_id === id) ? "var(--bad)" : "var(--accent-soft)"}
            strokeDasharray={selected && !selected.has(id) ? "4 4" : undefined}
            fillOpacity="0.35" stroke="var(--ink)">
            <title>{id}</title>
          </path>
        ))}
        {footprint && <path d={path(footprint)} fill="var(--accent)" fillOpacity="0.4" stroke="var(--ink)" strokeWidth="2" vectorEffect="non-scaling-stroke" />}
      </svg>
      <p>{largest < minimum ? "Brakuje wymaganej powierzchni w jednym kawałku. Nie badano wariantów zakupu." :
        footprint ? "Obrys pokazuje przykładowe położenie prostokąta." : "W sprawdzonych położeniach nie znaleziono miejsca na prostokąt. Inny układ może się zmieścić."}</p>
      {purchase && (
        <div className="mt-3 space-y-1 border-t pt-2">
          <h4 className="font-medium">Zakup dla pokazanego obrysu · {purchase.parcel_ids.length} z {Object.keys(outlines).length} działek</h4>
          <p>Powierzchnia zakupu {formatNumber(purchase.area_ha, 3)} ha, w tym {formatNumber(purchase.contiguous_ha, 3)} ha w części z obrysem.
            {" "}Poza zakupem {formatNumber(purchase.omitted_ha, 3)} ha.</p>
          <p className="text-muted-foreground">{purchase.method === "exhaustive"
            ? "Najmniej działek dla tego położenia. Przy remisie wybieramy mniejszą powierzchnię."
            : "Wariant przybliżony. Mniejszy zestaw może być możliwy."}
            {" "}Sprawdź dojazd i przebieg przyłączy. Wariant nie uwzględnia cen.</p>
          {selected && <p role="status">Wybrane działki mają kolorowe tło. Przerywana granica oznacza działki poza zakupem.</p>}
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
                : "Areał wystarcza, ale nie znaleziono już miejsca na prostokąt."}
            </li>)}
          </ul> : <p>{footprint ? "Po usunięciu każdej działki z osobna pozostaje wymagany areał i miejsce na prostokąt." : "Po usunięciu każdej działki z osobna pozostaje wymagany areał."}</p>}
        </div>
      )}
      <p className="mt-3 text-xs text-muted-foreground">Szacunek na podstawie granic z ULDK, pobranych {formatDate(layout.as_of)}. Bez odstępów, zabudowy, planu, dojazdu i ograniczeń terenu. Wynik nie potwierdza możliwości budowy ani liczby właścicieli.</p>
    </section>
  );
}
