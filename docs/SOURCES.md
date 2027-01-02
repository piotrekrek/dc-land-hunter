# Data sources

Status of every source in `config/sources.yaml` (brief section 4). Each MVP source gets a verified
status in Phase 0: ✓ verified, ⚠ reachable but the data endpoint still needs confirming (or some probes
failed), ✗ unreachable, ⏳ not yet checked.

## Current state (19.10.2026, from the owner's VPS in Poland)

Round 2 of the verification: `dclh discover-followup` (`data/discovery/followup-2026-10-19T0948.md`), a full
`dclh discover` with corrected probes (`data/discovery/discovery-2026-10-19T100250.json`), and requests by hand and in a
browser for the sources whose data sits behind a form or in a file. Raw samples: `tests/fixtures/live/source-verification-2026-10-19/`.

| Status | Count | Sources |
|---|---|---|
| ✓ | 21 | `prg`, `osm_power`, `osm_land`, `bdot10k`, `ru`, `ru_acts`, `kimpzp`, `egib`, `uldk`, `kiug`, `gdos`, `isok`, `midas`, `pse_closed`, `pse_odb`, `pse_avail`, `energa`, `tauron`, `psi`, `heat`, `uke` (SIIS archive, data as of 2021) |
| ⚠ | 1 | `nid` (endpoint reachable, but no geometry to filter on, see Hard filters below: not loaded) |
| – | 2 | `invest_offers`: manual CSV import by design; `enea`: manual CSV only (owner decision 19.10.2026) |

`kowr` (12.10.2026) and `enea` (19.10.2026) are manual-only by owner decision. The generated table below still shows ⚠ for `pse_odb`, `pse_avail`,
`energa` and `tauron`: a `page` probe can only show that the page answers. Those four were confirmed by downloading the
file or calling the endpoint, as described here.

### Hard filters and zoning

- **`ru_acts` nationwide plan ogólny act list ✓ (13.11.2026, live from the VPS).** `app-pog/wfs`,
  `app-pog:AktPlanowaniaPrzestrzennego`. `resultType=hits` with no bbox answers the nationwide count (789). The gmina
  is in the act's `przestrzenNazw` (`PL.ZIPPZP.10434/080504-POG`: the first six TERYT digits). **The list cannot be
  paged as one:** past about `startIndex=570` the service times out (504, or 400 "Invalid request" after 40 s), so
  the connector asks the country in 100 km tiles (56 tiles, at most about 50 acts each, ten per request), tells acts
  apart by `gml:id` and checks the total against the nationwide count. `propertyName` is refused, so every act
  comes with its extent (up to 2 MB); the snapshot keeps only `teryt`, `status`, `tytul` and `obowiazujeOd` as JSON
  (95 KB). First full run: 9 minutes, 788 of 789 acts (one refused), **504 in force, 245 in `elaboration`, 39 in
  `adoption`**, 782 distinct gminas. So about 500 of 2,479 gminas have a plan ogólny in force in the register, fewer
  than the 783 to 877 the press counted after the 31.08.2026 deadline (those counts include drafts).

- **`ru` OUZ, plan act and zone parameters ✓ (11.11.2026, live from Poland, gm. Rzepin 080504).** `app-pog/wfs`
  GetCapabilities lists six layers: `app-pog:AktPlanowaniaPrzestrzennego`, `DokumentFormalny`,
  `ObszarStandardowDostepnosciInfrastrukturySpolecznej`, **`ObszarUzupelnieniaZabudowy`** (the OUZ; polygons with
  `symbol` OUZ, `oznaczenie`, `status`, `plan` xlink), `ObszarZabudowySrodmiejskiej` and `StrefaPlanistyczna`.
  `DescribeFeatureType` only returns an `xsd:include` of the APP 3.0 schema, so the fields were read from real
  features. `StrefaPlanistyczna` carries `maksWysokoscZabudowy` (`uom="m"`), `maksUdzialPowierzchniZabudowy` (%),
  `minUdzialPowierzchniBiologicznieCzynnej` (%) and `maksNadziemnaIntensywnoscZabudowy`; a zone may omit any of them
  (open zones have none). Rzepin SP (strefa gospodarcza): 20 m, 70%, 20%, as in the RTB review. The plan act
  (`AktPlanowaniaPrzestrzennego`, extent in `zasiegPrzestrzenny`) has `tytul`, `obowiazujeOd` (11.09.2026 for Rzepin),
  `status` and `dokumentUchwalajacy` as an xlink to the `DokumentFormalny` whose id holds the resolution number
  (`POG_Rzepin_XXXIV_224_2026_uchwalajaca`). The number is read from that id; the adoption date (27.08.2026) is
  only in the `DokumentFormalny` (`data`, `dataWejsciaWZycie`, `numerIdentyfikacyjny` = the voivodeship journal
  position), which the app does not load yet. Same paging as the other RU layers (10 per page, bbox northing-first).
  Rzepin bbox ±4 km: 375 zones, 53 OUZ areas, 1 plan act. Fixtures: `tests/fixtures/live/rzepin-2026-11-11/`.

- **`midas` ✓ mining (21.10.2026, loaded live for powiat 1421).** ArcGIS MapServer
  `https://cbdgmapa.pgi.gov.pl/arcgis/rest/services/midas/MapServer`: layer 1 "obszary górnicze" (`mining_area`, 6,201
  current features) and layer 2 "tereny górnicze" (`mining_terrain`, 6,022). Query with `inSR=2180&outSR=2180`,
  `f=geojson` (the answer is in EPSG:2180), `maxRecordCount` 1000, paged by `resultOffset`. The count-only request
  (`returnCountOnly=true`) gives the total to check against. Layers 3–5 are archive: not used.
  The `status` field is `aktualny`. Layer 0 "udokumentowane złoża kopalin" (`mineral_deposit`, 18,187 features, checked
  11.11.2026) has been loaded since the Rzepin RTB review: fields `NR_ZLOZA`, `NAZWA_ZL`, `KOPALINA`, `KOPALINA_ALL`,
  `AKTUALIZACJA`, `UWAGI`, `NADZ_GOR` and others. It has **no `STATUS` field and no `ID_KONTURU`** (the deposit
  development status P/R/E/Z is not in this service; the status shown in the spec comes from the geological
  balance), so the app keeps name, mineral and the update note only. It feeds the 8-point penalty
  `mineral_deposit` and cancels the PSI bonus (`bonus.deposit_cancels_psi`). Live sample:
  `tests/fixtures/live/source-verification-2026-11-11/` (Rzepin lignite, deposit no. 5604). `dclh search` loads it per powiat (`sources/midas.py`).
