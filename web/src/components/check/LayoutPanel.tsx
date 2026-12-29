import type { ResolveOut } from "@/api/client";
import { formatDate, formatHa, formatNumber } from "@/lib/format";

const path = (ring: number[][]) => "M" + ring.map(([x, y]) => x + " " + y).join("L") + "Z";

export function LayoutPanel({ layout }: { layout: ResolveOut["layout"] }) {
  if (!layout) return <p className="mt-3 text-sm text-muted-foreground">Brak symulacji dla tego zestawu. Sprawdź kompletność i granice działek.</p>;
  const { outlines, footprint, losses, minimum_ha: minimum, largest_ha: largest } = layout;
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
      <svg viewBox={[x-pad,y-pad,w+2*pad,h+2*pad].join(" ")} className="my-3 h-56 w-full bg-paper" role="img" aria-label="Granice działek i wynik próby dopasowania prostokąta">
        {Object.entries(outlines).map(([id,rings]) => (
          <path key={id} d={rings.map(path).join(" ")} fillRule="evenodd" vectorEffect="non-scaling-stroke"
            fill={risks.some((r) => r.parcel_id === id) ? "var(--bad)" : "var(--accent-soft)"} fillOpacity="0.35" stroke="var(--ink)">
            <title>{id}</title>
          </path>
        ))}
        {footprint && <path d={path(footprint)} fill="var(--accent)" fillOpacity="0.4" stroke="var(--ink)" strokeWidth="2" vectorEffect="non-scaling-stroke" />}
      </svg>
      <p>{largest < minimum ? "Brakuje wymaganej powierzchni w jednym kawałku. Nie badano wariantów zakupu." :
        footprint ? "Obrys pokazuje przykładowe położenie prostokąta." : "W sprawdzonych położeniach nie znaleziono miejsca na prostokąt. Inny układ może się zmieścić."}</p>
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
