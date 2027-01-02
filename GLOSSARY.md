# DC Land Hunter

Language of the app that ranks land west of the Vistula for small AI data centres. Code and docs are in English; the
UI term in Polish is given where it differs.

## Language

### Land

**Site** (UI: "lokalizacja"):
One parcel or a cluster of adjacent parcels that the search found and scored as a single place to build.
_Avoid_: działka (when more than the parcel is meant), teren as a name for the record, plot

**Parcel** (UI: "działka"):
A cadastral parcel with its own number in the land register. A **site** has one or more of them.
_Avoid_: lot, działka as a synonym of **site**

**Free land** (UI: "największa część wolna od zabudowy"):
The largest piece of a **site** that stands clear of existing buildings.

**Site area** (UI: "powierzchnia"):
The hectares of all **parcels** of a **site** together, before anything is taken off for floods, forest or buildings.

### Judging a site

**Score** (UI: "punktacja", value "78 pkt"):
How well a **site** fits the target, from 0 to 100. It is the same for every **profile** and never says that power is available.
_Avoid_: wynik, ocena, rating

**Verdict** (UI: "ocena"):
The answer of one **profile** for one **site**: "Warto", "Warunkowo", "Do weryfikacji" or "Odpada".
_Avoid_: wynik, werdykt, category, status

**Warto**:
The **verdict** that the site is worth pursuing and nothing known stands in the way.

**Warunkowo**:
The **verdict** that the site is worth pursuing if a named condition is met, for example a **red flag** is resolved.

**Do weryfikacji**:
The **verdict** that a missing answer decides the matter, so the site can be neither recommended nor dropped yet. It is a gap in data, not a warning.
_Avoid_: manual, niepewne

**Odpada**:
The **verdict** that the site does not work for that **profile**. It may still work for another.
_Avoid_: odrzucona, wykluczona

**Promising site** (UI: "rokująca"):
A **site** with the **verdict** "Warto" or "Warunkowo".
_Avoid_: potencjalna, dobra

**Excluded site** (UI: "wykluczona"):
A **site** that a hard rule (flood zone, protected nature, mining area) removes from the list for every **profile**.
_Avoid_: odpada, odrzucona

**Rejected** (UI: "odrzucone"):
A decision made by a person: a **project** the team dropped, or a **site feedback** an admin did not accept. The app itself never rejects.
_Avoid_: using it for the **verdict** "Odpada" or for an **excluded site**

**Blocker** (UI: "co wyklucza"):
A fact that alone makes the **verdict** "Odpada".

**Red flag** (UI: "czerwona flaga"):
A fact that costs points and holds the **verdict** at "Warunkowo" at best; the team decides what to do about it.
_Avoid_: ostrzeżenie, blocker

**Profile** (UI: "profil"):
One kind of investment a **site** is judged for: "DC budowane", "DC kontenerowe" or "Kampus PSE 100+".

**Potential** (UI: "potencjał"):
The **score** a **site** would reach if every missing answer turned out well.

**Confidence** (UI: "zweryfikowane", "szacunek", "brak danych"):
How far a value can be trusted: read from a source, estimated, or not known.
_Avoid_: pewne, prawdopodobne

### Power

**Project power** (UI: "cel projektu"):
The connection power the project aims for: 60 MW, or less if the land cannot carry it.
_Avoid_: moc działki, dostępna moc

**Land capacity** (UI: "teren na ok. … MW"):
The power that would fit on the area of a **site**. It says nothing about the grid.
_Avoid_: dostępna moc, szacowana moc przyłączeniowa

**IT power** (UI: "moc IT"):
The part of the **project power** left for servers after cooling and losses.

**Published headroom** (UI: "opublikowana moc"):
Free capacity for loads that a distribution operator published for a **GPZ**. It is a signal, not an offer.
_Avoid_: wolna moc przyłączeniowa, gwarantowana moc

**Connection conditions** (UI: "warunki przyłączenia"):
The operator's document that states whether and how a **site** can be connected. Only this binds.

### Grid

**PSE station** (UI: "stacja PSE"):
A 220 or 400 kV station of the transmission operator.
_Avoid_: węzeł, node, GPZ

**GPZ** (UI: "GPZ"):
A distribution operator's substation that steps 110 kV down to medium voltage.
_Avoid_: stacja PSE, any 110 kV station

**Plant substation** (UI: "stacja zakładowa"):
A 110 kV substation that belongs to an industrial plant.
_Avoid_: GPZ

**Second station** (UI: "druga stacja"):
Another **PSE station** within range of the same **site**, needed for two independent feeds. Without one, a site is at best
"Warunkowo", and only when its one station is close.

### Working with sites

**Queue** (UI: "kolejka"):
The order in which powiats are searched for **sites**.

**Parcel check** (UI: "sprawdzenie działki"):
A one-off assessment of a **parcel** someone typed in, outside the search. Its answer is a "wynik sprawdzenia".

**Watching** (UI: "obserwujesz"):
Following a **site** to hear about changes, with no decision made yet.

**Project** (UI: "projekt"):
A **site** the team is actively working on, with a stage from "Nowe" to "Kupione/Zabezpieczone".
_Avoid_: deal, lead

### Feedback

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