- **`rcn` ✓ land transactions (12.11.2026, queried live from this machine).** National WFS 2.0.0
  `https://mapy.geoportal.gov.pl/wss/service/rcn` (open, no key), feature type `ms:dzialki`: one polygon per parcel of a
  transaction (EPSG:2180). `GetFeature` with `TYPENAMES=ms:dzialki&COUNT=1000&STARTINDEX=n&BBOX=...` answers in about
  0.6 s per 1,000 features; `numberMatched="unknown"`, so paging runs until a short page. **The service uses the EPSG
  axis order for `urn:ogc:def:crs:EPSG::2180`: northing first, in the BBOX and in every `posList`.** A bbox sent as
  `minx,miny,...` silently returns another region. A bbox also returns neighbouring powiats, so features are filtered by
  `TERYT` (4 digits, the powiat). Fields used: `TERYT`, `TRAN_LOKALNY_ID_IIP`, `TRAN_RODZAJ_TRANS`,
  `TRAN_CENA_BRUTTO`, `DOK_DATA`, `NIER_RODZAJ`, `NIER_UDZIAL`, `NIER_POW_GRUNTU`, `NIER_CENA_BRUTTO`,
  `DZI_ID_DZIALKI`, `DZI_POW_EWID`, `DZI_SPOSOB_UZYT`, `DZI_PRZEZN_WMPZP`, `DZI_CENA_BRUTTO`, and the parcel polygon
  (reduced to its centroid and its area in m²). Never stored: `DOK_TWORCA` (notary), `DOK_OZNACZENIE`,
  `TRAN_OZNACZENIE_TRANS`, `TRAN_SPRZEDAJACY`, `TRAN_KUPUJACY`. Loaded with `dclh import-rcn <powiat>`
  (`sources/rcn.py`); comparables in `comparables.py`.

  **Units and prices (checked 07.12.2026).** Prices are gross zł (`*_CENA_BRUTTO`). `DZI_POW_EWID` and
  `NIER_POW_GRUNTU` carry **no unit** (`DescribeFeatureType`: plain `double`, no `uom`), and the unit differs by
  powiat: over the latest snapshots of 269 powiats, 167 send hectares (`0.1278`), 98 send square metres (`1092`;
  wrocławski 0223 is one), 6 mix both across years. The connector takes each parcel's unit from its own polygon (m²
  or ha, whichever is within a factor of 2 of the polygon area; neither → area unknown, the deal is not comparable).
  `TRAN_CENA_BRUTTO` is the whole deal's price; `NIER_*` describe one property and `DZI_*` one parcel, and a deal can
  span several of each. Deal price = `TRAN_CENA_BRUTTO` (else the parcels' prices when all are given); deal area =
  sum of its parcels; a deal whose property is more than 5 % larger than the parcels we hold (parcels in another
  powiat) is not comparable, nor is one mixing built and unbuilt property.

  **What was wrong until 07.12.2026.** Both areas were read as hectares everywhere, so in the m² powiats every price
  was 10 000 x too low (Kąty Wrocławskie showed an agricultural median of 0,02 zł/m²) and the 0,5 ha / 0,1 ha
  minimums let small building plots in. A deal on several parcels also took the price and area of its first feature
  only. The RCN import now fails a powiat whose agricultural median is outside `rcn.sanity_agri_median_zl_m2`
  (0,5–500 zł/m²); `dclh rcn-check` checks the stored data per powiat and AOI-wide.
- **`isok` 0.2% zones (21.10.2026).** The same WFS now also returns `loo_ql_probabilityofoccurrence = 0.002` in one request
  with the 1% zones (`fes:Or`). `flood_0_2` is the 10-point penalty; the 1% zones stay the hard filter.
- **`gdos` landscape parks and OChK (21.10.2026).** The same WFS has `GDOS:ParkiKrajobrazowe` (213 features, 25 MB)
  and `GDOS:ObszaryChronionegoKrajobrazu` (406, 38 MB), with the same fields (`nazwa`, `kodinspire`). Each comes back
  whole in one request (under 2 s). They feed only the 8-point penalty `landscape_park_or_ochk`, never the
  `protected_nature_pct` hard filter. 87 park features are buffer zones ("… - otulina", 15,066 km²). They are not
  the park and are dropped, which leaves 26,512 km² of parks and 71,838 km² of OChK. A `gdos` snapshot from before
  this change lacks the two layers and is refused, so run `dclh fetch gdos` once after the deploy.
- **`kiug` soil classes (21.10.2026, estimate for the class III penalty only).** WMS only, no WFS. GetFeatureInfo
  1.1.1, `SRS=EPSG:2180` (easting first), `INFO_FORMAT=application/vnd.ogc.gml`, layer `klasouzytki`. The answer
  describes the whole **parcel** under the point: `Identyfikator działki`, `Pole pow. w ewidencji gruntów (ha)`
  and `Oznaczenie konturu`. The last lists the parcel's contours with their class, comma-separated (e.g.
  `RIIIb, RIVa, RV, W-RIIIb`). It has no contour areas, so `sources/kiug.py` splits each parcel evenly over its
  contours and weights parcels by area. A point with no parcel answers "Usługa nie udostępnia danych opisowych…".
  Coverage depends on the starosta: powiat 1432 (warszawski zachodni) returns its parcels with an empty area and
  no contours, so those parcels are skipped. Live run on 5 sites of 1421: 43 points in 43 s, estimates of 0–32%.
  Cost is one request per point at 1 per second, at most `search.soil_points_per_site` (5) per kept site.
  The I–II hard filter is not fed (owner decision): an estimate must never exclude a site.
- **Gas pipelines and airport OLS: no public source; OSM proxy (21.10.2026, owner decision).** Gaz-System publishes
  no WMS or WFS of its transmission network. The obstacle limitation surfaces (OLS) are held by ULC and each airport
  operator (Dz.U. 2021 poz. 264), not published as data. BDOT10k `OT_SUPR_L` has no gas (powiat 1421: 7 heat pipes).
  So `sources/osm_infra.py` reads both from the `osm_power` extract, confidence `estimated`. The extract of
  12.10.2026 has 877 gas pipeline ways (`man_made=pipeline` + `substance=gas` or `type=gas`, 8,771 km), against
  about 11,000 km of transmission network. 7,238 pipelines have no substance tag, and distribution pipes are
  mostly missing. It also has 413 runways (`aeroway=runway`): 86 under 400 m are skipped, which leaves 327 OLS
  zones. The radius follows ICAO Annex 14 by runway length. Settings live under `proxies` in `config/scoring.yaml`.
- **Industrial and brownfield areas: OSM, for powered brownfields (22.10.2026).** `sources/osm_industrial.py`
  reads `landuse=industrial` and `landuse=brownfield` (closed ways and multipolygon relations, assembled by
  libosmium) from the `osm_power` extract, confidence `estimated`, cut with osmium-tool (`wr/landuse=…`, member
  ways and nodes kept) and limited to the powiat box plus 200 m. It feeds `grid_brownfield` (an industrial area
  within 200 m of the site with a named non-DSO/PSE 110 kV substation within 100 m of it) and the zoning fallback.
  Without osmium-tool the full extract is not read (its node location index would not fit in memory) and the item
  stays missing. OSM does not tell working plants from closed ones, so the substation decides. The extract of
  12.10.2026 has 56,143 closed `industrial` ways and 370 multipolygon relations, plus 5,026 closed `brownfield`
  ways and 28 relations (a tag-only count, 52 MB peak). Area assembly was tested on a generated PBF only (no
  osmium-tool outside the container). The `osm_land` entry stays for a later buildings/landuse connector.
- **Wind and solar clusters (`bonus_res`): OSM proxy (22.10.2026).** `sources/osm_res.py` reads `power=generator`
  and `power=plant` with a wind or solar source (nodes and closed ways) from the `osm_power` extract, confidence
  `estimated`. Capacity is the `*:output:electricity` tag, else 2 MW per turbine or 0,8 MW/ha of a solar outline.
  Objects under 0,1 MW (rooftop PV) are dropped, objects within 2 km are grouped, and a group of at least 20 MW is a
  cluster (constants in the module). The extract of 12.10.2026 has 5,825 wind and 67,129 solar objects (3,179 with
  a tagged output); 9,967 are kept, about 14.1 GW wind (including offshore Baltic turbines tagged 15 MW) and 9.8 GW
  solar. They form 256 clusters of at least 20 MW (13.3 GW; 474 at 10 MW, 76 at 50 MW). One pass over the full
  file without osmium-tool took 4 min 52 s and 480 MB RSS. Rooftop PV and unmapped farms are missing, so
  "no cluster" means "none in OSM".
- **`nid` ⚠ not loaded (21.10.2026).** Reachable, but the open data has no coordinates. The archaeological register
  (`https://api.zabytek.gov.pl/nidrestapi/api/data/geoportal/otwarteDaneZestawienieZra`, also CSV on dane.gov.pl dataset 210)
  gives only the gmina and town, with `dokladnosc_polozenia` "przybliżony". The immovable register
  (`…/otwarteDaneZestawienieZrn`) gives an address (street and number) for many objects but no point or polygon.
  The NID extent layer (`usluga.zabytek.gov.pl/ZN_ZASIEGI`, `Zabytki_nieruchome_I–IV`) renders no features at all over
  Poland (blank WMS answers, 21.10.2026), and `INSPIRE_AMD` has no WFS. So `heritage_register` stays `missing`
  ("Brak danych") and does not exclude anything. Next step: geocode the address register against PRG address points,
  or find a WFS with the heritage extents.

