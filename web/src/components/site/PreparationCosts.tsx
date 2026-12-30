import { useState } from "react";

import { Button } from "@/components/ui/button";
import { formatHa, formatMW, formatPln } from "@/lib/format";
import { amount, estimate, fields, keys, type Basis, type Draft } from "@/lib/preparation";

function Option({ site, draft, route }: { site: Basis; draft: Draft; route: "line" | "cable" }) {
  const result = estimate(site, draft, route);
  const partial = result.missing.length > 0;
  return (
    <div className="min-w-0 rounded-md border p-3 [overflow-wrap:anywhere]" data-testid={"preparation-" + route}>
      <h4 className="font-semibold">{route === "line" ? "Linia napowietrzna" : "Kabel aluminiowy"}</h4>
      <p className="text-xs text-muted-foreground">Szacunkowa stawka {formatPln(result.rate)}/km</p>
      {result.overflow ? (
        <p className="mt-2 text-bad">Kwota poza zakresem. Sprawdź wartości.</p>
      ) : (
        <>
          <dl className="mt-2 space-y-1 tabular-nums">
            <div className="flex flex-wrap justify-between gap-x-2 font-semibold">
              <dt>{partial ? "Suma częściowa" : "Suma szacunkowa"}</dt>
              <dd>{result.total === null ? "Brak kwot" : formatPln(result.total)}</dd>
            </div>
            {!partial && (
              <>
                <div className="flex flex-wrap justify-between gap-x-2"><dt>Za MW poboru</dt><dd>{result.perGrid === null ? "Sprawdź moc" : formatPln(result.perGrid)}</dd></div>
                <div className="flex flex-wrap justify-between gap-x-2"><dt>Za MW IT</dt><dd>{result.perIT === null ? "Sprawdź moc IT" : formatPln(result.perIT)}</dd></div>
              </>
            )}
          </dl>
          {partial && <p className="mt-2 text-xs text-muted-foreground">Do uzupełnienia ({result.missing.length})</p>}
        </>
      )}
    </div>
  );
}

export function PreparationCosts({ site }: { site: Basis }) {
  const [draft, setDraft] = useState<Draft>({});
  return (
    <section className="mt-6 rounded-md border bg-surface p-4 text-sm" aria-labelledby="preparation-title">
      <h3 id="preparation-title" className="text-base font-semibold">Koszt przygotowania terenu na MW</h3>
      <p className="mt-1">
        Zakup całego terenu ({formatHa(site.area_ha)}). Cel z karty to {formatMW(site.project_mw)} poboru i {formatMW(site.it_mw)} IT.
        Dostępność mocy wymaga potwierdzenia przez operatora.
      </p>
      <p className="mt-2 text-muted-foreground">
        Wpisz kwoty na tej samej podstawie podatkowej i długości tras uzgodnione z projektantem.
        Puste pole oznacza brak danych. Wpisz 0, jeśli koszt nie występuje.
      </p>
      <div className="my-3 grid gap-3 sm:grid-cols-2">
        {keys.map((key) => {
          const raw = draft[key] ?? "";
          const invalid = raw.trim() !== "" && amount(raw) === null;
          return (
            <label key={key} className="flex min-w-0 flex-col justify-end gap-1">
              {fields[key]}
              <input
                type="text"
                inputMode="decimal"
                aria-invalid={invalid}
                value={raw}
                onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
                className="h-9 w-full min-w-0 rounded-md border bg-surface px-2 text-right tabular-nums aria-invalid:border-bad"
              />
              {invalid && <span className="text-xs text-bad">Wpisz poprawną liczbę od zera.</span>}
            </label>
          );
        })}
      </div>
      <div className="grid gap-3 sm:grid-cols-2" aria-live="polite">
        <Option route="line" site={site} draft={draft} />
        <Option route="cable" site={site} draft={draft} />
      </div>
      <p className="mt-3 text-xs text-muted-foreground">
        Szacunek dla 110 kV. Uwzględnij opłatę za wniosek tylko raz w pozostałych kosztach.
        Pomiń zaliczkę, zabezpieczenie i budowę centrum. Koszt na MW pojawi się po uzupełnieniu wariantu.
        Założenia nie są zapisywane.
      </p>
      <Button type="button" className="mt-3" variant="outline" onClick={() => setDraft({})}>Wyczyść założenia</Button>
    </section>
  );
}
