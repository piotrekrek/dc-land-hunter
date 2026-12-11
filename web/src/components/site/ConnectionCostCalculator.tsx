import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import {
  connectionCost,
  DEFAULT_CONNECTION_RULES,
  DEFAULT_CONNECTION_TIMING,
  LINE_TARGETS,
  lineBuild,
} from "@/lib/connectionCost";
import { formatKm, formatNumber, formatPln } from "@/lib/format";
import type { SiteDetail } from "@/lib/sites";

/** What securing a connection ties up, for the site's estimated power or any other value the user types. */
export function ConnectionCostCalculator({
  estimatedMw,
  features = {},
}: {
  estimatedMw: number;
  features?: SiteDetail["features"];
}) {
  const [mw, setMw] = useState(String(Math.round(estimatedMw)));
  const value = Number(mw.replace(",", "."));
  const cost = connectionCost(value);
  const line = lineBuild(features);
  const timing = DEFAULT_CONNECTION_TIMING;
  return (
    <section className="mt-6 rounded-md border bg-surface p-4" aria-labelledby="calc-title" data-testid="cost-calculator">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="calc-title" className="text-base font-semibold">
          Koszt przyłączenia
        </h2>
        <Badge variant="warn">wymaga weryfikacji prawnej</Badge>
      </div>
      <p className="mt-1 text-sm text-muted-foreground">
        Wg zmian w Prawie energetycznym z 30.04.2026. Moc domyślnie z szacunku dla tej lokalizacji; możesz ją zmienić.
      </p>
      <label className="mt-3 flex items-center gap-2 text-sm">
        Moc przyłączeniowa
        <input
          type="text"
          inputMode="decimal"
          value={mw}
          onChange={(e) => setMw(e.target.value)}
          className="h-9 w-24 rounded-md border bg-surface px-2 text-right tabular-nums"
        />
        MW
      </label>
      <dl className="mt-3 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm tabular-nums">
        <dt>Opłata za wniosek (wydana)</dt>
        <dd className="text-right">{formatPln(cost.fee)}</dd>
        <dt>Zaliczka na przyłączenie (zamrożona)</dt>
        <dd className="text-right">{formatPln(cost.advance)}</dd>
        <dt>Zabezpieczenie (zamrożone)</dt>
        <dd className="text-right">{formatPln(cost.security)}</dd>
        <dt className="border-t pt-1 font-semibold">Zamrożone razem</dt>
        <dd className="border-t pt-1 text-right font-semibold" data-testid="frozen-total">
          {formatPln(cost.frozen)}
        </dd>
      </dl>
      <div className="mt-4 border-t pt-3" data-testid="line-build">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold">Budowa linii</h3>
          <Badge variant="warn">orientacyjnie</Badge>
        </div>
        {line ? (
          <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm tabular-nums">
            <dt>
              {formatKm(line.km)} do {LINE_TARGETS[line.target]} × {formatPln(DEFAULT_CONNECTION_RULES.linePlnPerKm)}/km
              (linia napowietrzna) do {formatPln(DEFAULT_CONNECTION_RULES.cablePlnPerKm)}/km (kabel aluminiowy)
            </dt>
            <dd className="text-right font-semibold" data-testid="line-build-pln">
              ok. {formatNumber(line.pln, 0)}–{formatPln(line.plnCable)}
            </dd>
          </dl>
        ) : (
          <p className="mt-2 text-sm text-muted-foreground">Brak danych o odległości do linii 110 kV i GPZ operatora.</p>
        )}
        <p className="mt-2 text-xs text-muted-foreground">
          Odległość w linii prostej: rzeczywista trasa jest dłuższa, więc koszt jest zaniżony. Wg eksperta: 20 km linii
          110 kV dwutorowej ok. 80 mln zł, z drugim GPZ ok. 100 mln zł; transformator 400/110 kV 380 MVA kosztował 24 mln
          zł, a czas dostawy to 1,5–2 roku.
        </p>
        <p className="mt-1 text-xs text-muted-foreground" data-testid="cable-note">
          Kabel jest formalnie łatwiejszy niż linia napowietrzna: to inwestycja celu publicznego bez decyzji
          środowiskowej (słupy jej wymagają). Kabel miedziany kosztuje ok. 4× więcej niż aluminiowy.
        </p>
      </div>
      <div className="mt-4 border-t pt-3" data-testid="timing">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold">Harmonogram</h3>
          <Badge variant="warn">orientacyjnie, wymaga weryfikacji</Badge>
        </div>
        <dl className="mt-2 grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm tabular-nums">
          <dt>Warunki przyłączenia (WN)</dt>
          <dd className="text-right" data-testid="timing-conditions">
            ok. {formatNumber(timing.conditionsDays, 0)} dni
          </dd>
          <dt>Projekt i pozwolenia (równolegle ze sprzętem)</dt>
          <dd className="text-right" data-testid="timing-design">
            ok. {formatNumber(timing.designPermitsMonths, 0)} mies.
          </dd>
          <dt>Dostawa: transformator</dt>
          <dd className="text-right" data-testid="timing-transformer">
            ok. {formatNumber(timing.transformerLeadMonths, 0)} mies.
          </dd>
          <dt>Dostawa: kabel</dt>
          <dd className="text-right" data-testid="timing-cable">
            ok. {formatNumber(timing.cableLeadMonths, 0)} mies.
          </dd>
          <dt>Dostawa: rozdzielnica</dt>
          <dd className="text-right" data-testid="timing-switchgear">
            ok. {formatNumber(timing.switchgearLeadMonths, 0)} mies.
          </dd>
          <dt>Zmiana MPZP (jeśli potrzebna)</dt>
          <dd className="text-right" data-testid="timing-mpzp">
            do {formatNumber(timing.mpzpChangeMonthsMax, 0)} mies.
          </dd>
          <dt>Budowa przyłącza</dt>
          <dd className="text-right" data-testid="timing-build">
            {formatNumber(timing.buildMonthsMin, 0)}–{formatNumber(timing.buildMonthsMax, 0)} mies.
          </dd>
        </dl>
        <p className="mt-2 text-xs text-muted-foreground">
          Projekt i pozwolenia idą równolegle z zamówieniem sprzętu; ścieżką krytyczną jest zwykle transformator (ok.{" "}
          {formatNumber(timing.transformerLeadMonths, 0)} mies.), więc od warunków do zasilania mija zwykle ponad 2 lata.
          Zmiana MPZP dodaje do 3 lat. Terminy są takie same dla sieci 110 kV (OSD) i 220/400 kV (PSE); dłuższa trasa
          dodaje kilka miesięcy. To nie jest termin przyłączenia.
        </p>
      </div>
      <p className="mt-3 text-xs text-muted-foreground">
        Warunki przyłączenia obowiązują 12 miesięcy. Przeniesienie warunków na kupującego jest prawnie sporne (wyrok Sądu
        Apelacyjnego z 2013 r. uznał je za prawa publiczne, których nie można przenieść). W praktyce teren trzyma się w
        spółce celowej (SPV) i sprzedaje jej udziały. To tylko uwaga, nie porada prawna.
      </p>
    </section>
  );
}