- **`isok` ✓ flood.** Use the flat layer `wms_nz-core:NZ.Fluvial` on
  `https://wody.isok.gov.pl/wss/INSPIRE/INSPIRE_HY_10k_2019_WFS` (6,744 zones in Poland). Attributes:
  `loo_ql_probabilityofoccurrence` (0.1 / 0.01 / 0.002), `loo_ql_returnperiod`, `loo_qualitativelikelihood`,
  `validityperiod_end`. **The 1% zone is `probabilityofoccurrence = 0.01`** (3,966 zones). This includes the scenario
  "całkowite zniszczenie wału przy przepływie Q 1%" (levee breach), which the filter should treat as 1% as well. bbox, FES filter and
  paging (`startIndex`) work. Ask for `srsName=urn:ogc:def:crs:EPSG::2180`. The answer then has **northing-first**
  coordinates (unlike EGiB). Zones are whole river reaches: 13 zones near Warsaw took 22 MB, so fetch per powiat bbox
  with the 0.01 filter, not the whole country. The nested INSPIRE layer `nz-core:HazardArea` on the
  `…_NZ_HY_MZPMRP_WFS` service fails with a server NullPointerException when a bbox is given. Do not use it.
  `validityperiod_end` is 21.12.2025 on the samples, which is the second-cycle maps. Watch for the new cycle.
- **`bdot10k` ✓ housing.** Per-powiat zip from `URL_GML` in `ms:BDOT10k_powiaty`
  (`https://opendata.geoportal.gov.pl/bdot10k/schemat2021/<woj>/<teryt>_GML.zip`, 18.6 MB for 1421). Buildings are in
  `…__OT_BUBD_A.xml` (60,434 in 1421), EPSG:2180, **easting-first**. Residential = `funkcjaOgolnaBudynku = "budynki
  mieszkalne"` (43,085 in 1421). Also use `kategoriaIstnienia` and skip `zniszczony`. `funkcjaSzczegolowaBudynku`
  separates `budynek jednorodzinny` / `wielorodzinny` / `dom letniskowy`.
- **`bdot10k` ✓ forest.** Same zip, member `…__OT_PTLZ_A.xml` (land cover "tereny leśne lub zadrzewione"),
  easting-first like the buildings. Field `rodzaj`: in 1421 `las` 1,091 polygons / 3,759 ha, `zadrzewienie` 318 / 248 ha,
  `zagajnik` 231 / 229 ha (checked 22.10.2026 on the stored zip). Only `las` feeds the `forest` constraint
  (`forest_pct_over`, 30%): a forest is the deal killer, a tree row or young scrub is not.
- **`bdot10k` ✓ roads.** Same zip, member `…__OT_SKDR_L.xml` (road centre lines). `klasaDrogi` is `droga wewnętrzna`
  (internal, 10,369 of 14,121 in one powiat) or a public class (ekspresowa, główna ruchu przyśpieszonego, główna,
  zbiorcza, lokalna, dojazdowa). Public = not internal and not `zniszczony`; the layer feeds `dist_public_road_m`
  (profiles only, no change to the score). Parse time 0.4 s, 151 MB peak (25.10.2026, powiat 0226). It says nothing about
  who may use a road.
- **Looked for and not available (26.10.2026).** *Land-register number (KW):* the aggregate EGiB parcel service gives
  geometry and id only, ULDK does not return it, and EKW is CAPTCHA-protected, so only the manual link remains.
  *Closed military areas (MON):* no dataset on dane.gov.pl; nothing to load. *Heritage register:* see `nid` above.
  *MPZP provisions:* the RU outline carries the title and validity date of the act (`tytul`, `obowiazujeOd`) but no
  link to the text, and a parcel with no plan in RU has nothing to show. RU is still incomplete: check
  parcels listed as "Brak planu miejscowego w rejestrze" again after that date.
- **`ru` ✓ zoning** (addresses from the RU "Usługi sieciowe" page):
  - `https://rejestr-urbanistyczny.gov.pl/uslugi-sieciowe/app-pog/wfs`: `app-pog:StrefaPlanistyczna` (506,565 plan
    ogólny zones). The fields `symbol` (e.g. `SJ`, `SU`, `SI`) and `oznaczenie` are readable with pyogrio. EPSG:2180,
    northing-first. **CountDefault is 10** (at most 10 features per request whatever `count` asks), but `startIndex`
    paging works: the 679 zones around Pruszków take 68 requests (46 s). A FES filter on `nazwa` returned 0, so filter on the client.
    **Correction (19.10.2026, `ru` connector): the strefa gospodarcza is symbol `SP`, not `SG`.** Its `nazwa` is the
    xlink `…/codelist/RodzajStrefyPlanistycznejKod/strefaGospodarcza` (title "strefa gospodarcza"). Around Pruszków:
    54 SP zones, 0 SG. The connector reads `nazwa`, not the symbol. GDAL exposes the xlinks as `nazwa_href` and
    `status_href` with the open option `GML_ATTRIBUTES_TO_OGR_FIELDS=YES`. `status` is the INSPIRE
    `ProcessStepGeneralValue`: `legalForce` (in force), `elaboration` ("w opracowaniu"), `adoption` ("w trakcie
    przyjmowania"). Every zone around Pruszków is still `elaboration` (475) or `adoption` (204): no plan ogólny there
    is in force yet.
  - `…/app-mpzp/wfs`: `app-mpzp:AktPlanowaniaPrzestrzennego` = **MPZP outlines only** (3,951; 97 around Pruszków),
    no designations (P, PU…). They tell "a plan exists here", not what it allows. Their `status` (same code list)
    marks plans in procedure: around Pruszków 67 `legalForce`, 9 `elaboration`, 1 `adoption` in the first 77.
    `obowiazujeOd` is the date the plan took effect (checked live, gm. Krzeszyce, 16.12.2026: `2000-10-13`); kept as
    `in_force_from` for the planning-rent flag.
  - JSON: `POST https://rejestr-urbanistyczny.gov.pl/api/public/published/query` (criteria `parcelIdentifier`,
    `tercCodeList`, `plansGroup`). It works over plain HTTP. Reguły parcel `142104_2.0013.562/2` has no published MPZP.
- **`kimpzp` ✓ MPZP designations, point queries only.** WMS GetFeatureInfo works with **version 1.1.1, `srs=EPSG:4326`,
  lon/lat bbox**. With 1.3.0 every point answers "brak serwisu dla wskazanego obszaru". In Warsaw it returns plan name
  and `FUN_SYMB` (e.g. `3k U-O/US`, `2 KDD`). Each gmina's server answers in its own format (Warsaw: XML with
  `MPZP_PRZEZNACZENIE_TERENU` rows), so the parser must tolerate several layouts. Seen on 19.10.2026 at 34 candidate
  sites in powiat 1421: "<gmina>: brak wyniku dla wskazanego obszaru" (Brwinów, Nadarzyn, Michałowice, Raszyn,
  Pruszków, Podkowa Leśna, Ożarów Mazowiecki, Lesznowola, Żabia Wola) and, twice, an empty GeoServer HTML page
  (`table.featureInfo`, no rows). **No site in 1421 got a designation.** The KIMPZP WFS lists 0 layers.
  The 14.10 follow-up verdict "WFS available" was wrong: it should say 0 layers. At Reguły the answer is "brak wyniku"
  (no vector plan there).

### Grid (DSO and PSE)

