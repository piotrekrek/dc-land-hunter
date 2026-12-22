import { useState } from "react";

import { Sheet } from "@/components/check/Sheet";
import type { SiteDetail } from "@/lib/sites";
import { cn } from "@/lib/utils";

const SCALE_M = [20, 50, 100, 200, 500, 1000];

const outline = (rings: number[][][]) => rings.map((ring) => `M${ring.map(([x, y]) => `${x} ${-y!}`).join("L")}Z`).join("");

/**
 * The aerial photo of the site, on from the start: whether the land is built up is the first question, and the photo
 * answers it. Only the outline is drawn over it. "Rysunek" is the plain outline, for when the Geoportal does not answer.
 */
export function SitePhoto({ map, photoUrl }: { map: SiteDetail["map"]; photoUrl: string }) {
  const [view, setView] = useState<"photo" | "drawing">("photo");
  const [photo, setPhoto] = useState<"loading" | "shown" | "failed">("loading");
  const [x0, y0, x1, y1] = map.bbox_m as [number, number, number, number];
  const width = x1 - x0;
  const height = y1 - y0;
  const parcel = outline(map.parcel);
  const scale = [...SCALE_M].reverse().find((m) => m <= width / 4) ?? SCALE_M[0]!;
  const unit = Math.min(width, height) / 40;

  return (
    <div>
      <div className="relative">
        {view === "photo" && photo !== "failed" ? (
          <svg
            viewBox={`${x0} ${-y1} ${width} ${height}`}
            role="img"
            aria-label="Zdjęcie lotnicze z obrysem działki"
            className="block max-h-[70dvh] w-full rounded-md bg-surface-2"
          >
            <image
              href={photoUrl}
              x={x0}
              y={-y1}
              width={width}
              height={height}
              preserveAspectRatio="none"
              onLoad={() => setPhoto("shown")}
              onError={() => setPhoto("failed")}
            />
            {photo === "shown" && (
              // Everything but the site is dimmed: the box minus the outline.
              <path d={`M${x0} ${-y1}h${width}v${height}h${-width}Z${parcel}`} fill="black" fillOpacity="0.32" fillRule="evenodd" />
            )}
            <path d={parcel} fill="none" stroke={photo === "shown" ? "white" : "var(--ink)"} strokeWidth="2.5" vectorEffect="non-scaling-stroke" data-layer="parcel" />
            {photo === "shown" && (
              <g transform={`translate(${x1 - scale - unit * 2} ${-y0 - unit * 2})`} stroke="white" aria-hidden>
                <path d={`M0 0H${scale}M0 ${-unit * 0.5}V${unit * 0.5}M${scale} ${-unit * 0.5}V${unit * 0.5}`} strokeWidth="2" vectorEffect="non-scaling-stroke" />
                <text x={scale / 2} y={-unit} textAnchor="middle" fill="white" stroke="none" fontSize={unit * 1.5} fontWeight="500">
                  {scale >= 1000 ? `${scale / 1000} km` : `${scale} m`}
                </text>
              </g>
            )}
          </svg>
        ) : (
          <Sheet sheet={{ ...map, layers: [] }} />
        )}
        <div role="group" aria-label="Widok terenu" className="absolute left-3 top-3 flex rounded-md bg-surface p-0.5 shadow-sm">
          {(
            [
              ["photo", "Zdjęcie"],
              ["drawing", "Rysunek"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={view === value}
              onClick={() => {
                setView(value);
                if (value === "photo" && photo === "failed") setPhoto("loading");
              }}
              className={cn("rounded px-2.5 py-1 text-[13px]", view === value ? "bg-accent-soft font-medium text-accent-soft-foreground" : "text-muted-foreground hover:text-foreground")}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {view === "photo" && photo === "loading" && (
        <p role="status" className="mt-2 text-xs text-muted-foreground">
          Wczytuję zdjęcie lotnicze…
        </p>
      )}
      {view === "photo" && photo === "failed" && (
        <p role="alert" className="mt-2 text-xs text-bad">
          Nie udało się pobrać zdjęcia z Geoportalu. Kliknij „Zdjęcie”, żeby spróbować ponownie.
        </p>
      )}
      {view === "photo" && photo === "shown" && <p className="mt-2 text-xs text-muted-foreground">Ortofotomapa: Geoportal, GUGiK</p>}
    </div>
  );
}
