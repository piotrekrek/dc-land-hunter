/**
 * A worker error ("OSError: [Errno 28] only 8.9 GB free…", "HTTPStatusError: … for url 'https://…'") told in one
 * Polish sentence for the Zadania page. The raw text stays available under "Szczegóły"; this only picks the
 * likely cause, so an unknown error falls back to a neutral sentence rather than a guess.
 */
export function describeJobError(error: string): string {
  const host = /https?:\/\/([^/'"\s?]+)/.exec(error)?.[1];
  const service = host ? `Usługa zewnętrzna (${host})` : "Usługa zewnętrzna";
  if (/Errno 28|free in \/data|No space left/i.test(error)) {
    return "Za mało miejsca na dysku serwera. Wyszukiwanie ruszy samo, gdy miejsce się zwolni.";
  }
  if (/^MemoryError|Cannot allocate memory/.test(error)) {
    return "Za mało pamięci na serwerze. Powiat wróci do kolejnego nocnego planu.";
  }
  if (/Timeout|ConnectError|timed out/i.test(error)) {
    return `${service} nie odpowiedziała na czas. Spróbujemy ponownie.`;
  }
  if (/^HTTPStatusError/.test(error)) {
    return `${service} zwróciła błąd. Spróbujemy ponownie.`;
  }
  if (/^ParseError|not well-formed/.test(error)) {
    return `${service} zwróciła uszkodzone dane.`;
  }
  if (/more than \d+ pages/.test(error)) {
    return "Za dużo danych w jednym zapytaniu do usługi zewnętrznej (limit stron).";
  }
  if (/touches the requested bbox/.test(error)) {
    return "Usługa zewnętrzna zwróciła dane spoza obszaru powiatu.";
  }
  if (/^(AttributeError|TypeError|KeyError|IndexError|ValueError|NameError|IntegrityError)\b/.test(error)) {
    return "Błąd w programie: do poprawienia przez zespół techniczny.";
  }
  return "Zadanie zakończyło się błędem.";
}