**Loads or generation? (backlog B1, checked 06.12.2026 from the VPS.)** A grid expert said the DSO capacity tables are
for connecting generation. That is not true of the tables we ingest: all three operators publish a separate table for
each, and we read the **load** one. The operators also call the values estimates, so they are a signal, not a promise.

| Operator | Table we read | Covers | Separate generation table | Operator's own caveat |
|---|---|---|---|---|
| Tauron | dostepnemoce.tauron-dystrybucja.pl, map layer "Odbiorcy" (`layer_type: "odbiorcy"`) | **Loads**, per GPZ (with its sharing group), MV and HV | Layer "Wytwórcy" (`layer_type: "wytworcy"`, 551 GPZs vs 513 for loads; values differ, e.g. Bierdzany 2,2 MW loads / 0 MW generation, Olszowa 0 / 11 MW) | "Dane prezentowane na mapach mają charakter orientacyjny" |
| Energa | PDF "Informacja o wartości łącznej dostępnej **odbiorczej** mocy przyłączeniowej [MW] w sieci ENERGA-OPERATOR SA o napięciu znamionowym wyższym niż 1 kV" (stan na 30.11.2026) | **Loads**, per group of 110 kV stations ("węzły koherentne"), 2026–2031 | PDF "…dostępnej **wytwórczej** mocy przyłączeniowej…" on the same page | Values are "szacunkowe"; loads above 5 MW need an expertise of their impact on the KSE (art. 7 ust. 8e PE) |
| Enea | Power BI "Mapa Dostępnych Mocy Przyłączeniowych dla odbiorców" on the page "Dostępne moce odbiorcze" | **Loads**, MV/LV customers only, not connection group II (110 kV) | Page "Przyłączone i dostępne moce OZE" | Values do not apply to group II (110 kV). Manual import only; **no Enea rows on production** (06.12.2026) |

On production (06.12.2026) the item "Opublikowana moc w pobliskim GPZ" has a value for 43 413 sites: 24 966 from Tauron
(`verified`, Tauron publishes the GPZ location) and 18 447 from Energa (`estimated`, GPZ matched by name). The card text now
says "dla odbiorców, nie dla źródeł" and "szacunek", and adds the MV/LV caveat for Enea. Points are unchanged.

- **`tauron` ✓.** `POST https://dostepnemoce.tauron-dystrybucja.pl/wp-json/tauron-connector/v1/gpz/search`, JSON body
  `{"layer_type":"odbiorcy","criteria":{"minimum_mw":0,"year_from":2026,"year_to":2026,"province":""},"page":{"offset":0,"limit":100}}`.
  It works from the VPS **without a WordPress nonce or cookie**. 513 GPZs for loads, each with `gpz_code`, `name`,
  `group_name` (GPZs that share capacity), `value_mw` and `lat`/`lng`. Years 2026–2031. The server rate-limits (429,
  `Retry-After`, code `API_RATE_LIMITED`). robots.txt allows all. **Terms read 19.10.2026:** the portal has no terms
  page of its own; the Tauron service rules (`tauron-dystrybucja.pl/regulamin-swiadczenia-uslug`, §11) only forbid
  overloading their systems, and the map says the data are "orientacyjne" (indicative). Nothing forbids automated
  reading, so the `tauron` connector (`sources/tauron.py`, `dclh fetch tauron`) reads it politely (about 6 requests).
- **`energa` ✓.** Since the 30.04.2026 amendment, Energa publishes "Informacja o wartości łącznej dostępnej odbiorczej mocy
  przyłączeniowej" as a PDF (16 pages, stan na 31.08.2026) on
  `https://energa-operator.pl/przylaczenie-do-sieci/informacje-o-stanie-przylaczen` (the link redirects to a signed CDN URL).
  Capacity is given **per group of coherent 110 kV nodes** (named GPZ lists per group), with a 5-year horizon. This is
  the 110 kV-level signal the brief wanted. pdfplumber extracts the tables. The `energa` connector
  (`sources/energa.py`, `dclh fetch energa`) reads Tabela 2.1 (stations per group, 2026 model) and Tabela 2.3 (MW per
  group): 48 groups, 401 stations (396 after merging busbar sections) on 19.10.2026.
  **Edition of 30.11.2026 (read 02.01.2027):** same page and title, but a new file name, tables numbered 1.1 and 1.3,
  footnote marks in the headers, no 2035 column and the values on two pages. The refresh of 02.01.2027 failed on the file
  name. The connector now finds the PDF by its title and the tables by their columns. The same 48 groups and 396 stations;
  14 groups went up, 16 down, 18 stayed; 11 groups are at 0 MW in both.
- **`pse_closed` ✓.** `https://www.pse.pl/documents/20182/51490/20260204_Lista_rozdzielni-brak_mozliwosci_przylaczenia.xlsx`
  (stan na 4.02.2026): columns `ZKO PSE`, `Symbol stacji`, `Nazwa stacji`, `Rozdzielnia`, `Liczba dostępnych miejsc
  przyłączenia`. The file name carries the date. Find the newest one on the page linked by the `pse_odb` probe.
  `dclh import-manual pse_closed <file.xlsx>` reads PSE's file as it is (`sources/pse.py`): 37 switchyards at 33
  stations. The tables below the first one list planned switchyards by plan number only and are skipped.
- **`pse_odb` ✓, an XLSX, not a PDF.** The art. 7 ust. 8l PE list:
  `https://www.pse.pl/documents/20182/51490/Informacje_publikowane_zgodnie_z_Art_7_ust_8l_ustawy_PE_stan_na_31_08_2026.xlsx`
  (monthly, the date is in the name). 886 rows for the PSE network. `Rodzaj instalacji = ODB` gives **33 load projects, mostly data
  centres** (e.g. 100 MW at Mikułowa 110 kV, 150 MW Warszawa, 800 MW Krzemienica), with station, voltage, MW and
  status/dates. This is a competitor and queue signal. **The column "Nazwa podmiotu ubiegającego się o przyłączenie"
  names the applicant. Do not store it** (it can be a person; brief 9.6). Keep station, voltage, type, MW, status and dates only.
  `dclh import-manual pse_odb <file.xlsx>` does exactly that and stores the reduced CSV, never PSE's file.
