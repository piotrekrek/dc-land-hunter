# AGENTS.md: web app

Adds to the root `AGENTS.md` for changes under `web/`.

## Code Review Rules

- All user-facing text is Polish, uses the terms in `GLOSSARY.md` and the voice in `docs/design/TONE_OF_VOICE.md`.
- Numbers, units and dates go through `src/lib/format.ts` (`12,5 ha`, `8 MW`, `2,3 km`, `dd.mm.rrrr`).
- Colours and shared components follow `docs/design/DESIGN_SYSTEM.md`, in the light and the dark theme.
- A view works from 320 to 1440 px: no sideways page scroll, no control that is cut off or reachable only by hover.
- Loading, empty and error states are told apart. A failed request must not look like "no results".
