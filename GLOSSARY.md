# DC Land Hunter

Language of the app that ranks land west of the Vistula for small AI data centres. Code and docs are in English; the
UI term in Polish is given where it differs.

## Language

**Site feedback** (UI: "zgłoszenie błędu", button "Zgłoś błąd"):
A team member's statement, with one fixed reason and optional free text, that the search got a **site** wrong, for example the land is already built up. On its own it changes no score or verdict; only a **confirmed built-up site** does.
_Avoid_: ticket, complaint, flag

**Site feedback snapshot**:
The **site** as the reporter saw it (parcel ids, place, area, score, verdicts, built-up share, centroid), copied into the report. It stays because the nightly search rewrites `sites` and `site_id` hashes the parcel set, so the same land can get a new id.
_Avoid_: backup, copy of the site

**Site feedback status**:
Where an admin's review of a **site feedback** stands: `new`, `confirmed`, `rejected` or `fixed`. Only `new` reports count on the site card.
_Avoid_: resolution

**Confirmed built-up site** (UI: "Potwierdzony teren zabudowany"):
A **site** whose land is covered by a `built_up` **site feedback** an admin confirmed. It is held at 0 points, excluded and red in every profile until the confirmation is undone.
_Avoid_: blocked site, blacklisted site