- **`pse_avail` ✓ PDF.** `informacja_o_dostepnosci_mocy_przylaczeniowej_do_sieci_przesylowej.pdf` on
  `…/informacja-o-dostepnosci-mocy-przylaczeniowej`. Existing stations have 0 MW for loads. Page 12 lists **planned load
  stations** with MW (e.g. WYP Wypędy 200, MKA Legnica 1000, ZER Poznań 500, GNA Konin 500, DZO Toruń 1000; 24 rows),
  given by region name, not coordinates. pdfplumber reads the table cleanly. Geocode the ~24 stations by hand
  into `data/manual/` (estimated confidence).
  **Loader done 25.10.2026** (stan na 30.09.2026): `dclh import-manual pse_avail <pdf>` reads section 5, first table (14
  stations dedicated to new customers; the second table, stations for reliability and generation, is skipped) and places
  them from `data/manual/pse_planned_station_coords.csv`. 8 of the 14 have a row at 7 distinct points. The six missing symbols
  are NOR, WIG, WYP, EPK, REM and SWR. Do not treat all missing symbols as outside the search area.
  [PSE locates WYP](https://inwestycje.pse.pl/stacjawypedy/) in Michałowice and Raszyn west of the Vistula.
  Check the project footprint before adding a point. Do not infer parcel-level capacity from the plan.
  Use `python -m scripts.audit_planned_stations --help` to check a local edition against both symbol lists.
- **`enea` – manual CSV only (owner decision 19.10.2026).** "Mapa Dostępnych Mocy Przyłączeniowych" is a public Power BI
  report (`app.powerbi.com/view?r=…`), with no file or stable API. Its own disclaimer says the values are for **MV/LV end
  users and do not apply to connection group II** (110 kV), the group for a 60 MW site. So Enea stays a weak signal,
  typed in by hand with `dclh import-manual enea`. No probe and no connector.
  Checked on 19.10.2026: Enea publishes **no statutory load-capacity document** like Energa's. Its pages
  `…/przylaczenie-do-sieci/informacje-o-przylaczeniach`, `…/dostepne-moce` and `…/przylaczone-i-dostepne-moce-oze`
  link only Power BI reports and these files:
  - **Art. 7 ust. 8l list**, two PDFs, stan na 31.08.2026: `https://www.operator.enea.pl/media/5086/wspolny-wykaz-informacje-niejawnev-czesc-1pdf.pdf`
    and `…/media/5089/wspolny-wykaz-informacje-niejawne-czesc-2pdf.pdf` (about 22 MB each, 57 pages each). It contains about 82
    load (`ODB`) entries at 110 kV, with the station or line, MW and status. This is a queue signal like the PSE list, but the
    PDF text extracts badly (rotated and wrapped cells), so it needs a table parser before use. The same rule applies:
    it names applicants and sometimes their addresses, so do not store them.
  Checked again on 02.01.2027: still none for loads at 110 kV.
  - `…/media/3193/wykaz-gpz.pdf`: GPZs under the MV generation-connection criteria (generation only, not loads).

### Orthophoto (Sprawdź działkę, not a scored source)

- **Geoportal orthophoto WMS ✓ (25.10.2026).** `https://mapy.geoportal.gov.pl/wss/service/PZGIK/ORTO/WMS/StandardResolution`,
  layer `Raster`, `SRS=EPSG:2180`, WMS 1.1.1 (1.3.0 swaps the axes for EPSG:2180), JPEG up to 4096 px. Capabilities:
  `Fees` "Brak opłat", no access constraints. A picture of the sheet's own box is fetched by the API
  (`orthophoto.py`, cached 40 days) when someone turns on "Ortofotomapa"; the page credits "Geoportal, GUGiK".
  **Flaky:** about one request in four gets an empty `404`, and the node's cookie then pins a client to the bad node,
  so every attempt is cookie-free and retried up to 5 times.

### Bonus layers

- **`heat` ✓.** URE concession register JSON: `https://api.ure.gov.pl/api/ConcessionOtherFuel?rodzajKoncesji=PCC`
  (344 heat transmission/distribution licences, with `miejscowosc` and `wojewodztwo`). It is a town-level proxy for "district
  heating exists here". Store the town and licence type only (the rows carry addresses and tax ids).
  **Loaded live 21.10.2026** with `dclh fetch heat` (344 rows, from the VPS). The connector keeps town, voivodeship and end date.
  Towns are placed by their urban gmina (TERYT type digit 1); miejsko-wiejska seats are not placed (their polygon covers farmland).
- **`psi` ✓.** Rozporządzenie RM z 14.12.2021 w sprawie mapy pomocy regionalnej na lata 2022–2027 (Dz.U. 2021 poz.
  2422), in force. **Loaded live 21.10.2026** with `dclh fetch psi` from the ELI text
  (`api.sejm.gov.pl/eli/acts/DU/2021/2422/text.html`, 200). The map is not a gmina table: it is voivodeship rates (50/40/30/25 %) with
  exceptions, so the rates are constants in `model/psi.py`, checked against that text on every fetch. No `psi_aid.csv` is needed.
  Still unknown, so missing: the Warsaw regional area's powiats (only its listed gminas are rated), the Poznań subregion (all Wielkopolska
  outside Poznań) and the FST +10 points (§ 5).
- **Big cities (`conn_city`) from `prg` ✓, no new source.** The list of cities is `connectivity.cities` in
  `config/scoring.yaml` (the brief's 11 regional centres). Each city is placed by its PRG urban gmina of the same name (TERYT type
  digit 1). Checked 22.10.2026 against the 12.10.2026 PRG snapshot: all 11 names match exactly one urban gmina (Kraków 1261011,
  Katowice 2469011, Warszawa 1465011, Łódź 1061011, Gdańsk 2261011, Bydgoszcz 0461011, Opole 1661011, Wrocław 0264011, Poznań
  3064011, Zielona Góra 0862011, Szczecin 3262011). The distance runs to the city boundary (0 inside). It is `verified` with
  `source_id` `prg`; a name with no urban gmina is logged and left out.
