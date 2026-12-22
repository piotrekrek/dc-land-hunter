# Design system

The brand and the visual rules of DC Land Hunter. Chosen by the owner on 22.12.2026: navy, grid blue and amber.
A browsable version with live samples: https://claude.ai/artifact/VTKLu3A19UacSyQAoGkQkw (private to the owner).
Terms are in `GLOSSARY.md`, the voice in `TONE_OF_VOICE.md`. Token values live only in `web/src/index.css`.

## Brand

- **Name:** DC Land Hunter, always in full and in this case. The team may say "Land Hunter" in speech, not in the UI.
- **Mark:** a PSE station (square), its range (ring) and a site found inside it (amber dot). It is the diagram of
  "Stacje PSE" in small. File: `web/public/favicon.svg`; logos with the name: `docs/design/logo/`.
- Keep a quarter of the mark's width clear around it, and never show it under 16 px. Do not recolour, rotate or outline it.
- The amber dot always means "a promising site". Do not use it as decoration.

## Colour

| Token | Meaning | Use |
|---|---|---|
| `rail`, `rail-2` | navy | the list on the left, the switch bar on a phone |
| `accent` | grid blue | links, the main button, PSE stations, the chosen tab in the top bar |
| `promising` | amber | promising sites on maps and diagrams, the bar under "rokujące" |
| `rail-count` | light amber | the same meaning on navy |
| `range`, `range-near` | mist | the 20 km and 10 km range |
| `ok` / `warn` / `bad` | verdicts | see below |

Rules:

1. **One meaning per colour.** Blue is something to click or a station. Amber is a promising site or a condition. Red is
   "odpada" or an error.
2. **Verdicts:** Warto `ok`, Warunkowo `warn`, Do weryfikacji **neutral grey**, Odpada `bad`. "Do weryfikacji" is a gap
   in the data, not a warning, so it is never amber.
3. **Never colour alone.** A verdict has a word, and an icon where there is room. On a map, squares are stations and
   circles are sites.
4. `promising` is for shapes. Amber text uses `warn`, which is readable on white.
5. New colours become a token with a light and a dark value. `web/src/lib/tokens.test.ts` checks 4.5:1 for the text pairs.
6. The hatches and layer colours of "Sprawdź działkę" (`paper`, `ink`, `layer-*`, `fill-*`) stay on that sheet.

## Type

IBM Plex Sans everywhere, IBM Plex Mono only for ids and commands, Plex Sans Condensed only on the drawing in "Sprawdź działkę".

| Role | Class |
|---|---|
| Name of the open site or station | `text-3xl font-semibold tracking-tight` |
| Page or list title, key figure | `text-2xl font-semibold tracking-tight` |
| Number in a row | `text-xl font-semibold tabular-nums` |
| Section heading | `text-base font-semibold` |
| Body, buttons, fields | `text-sm` |
| Second line in a list | `text-[13px]` |
| Source, date, legend | `text-xs` |

Nothing below 12 px. Weights: 400, 500, 600. No all caps.

## Layout

- **List, choice, picture.** From 1024 px: navy list on the left (300 px), the chosen item next to it, the map or photo
  on the right. The chosen row turns white and joins the content.
- **Phone:** one column. The list opens from a navy bar with "Zmień …", and the main action stays within thumb reach.
- Rows are separated by a line, not put into cards. A box is only for the one thing that decides (the decision box).
- Spacing in steps of 4 px. Radius: `rounded-md` for buttons, fields and badges, `rounded-lg` for boxes and photos, none
  for the list and rows. No shadow except over a map.
- Check every change from 320 to 1440 px, in the light and the dark theme.

## Components

| Component | Where | Rule |
|---|---|---|
| Button | `components/ui/button.tsx` | one `default` button per view, the rest `outline`; the label is a verb |
| Badge | `components/ui/badge.tsx` | verdicts and states, at most two in a row |
| List on the left | `StationRail` in `pages/StacjePage.tsx`, the site card and the map | name, one grey line, one number |
| Count tabs | `pages/StacjePage.tsx` | number over word: rokujące, do weryfikacji, odpada, in this order |
| Range diagram | `components/stations/StationDiagram.tsx` | north up, circle area follows the hectares |
| Marks ✓ ≈ ? ✕ | `components/site/Mark.tsx` | checked, estimate, no data, condition not met |
| Empty state | `components/EmptyState.tsx` | what happened and the next step |

Icons: Lucide, 16 px in text and buttons, 20 px alone, with `aria-label` when there is no text.

## Known differences

- The site card shows "Do weryfikacji" in amber, and some screens still say "Wynik" for "punktacja".
- Map colours are written out in `components/map/layers.ts`, because MapLibre does not read CSS variables.
