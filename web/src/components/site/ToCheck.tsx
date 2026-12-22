import { CircleHelp, TriangleAlert } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { formatNumber } from "@/lib/format";
import type { CheckGroup } from "@/lib/toCheck";

const SHOWN = 4;

/** "Do sprawdzenia": one list of open questions, grouped by whom to ask. The first few show, the rest is a tap away. */
export function ToCheck({ groups }: { groups: CheckGroup[] }) {
  const [all, setAll] = useState(false);
  const total = groups.reduce((n, g) => n + g.entries.length, 0);
  if (total === 0) return <p className="text-sm text-muted-foreground">Mamy dane do każdego kryterium. Potwierdź je przed rozmową z właścicielem.</p>;
  // One hidden entry would cost the same line as the button that shows it.
  const limit = all || total <= SHOWN + 1 ? total : SHOWN;
  let left = limit;
  const shown = groups.flatMap((g) => {
    const entries = g.entries.slice(0, left);
    left -= entries.length;
    return entries.length > 0 ? [{ ...g, entries, size: g.entries.length }] : [];
  });
  return (
    <div data-testid="to-check">
      {shown.map((g) => {
        const Icon = g.id === "deciding" ? TriangleAlert : CircleHelp;
        return (
          <div key={g.id} className="mt-4 first:mt-0">
            <h3 className="text-sm font-semibold">
              {g.title} <span className="font-normal text-muted-foreground">({g.size})</span>
            </h3>
            <ul className="mt-1.5">
              {g.entries.map((e) => (
                <li key={e.key} className="grid grid-cols-[20px_minmax(0,1fr)_auto] gap-x-2.5 border-t py-2.5 text-sm">
                  <Icon className={g.id === "deciding" ? "mt-0.5 size-4 text-warn" : "mt-0.5 size-4 text-muted-foreground"} aria-hidden />
                  <div>
                    <p className="font-medium">{e.label}</p>
                    <p className="mt-0.5 text-muted-foreground">{e.who}</p>
                  </div>
                  {e.gain > 0 && <span className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">do +{formatNumber(e.gain, 1)} pkt</span>}
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      {(limit < total || all) && (
        <Button variant="link" size="sm" className="px-0 underline" onClick={() => setAll(!all)}>
          {all ? "Pokaż mniej" : `Pokaż pozostałe ${total - limit}`}
        </Button>
      )}
    </div>
  );
}