- **`uke` ✓ SIIS archive, fibre nodes as of 31.12.2021 (checked 20.11.2026 from the VPS).** The live services are
  closed; the data comes from the last archive of the switched-off SIIS.
  - 21.10.2026: the PIT map's GeoServer (`/pit2/PitMapa/backend/geoserver/wms` and `/ows`) answered
    `404 Użytkownik niezalogowany`; the WMTS too. The map's search API (`/search/api/getLayerInPolygon`) answers
    anonymously but is undocumented and its terms are unknown: **not used**.
  - 20.11.2026: the paths on UKE's page "PIT resources at dane.gov.pl" (13.08.2020) are gone. `GET
    https://pitmap.uke.gov.pl/api/v1/geoserver/pit/wms?SERVICE=WMS&REQUEST=GetCapabilities` → **404** (nginx behind
    Imperva); the same for `/api/v1/geoserver/wms`, `/api/v1/geoserver/ows?service=WFS`, `/pit/wfs`,
    `/gwc/service/wmts` and even `/api/v1/stawki`. No WFS, so no `GetFeatureInfo` either. The SIIS API host
    `siis-api.itl.waw.pl` (193.227.131.35) **times out** on 80 and 443.
  - dane.gov.pl data set 588 ("System Informacyjny o Infrastrukturze Szerokopasmowej – API", **CC0 1.0**,
    `api.dane.gov.pl/1.4/datasets/588`) says SIIS was switched off and the set will not be updated (PIT replaces it).
    It keeps yearly offline archives; the newest is resource 42009, `2021.rar` (`data_date` 31.12.2021, RAR5,
    781,589,909 bytes, about 7 minutes from the VPS). Inside: `infrastructure_node_view.csv` (373,064 nodes;
    operator, address TERYT codes, WGS84 `latitude`/`longitude` for 293,309), `infrastructure_nodeinterface_view.csv`
    (753,912 interfaces; `transmission_medium` radiowe 360,779 / miedziane parowe 198,562 / **światłowodowe 149,056**
    / współosiowe 45,515), plus radio ranges, end points (9 GB) and operators.
  - The connector keeps nodes with at least one fibre interface and coordinates: **97,534** (130,428 fibre nodes,
    32,894 without coordinates). All coordinates lie inside Poland. Distance from 84,973 kept sites (point on the
    surface): all nodes give 83.5% within 2 km (no signal), fibre nodes 42.4% within 2 km, median 2.3 km, 99%
    within 7.9 km.
  - Caveats: the data is from 2021 (newer nodes are missing, so distances are if anything too long); SIIS shows
    links between nodes, not cable routes; every value is `estimated`. The site's `as_of` is 31.12.2021, not the
    download date. Operator names are kept only for firms with a legal form (sole traders' names are personal data).

### B5 spike: candidate layers (06.12.2026, probed from the owner's machine in Poland)

Backlog item B5 (`docs/PLAN.md`). Nothing below has a connector yet; the proposals are under B5 in the plan.

- **`ure_osd` URE register of electricity system operators ✓ (loaded as `ure_osd`, B5.2, 19.12.2026; see the last bullet of this entry).** The public register
  "Operatorzy systemów elektroenergetycznych" (`https://rejestry.ure.gov.pl/`, statutory publication under art. 23
  ust. 2 pkt 6 Prawa energetycznego, updated daily 00:00–00:59). The register app reads the same API host the `heat`
  connector already uses:
  - `GET https://api.ure.gov.pl/api/operatorelectricitysystem` → **200** `application/json`, 138 kB; the register's
    own "XML" export button calls `…/operatorelectricitysystem/xml` → **200** `application/xml`, 151 kB. Headers:
    `X-Rate-Limit-Limit: 1m`, 25 requests per minute; `Cache-Control: max-age=60`. No robots.txt (404) and no terms page;
    there is no Swagger (`/swagger`, `/swagger/v1/swagger.json` → 404). Prefer the `/xml` export (a user-facing
    button) over the JSON call.
  - Not found by URL guessing (all 404): `ure.gov.pl/pl/energia-elektryczna/operatorzy-systemow/…`,
    `bip.ure.gov.pl/bip/rejestry-i-bazy/operatorzy-systemow`.
  - Content on 06.12.2026: **197 operators** (196 `OSDe` + PSE as `OSPe`), with name, seat address, voivodeship
    (of the seat), NIP, REGON, licence dates and `plik` (the licence decision PDF,
    `https://api.ure.gov.pl/api/ConcessionFuel/download/<uuid>` → 200 `application/pdf`).
    `obszarDzialaniaOperatora` is **always** "Zgodnie z koncesją nr …": the register itself has **no area and no coordinates**.
  - The area is in the licence PDF, section "1. Przedmiot i zakres działalności" (text PDFs, pdfplumber reads them).
    Examples: Econergy PV4 Resko: "odbiorców zlokalizowanych w miejscowości Sosnowo, gmina Resko, powiat łobeski …
    za pomocą sieci o napięciu 110 kV, stacji transformatorowej 110/15 kV" (a PV farm's own 110 kV grid, licence 2025);
    Wind Field Korytnica: "na terenie gmin Korytnica, Wierzbno, Dobre i Stanisławów … sieciami wysokiego i średniego
    napięcia". All 197 PDFs downloaded (197 × 200, about 3 s apart): 193 have a text layer, a simple regex finds
    section 1 in 164 and an area (gmina, powiat, miejscowość, obręb, address) in 154; **37 name 110 kV or "wysokiego
    napięcia"** (a few more name 220 kV). The register's voivodeship is the seat's, not the area's (Mashav: seat
    mazowieckie, licence area gm. Damnica and Sławno, Pomorskie; Econergy PV4: listed Pomorskie, area in
    Zachodniopomorskie).
  - Most of the 197 are industrial or municipal OSDs from 2011–2013 (factory grids, special economic zones, ports,
    railways), not renewables. The 37 at 110 kV are mostly heavy industry (KGHM in Legnica–Głogów, PGE GiEK in
    Kleszczów/Bełchatów, ArcelorMittal, Grupa Azoty Police and Kędzierzyn, Anwil, PCC Rokita, JSW Koks, Synthos), which
    is a **powered-brownfield** signal more than an OSDP one. Built for renewables: only a handful (Econergy PV4 Resko
    with its 110/15 kV station, Mashav near Słupsk, Wind Field Korytnica east of the Vistula; Wind Service by name only). The register
    has no flag for this; names with PV/wind/farm words: 3.
  - Personal data: 3 names have no legal form (two sole traders, one civil partnership naming two people). Keep
    only names with a legal form, as for `uke`; drop NIP, REGON and street addresses.
  - **Connector (19.12.2026, `sources/ure_osd.py`).** `dclh fetch ure_osd` reads the register JSON (200 from the VPS,
    198 rows) and each licence PDF of an operator with a legal form (187 of 198; the four big DSOs, PSE, sole traders and
    civil partnerships are dropped), one PDF per 2.6 s (23 a minute), cached under `data/raw/ure_osd/pdf/`. The snapshot
    keeps only name, licence number, end date, seat voivodeship and the text of licence section 1; no NIP, REGON or
    address. `parse()` reads kV values and the names after "gmina" / "gmin" and `match_gminas` places them on PRG gminas
    (name, plus the powiat when the text names one; a name shared by a town and its rural gmina is left out).
    **110 kV operators (35 of them) use `config/ure_osd_areas.csv` instead**, read by hand from section 1, with the
    voltages per gmina (JSW Koks has 110 kV only in Radlin). Everything else is parsed: 37 more operators placed,
    about 110 name no gmina ("zakład", "teren", "miejscowość"), 8 licences have no readable section 1 (a scan or a
    different layout). Fact `osd_private_in_gmina` (names with voltages) and `osd_private_110kv_in_gmina`; `verified`
    only when every operator named comes from the hand-checked CSV, else `estimated`; informational, no score. The
    register has an unrelated duplicate risk: a licence reissued under a new `dkn` appears as a new operator, so the CSV
    is keyed by `dkn` and a new licence of a 110 kV operator needs a new row.
- **`ure_cds` URE register of closed distribution systems ✓ (candidate, not loaded).**
  `GET https://api.ure.gov.pl/api/closeddistributionsystem` → **200** JSON, 13 kB (export: `…/closeddistributionsystem/xml`).
  21 entries (17 electricity `ZSDe`, 4 gas `ZSDg`). Here `obszarDzialania` **is** a text description, often with the
  address or parcel numbers: "zakład przemysłowy (Koksownia Przyjaźń) … Dąbrowa Górnicza, ul. Koksownicza 1", "Police
  (obręb Police 2) na działkach nr …", "ograniczony geograficznie obszar portu morskiego w Gdańsku". These are
  industrial sites with their own grid: a hand-checked lead list for powered brownfields rather than a new layer.
- **URE generation licences (`ConcessionOtherFuel?rodzajKoncesji=WEE`) – not useful for B5.** → 200 JSON, 924 kB,
  1,614 licences, but only the licensee's seat address; the plant site and MW are in each PDF. OSM is better for PV.
- **Large PV farms in OSM (`osm_power` extract of 12.10.2026, Geofabrik, ODbL) ✓.** Counted with
  `sources/osm_res.read_res` and pyosmium on the stored extract:
  - 3,997 `power=plant` + `plant:source=solar` **ways** (2,598 in the AOI), 2,778 of them with
    `plant:output:electricity`. Only **7 ways are tagged ≥ 50 MW** (largest: Helenowo 74 MW, Witnica 64.6 MW,
    Zagórzyca 60 MW, Kalisz Pomorski 60 MW); by area × 0.8 MW/ha, 10 ways reach 50 MW (9 in the AOI).
  - The largest farms are **multipolygon relations**, which `osm_res` skips (`RES_FILTER = nw/…`): 66 solar plant
    relations, 61 with output tagged, **18 tagged ≥ 50 MW** (Zwartowo 204 MW, Przykona 200, Kleczew 193, Kotla 130,
    Miłkowice 113, Jeziórko 100, Rutki 100, Marszewo 90, Bielice 81, Golczewo 80, Brudzew 70, …); **12 of the 18 lie in
    the AOI** (placed by member-way nodes). With the ways, about **20 PV farms ≥ 50 MW in the AOI** are in OSM.
  - Coverage cannot be measured: no public plant-level list with MW was found to compare against (the URE WEE list
    has no MW). The best-known large farms (Zwartowo, Przykona, Kleczew, Witnica) are all mapped and tagged. Output
    tags are mostly the developer's MWp; many carry `start_date`.
- **PSE lists for PV – nothing new.** The art. 7 ust. 8l list (`pse_odb`) has generation rows (queue at 220/400 kV),
  not built farms; `pse_avail` and `pse_closed` have no PV.
