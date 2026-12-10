import { describe, expect, it } from "vitest";

import { describeJobError } from "./jobErrors";

describe("describeJobError", () => {
  it.each([
    [
      "OSError: [Errno 28] only 8.9 GB free in /data, a search wants at least 10 GB; free some space",
      /Za mało miejsca na dysku/,
    ],
    ["MemoryError: only 574 MB of memory is available, the OSM parse wants at least 800 MB", /Za mało pamięci/],
    [
      "HTTPStatusError: Client error '400 Internal Server Error' for url 'https://mapy.geoportal.gov.pl/wss/service/rcn?SERVICE=WFS'",
      /^Usługa zewnętrzna \(mapy\.geoportal\.gov\.pl\) zwróciła błąd/,
    ],
    ["ReadTimeout: timed out", /nie odpowiedziała na czas/],
    ["ParseError: not well-formed (invalid token): line 40793, column 205", /uszkodzone dane/],
    ["ValueError: RCN: more than 400 pages for powiat 1465", /limit stron/],
    ["ValueError: RU: none of the 6 features touches the requested bbox; check the axis order", /spoza obszaru/],
    ["AttributeError: 'float' object has no attribute 'rstrip'", /Błąd w programie/],
    ["SomethingNew: whatever", /^Zadanie zakończyło się błędem\.$/],
  ])("%s", (error, expected) => {
    expect(describeJobError(error)).toMatch(expected);
  });
});
