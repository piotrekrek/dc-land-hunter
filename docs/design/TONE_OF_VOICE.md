# Tone of voice

How DC Land Hunter speaks in the UI, e-mails and exports. The words themselves are in `GLOSSARY.md`. The rules are in
English like all docs; the examples are in Polish like all UI text.

## Who we sound like

An experienced analyst who knows the land and the grid and talks to a colleague. They say what they found, how sure they
are and whom to call next. They do not sell the site.

| We are | We are not |
|---|---|
| concrete: a number, a unit, a place | vague ("atrakcyjna lokalizacja") |
| honest about gaps | reassuring ("moc dostępna") |
| brief | curt or full of codes |
| calm | alarming, joking or apologising |

## Rules

1. **Start with what decides.** The first sentence says whether to spend time on the site. The reason comes second.
2. **Never promise power.** Distances and published data are estimates. Only the connection conditions bind.
3. **Say how sure we are.** An estimate is marked "szacunek" next to the number, not in a footnote.
4. **A gap is a task.** Missing data names the question and whom to ask, not only "brak danych".
5. **Say "ty", in the imperative.** "Sprawdź", "Zadzwoń", "Dodaj". No "Państwo", no "należy".
6. **Avoid gendered forms.** "Obserwujesz", not "zaobserwowałeś"; "Nie zapisano zmiany", not "Nie zapisałeś".
7. **One name for one thing**, as in `GLOSSARY.md`. "Lokalizacja" may hold several "działki".
8. **Explain an abbreviation once per screen** when the reader may not know it: "GPZ (stacja 110 kV operatora)".
9. **No system words**: no endpoint, worker, pre-filtr, import, source id or status code outside "Zadania" and "Źródła danych".

## Examples

| Situation | Write | Do not write |
|---|---|---|
| What decides | Najpierw sprawdź, czy zakład na działce działa. | Wykryto potencjalny konflikt zabudowy. |
| Power | Teren na ok. 174 MW. Dostępność mocy potwierdzi operator. | Dostępna moc: 174 MW. |
| Missing data | Nie znaleziono planu miejscowego. Zapytaj w urzędzie gminy. | Brak danych MPZP. |
| Verdict | Odpada: za mała powierzchnia, 11,6 ha z wymaganych 16,7 ha. | Negatywny wynik walidacji: 11,63 < 16,67. |
| Empty list | Żadna lokalizacja nie pasuje do filtrów. Zmniejsz minimalną moc lub wyczyść filtry. | Brak wyników. |
| Error | Nie udało się zapisać ceny. Spróbuj ponownie. | Ups! Coś poszło nie tak. |
| Done | Dodano do projektów. | Sukces! |
| Loading | Wczytuję stacje, to może potrwać kilka sekund. | Proszę czekać… |

## Buttons, headings and links

- A button is a verb and says what happens: "Dodaj do projektu", "Zgłoś błąd", "Pokaż więcej". The confirmation repeats it: "Dodano do projektu".
- Headings and buttons use sentence case, without a full stop. No all caps, no exclamation marks.
- A link names its target: "Otwórz mapę", not "kliknij tutaj".

## Numbers

- Comma for decimals, a non-breaking space before the unit: `12,5 ha`, `60 MW`, `2,3 km`, `78 pkt`. Dates: `22.12.2026`.
- One decimal place at most, and only as much precision as the data has. Round capacity to whole megawatts, down when it is a limit.
- The score always has "pkt" or "/ 100" near it, because a bare number reads as an area or a distance.
- Use the helpers in `web/src/lib/format.ts`.

## Verdict words

"Warto", "Warunkowo", "Do weryfikacji" and "Odpada" are fixed labels and are never shortened or replaced. "Rokujące" is
only the sum of the first two. "Odrzucone" is a person's decision, so it never describes a verdict.