- **Choczewo (PSE offshore wind connection, gm. Choczewo, Pomorskie, in the AOI) ✓ as public facts, no new source.**
  - PSE folder "Pomorze daje moc" (`https://inwestycje.pse.pl/wp-content/uploads/2023/09/Folder_CWO-GDP.pdf` → 200 PDF,
    5.6 MB): new 400 kV stations **SE Choczewo** and **SE Krzemienica**, and 400 kV lines Choczewo–Żarnowiec,
    Choczewo–Gdańsk Przyjaźń, Choczewo–Słupsk (cut-in of Słupsk–Żarnowiec) and Choczewo–cut-in of Gdańsk Błonia–Grudziądz
    Węgrowo, in 22 gminas.
  - Status from news reports (not PSE pages, so `estimated`): SE Choczewo (25 ha, 40 × 400 kV bays) was finished and took
    first power from Baltic Power in July 2026; Choczewo–Żarnowiec is in service; the first 22 km of Choczewo–Gdańsk
    Przyjaźń are built, the whole ~90 km line is due in 2028; the ~125 km line to the Gdańsk Błonia–Grudziądz Węgrowo
    cut-in is under construction.
  - The app already has it: the 12.10.2026 OSM extract has `Stacja elektroenergetyczna 400kV Choczewo` (way 1119590976,
    `ref=CWO`, 400 kV) and the lines `2x400kV Choczewo - Gdańsk Przyjaźń` and `2x400kV Choczewo - Żarnowiec`, so
    `dist_node_220_400_km` sees it. Krzemienica is **not** in OSM yet.
  - The loaded `pse_odb` list (stan na 31.08.2026) has **load** entries with conditions issued: Choczewo 400 kV 4 × 800 MW
    and 1 × 390 MW (Jan–Feb 2026), Krzemienica 400 kV 2 × 800 + 390 MW, Gdańsk Przyjaźń 800 MW. The reader writes one
    row per station named in an entry, so repeated 800 MW rows are probably one application naming several stations:
    do not add them up. Either way, large loads (data centres) already hold conditions there.

Unverified endpoints are not used by any connector until they are confirmed in this file.

## Generated discovery table

<!-- discovery:begin -->
Run: 2026-10-19 10:02 UTC · from: VPS (owner's Polish-IP machine)

| Status | Source | Plan | Probes |
|---|---|---|---|
| ✓ | `prg` GUGiK PRG – granice administracyjne | mvp | ogc: ok · 200 · 2.0.0 · 52 layers<br>http: ok · 200 |
| ✓ | `osm_power` OpenStreetMap – sieć elektroenergetyczna (Geofabrik) | mvp | http: ok · 200<br>http: ok · 200 |
| ✓ | `osm_land` OpenStreetMap – użytkowanie terenu i budynki (Geofabrik) | mvp | http: ok · 200 |
| ✓ | `bdot10k` GUGiK BDOT10k | mvp | ogc: ok · 200 · 2.0.0 · 1 layers<br>http: ok · 200 |
| ✓ | `ru` Rejestr Urbanistyczny | mvp | ogc: ok · 200 · 2.0.0 · 6 layers · CountDefault 10<br>ogc: ok · 200 · 2.0.0 · 3 layers · CountDefault 100 |
| ✓ | `kimpzp` KIMPZP – Krajowa Integracja MPZP | mvp | ogc: ok · 200 · 1.3.0 · 9 layers |
| ✓ | `egib` EGiB – zbiorcza usługa WFS działek | mvp | ogc: ok · 200 · 2.0.0 · 2 layers · CountDefault 1000 |
| ✓ | `uldk` ULDK – Usługa Lokalizacji Działek Katastralnych | mvp | http: ok · 200 |
| ✓ | `kiug` KIUG – użytki gruntowe i klasy bonitacyjne | mvp | ogc: ok · 200 · 1.3.0 · 4 layers |
| ✓ | `gdos` GDOŚ Geoserwis – formy ochrony przyrody | mvp | ogc: ok · 200 · 2.0.0 · 23 layers · CountDefault 1000000 |
| ✓ | `isok` ISOK – mapy zagrożenia powodziowego | mvp | ogc: ok · 200 · 2.0.0 · 20 layers · CountDefault 10000 |
| ✓ | `midas` PIG-PIB MIDAS – obszary i tereny górnicze | mvp | arcgis: ok · 200 |
| ✓ | `nid` NID – rejestr zabytków i stanowiska archeologiczne | mvp | http: ok · 200<br>page: ok · 200 · 4 endpoint candidates |
| ✓ | `pse_closed` PSE – zamknięte rozdzielnie (brak warunków przyłączenia) | mvp | http: ok · 200 |
| ⚠ | `pse_odb` PSE – wykaz podmiotów ubiegających się o przyłączenie (art. 7 ust. 8l PE) | mvp | page: ok · 200 · 12 endpoint candidates |
| ⚠ | `pse_avail` PSE – raport o dostępnych mocach przyłączeniowych | mvp | page: ok · 200 · 2 endpoint candidates |
| – | `enea` Enea Operator – mapa dostępnych mocy dla odbiorców | manual | – |
| ⚠ | `energa` Energa-Operator – dostępne moce odbiorcze | mvp | page: ok · 200 · 4 endpoint candidates |
| ⚠ | `tauron` Tauron Dystrybucja – dostepnemoce.pl | mvp | page: ok · 200 · 12 endpoint candidates |
| – | `dso_portals` Nowe portale mocy OSD (nowelizacja 2026) | v2 | – |
| ⚠ | `uke` UKE – infrastruktura telekomunikacyjna | mvp | page: ok · 200 · 5 endpoint candidates |
| ✓ | `psi` Polska Strefa Inwestycji – mapa pomocy regionalnej | mvp | http: ok · 200 |
| – | `kowr` KOWR – oferty nieruchomości rolnych | manual | – |
| – | `invest_offers` Oferty inwestycyjne gmin / SSE / COI | mvp | – |
| ✓ | `heat` Sieci ciepłownicze (proxy – koncesje URE) | mvp | http: ok · 200 |
| – | `bazaoos` GDOŚ – Baza OOŚ (decyzje środowiskowe) | manual | – |
| – | `ekw` Księgi wieczyste (EKW) | manual | – |
| – | `bip` BIP gmin | v2 | – |

### Przekierowania do przeglądu (nie zastosowane automatycznie)

| Source | Status | Z | Na | Uwaga |
|---|---|---|---|---|
| `osm_power` | 307 | https://download.geofabrik.de/europe/poland-latest.osm.pbf | https://download.geofabrik.de/europe/poland-261018.osm.pbf | ta sama domena |
| `osm_land` | 307 | https://download.geofabrik.de/europe/poland-latest.osm.pbf | https://download.geofabrik.de/europe/poland-261018.osm.pbf | ta sama domena |
| `nid` | 302 | https://mapy.zabytek.gov.pl/ | https://mapy.zabytek.gov.pl/nid/ | ta sama domena |
<!-- discovery:end -->

## MVP sources: candidate endpoints, format, licence, fallback

The endpoints in this table are the **October 2026 desk-research candidates**. The status column shows the result of
19.10.2026. The confirmed endpoints are in "Current state" above and in `config/sources.yaml`.
Fallback order for interactive maps (brief): JSON endpoint → Playwright → manual CSV import.

| Status | Source | Candidate endpoints (probes) | Format | Licence (expected, to confirm) | Fallback |
|---|---|---|---|---|---|
| ✓ | `prg` | ogc: `https://mapy.geoportal.gov.pl/wss/service/PZGIK/PRG/WFS/AdministrativeBoundaries`<br>http: `https://opendata.geoportal.gov.pl/prg/granice/00_jednostki_administracyjne.zip` | WFS (GML); bulk ZIP (SHP) | Otwarte dane GUGiK (bez opłat, art. 40a Pgik) | Bulk ZIP from opendata.geoportal.gov.pl; manual download |
| ✓ | `osm_power` (core) | http: `https://download.geofabrik.de/europe/poland-latest.osm.pbf`<br>http: `https://download.geofabrik.de/europe/poland-latest.osm.pbf.md5` | .osm.pbf (~2 GB) | ODbL 1.0 (© OpenStreetMap contributors) | Previous snapshot; another Geofabrik-compatible mirror |
| ✓ | `osm_land` | http: `https://download.geofabrik.de/europe/poland-latest.osm.pbf` | .osm.pbf | ODbL 1.0 (© OpenStreetMap contributors) | Previous snapshot |
| ✓ | `bdot10k` | ogc: `https://mapy.geoportal.gov.pl/wss/service/PZGIK/BDOT/WFS/PobieranieBDOT10k`<br>page: `https://opendata.geoportal.gov.pl/bdot10k/` | Per-powiat ZIP (GML/SHP); WFS | Otwarte dane GUGiK | OSM buildings and landuse (lower confidence) |
| ✓ | `ru` (core) | page: `https://rejestr-urbanistyczny.gov.pl/`<br>browser: `https://rejestr-urbanistyczny.gov.pl/` | WFS/WMS/CSW, APP GML (endpoint to find) | Do ustalenia (dane publiczne, APP) | KIMPZP GetFeatureInfo; missing plan = `unknown` |
| ✓ | `kimpzp` | ogc: `https://mapy.geoportal.gov.pl/wss/ext/KrajowaIntegracjaMiejscowychPlanowZagospodarowaniaPrzestrzennego` | WMS (often raster) + GetFeatureInfo | Otwarte dane GUGiK | None: zoning stays `unknown` |
| ✓ | `egib` (core) | ogc: `https://mapy.geoportal.gov.pl/wss/service/PZGIK/EGIB/WFS/UslugaZbiorcza` | WFS 2.0 GML, EPSG:2180 | Otwarte dane GUGiK (geometria działek) | ULDK per parcel (slow); county WFS services |
| ✓ | `uldk` | http: `https://uldk.gugik.gov.pl/?request=GetParcelByXY&xy=637500,486500,2180&result=teryt,voivodeship,county,commune` | Plain text / WKT | Otwarte dane GUGiK | EGiB WFS by bbox |
| ✓ | `kiug` | ogc: `https://integracja.gugik.gov.pl/cgi-bin/KrajowaIntegracjaUzytkowGruntowych` | WMS GetFeatureInfo | Otwarte dane GUGiK | BDOT10k/OSM forest; soil class `missing` |
| ✓ | `gdos` (core) | ogc: `https://sdi.gdos.gov.pl/wfs` | WFS (GML) | Dane publiczne GDOŚ | GDOŚ SHP downloads; WMS for display only |
| ✓ | `isok` (core) | page: `https://wody.isok.gov.pl/` | WFS 2.0 / ATOM (endpoint to find) | Dane publiczne PGW Wody Polskie | ATOM bulk download per river basin |
| ✓ | `midas` | arcgis: `https://cbdgmapa.pgi.gov.pl/arcgis/rest/services`<br>page: `https://cbdgmapa.pgi.gov.pl/` | ArcGIS REST / WFS (to confirm) | Dane publiczne PIG-PIB | CBDG SHP downloads |
| ✓ | `nid` | http: `https://api.dane.gov.pl/1.4/datasets?q=rejestr%20zabytk%C3%B3w%20nieruchomych&per_page=5`<br>page: `https://mapy.zabytek.gov.pl/` | WMS/WFS; CSV on dane.gov.pl | Dane publiczne NID / dane.gov.pl | CSV + geocoding by address/TERYT |
| ✓ | `pse_closed` | page: `https://www.pse.pl/` | XLSX (page to find) | Informacja publiczna PSE | Manual download into `data/manual/` |
| ✓ | `pse_odb` | page: `https://www.pse.pl/` | PDF (page to find) | Informacja publiczna PSE | Claude API table extraction (flag); manual CSV |
| ✓ | `pse_avail` | page: `https://www.pse.pl/` | Monthly PDF (page to find) | Informacja publiczna PSE | Claude API table extraction (flag); manual CSV |
| – | `enea` | page: `https://www.enea-operator.pl/`<br>browser: `https://www.enea-operator.pl/` | Interactive map → JSON? (to find) | Informacja publiczna OSD (sprawdzić regulamin) | Playwright capture → manual CSV |
| ✓ | `energa` | page: `https://energa-operator.pl/`<br>browser: `https://energa-operator.pl/` | Unknown: existence to confirm | Informacja publiczna OSD (sprawdzić regulamin) | Playwright capture → manual CSV |
| ✓ | `tauron` | page: `https://dostepnemoce.pl/`<br>browser: `https://dostepnemoce.pl/` | Interactive map (to find) | Informacja publiczna OSD (sprawdzić regulamin) | Playwright capture → manual CSV |
| ⚠ | `uke` | page: `https://www.uke.gov.pl/` | WMS / export (to find) | Do ustalenia | None: connectivity uses city distance only |
| ✓ | `psi` | page: `https://www.gov.pl/web/fundusze-regiony/polska-strefa-inwestycji` | Regulation text → static CSV | Akt prawny (rozporządzenie) – domena publiczna | n/a (static, prepared by hand) |
| – | `kowr` | page: `https://nieruchomoscikowr.gov.pl/` | HTML listings | Sprawdzić regulamin i robots.txt przed automatyzacją | Manual CSV import if terms forbid scraping |
| – | `invest_offers` | – | Manual CSV (template) | – | n/a |
| ✓ | `heat` | page: `https://bip.ure.gov.pl/` | URE concession list (XLSX/PDF on BIP) | Informacja publiczna URE | Hand-made list of towns with district heating |

## Not automated (v2 or link only)

| Source | Plan | Name | Link |
|---|---|---|---|
| `dso_portals` | v2 | Nowe portale mocy OSD (nowelizacja 2026) | – |
| `enea` | manual | Enea Operator – mapa dostępnych mocy dla odbiorców (Power BI, SN/nN) | `https://www.operator.enea.pl/przylaczenie-do-sieci/dostepne-moce` |
| `bazaoos` | manual | GDOŚ – Baza OOŚ (decyzje środowiskowe) | `https://bazaoos.gdos.gov.pl/` |
| `ekw` | manual | Księgi wieczyste (EKW) | `https://przegladarka-ekw.ms.gov.pl/` |
| `bip` | v2 | BIP gmin | – |

## Politeness rules (all connectors)

- User-Agent `DCLandHunter/<version> (+mailto:$DCLH_CONTACT_EMAIL)`.
- At most 1 request/s per host (`config/sources.yaml: defaults.rate_limit_per_s`), robots.txt honoured,
  retries with exponential backoff on 429/5xx (honouring `Retry-After`).
- Raw responses are stored once per distinct content (`data/raw/<source>/`, date + sha256 in a manifest).
  Conditional requests (ETag / Last-Modified) for large downloads such as the OSM extract arrive with the
  Phase 1 connectors.
- Never automate a source marked "manual"; ask the owner before automating anything new.

## Open questions per source

- **ru**: confirm the `SG` symbol on a real plan ogólny with a strefa gospodarcza (none in the 1421 sample). The register
  is **not** complete after the gminas' deadline of 30.11.2026. The last figure found (checked 22.12.2026) is the rural
  gminas' union estimate of 19.11.2026: about 4,700 of about 65,000 plans in force, 7%
  ([OnGeo](https://blog.ongeo.pl/rejestr-urbanistyczny-gminy-termin-rejestr-mpzp)). So a missing plan stays "unknown",
  never "no plan", and KIMPZP stays the main source of old MPZPs. Check again in March 2027.
- **isok**: the third-cycle flood maps (the samples end 21.12.2025); check `validityperiod_end` on each refresh.
- **tauron / PGE Dystrybucja**: look for a statutory load-capacity document like Energa's. Enea has none (checked
  19.10.2026). PGE (Łódź, centre) published nothing for loads before.
- **DSO art. 7 ust. 8l lists** (Enea PDFs, likely also Tauron and PGE): a 110 kV load queue signal; needs a PDF table
  parser and must drop applicant names.
- **tauron**: read the site's terms before a scheduled connector; keep to the server's rate limit.
- **psi**: the Warsaw regional area's powiat list (GUS NUTS PL91) and the Poznań subregion's powiats, to replace the
  "unknown" rates with real ones (the owner or GUS).
- **uke**: owner decision needed: a login for the PIT map, or an agreed use of the undocumented search API.
- **kowr**: manual-only (owner decision 12.10.2026); no scraping.
