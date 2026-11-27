# Open issues

Warnings of `scripts/harvest_places.py` for the 3,651 organization records of openfacility-core-data-organizations, run on
2026-10-29 after `harvest_organizations.py --works` for a set of works. 1,473 cities are referenced by the records, and
all of them are in `data/cities/`. The warnings below are not resolved: the affected cities are linked to their country
(or have no Wikidata `sameAs`/identifier) until the maps named in each section are completed.

## 1. ROR subdivision codes that are not ISO 3166-2 first-level codes

ROR gives a `country_subdivision_code` that the iso-codes list does not have as a first-level subdivision, so the City
has no `AdministrativeArea` and is linked to the Country only (10 cities).
Fix: add the code to `ROR_ISO_ALIAS` in `scripts/affiliation_place.py`, then run `harvest_places.py` again.

| ROR code | GeoNames cities | Note |
|---|---|---|
| `HK-HSO` | 1819091 | |
| `ID-JB` | 1645524, 1650357 | |
| `ID-JI` | 1625822 | |
| `ID-JK` | 1642911 | |
| `ID-KI` | 1650527 | |
| `ID-SA` | 1636544 | |
| `NO-02` | 3147465, 3162797 | probably an outdated county code (Akershus); not checked against ISO 3166-2:NO |
| `NO-19` | 3133895 | probably an outdated county code (Troms); not checked against ISO 3166-2:NO |

## 2. No Wikidata item

`harvest_places.py` finds no Wikidata item (P1566 for a city, P300 for an area), so the node has no Wikidata identifier
or `sameAs`. Fix: add the QID to `QID_OVERRIDE` in `scripts/harvest_places.py`.

* Areas (2): `IQ-KR`, `NP-P4`.
* Cities (75), by GeoNames id (`https://sws.geonames.org/<id>/`): 11611622, 11612347, 12277000, 1349012, 1645524,
  1678228, 1726339, 1795940, 1800480, 1819729, 1843564, 1851532, 1856199, 1859100, 1880515, 2110681, 250596, 2524170,
  2525068, 2525473, 2657896, 2657908, 2766824, 2805753, 2809033, 2825297, 2832495, 2832551, 2833073, 2853162, 2855745,
  285764, 2860410, 2874545, 2875457, 2886242, 2891122, 2894553, 2910831, 2911007, 2917788, 2920512, 2921466, 2928810,
  2935220, 2945988, 2953436, 2954172, 2977644, 3003603, 3019256, 3024597, 3024635, 3027014, 3035396, 3128760, 3164527,
  3165035, 3167096, 3176959, 3179781, 3182351, 3183089, 3247449, 3448439, 3451190, 3456283, 3464975, 5101334, 6452035,
  6612930, 6692232, 7026885, 7116497, 8389504.

## 3. A city in two areas

Records of the same city carry different ROR subdivision codes (one has none); the harvester keeps the first it reads.
Check which record is right in ROR.

| GeoNames city | Codes | ROR organizations |
|---|---|---|
| 1581130 (VN) | `VN-HN` and none | 04nyv3z04, 04afshy24, 02wdwrr89, 02qg3c280, 02jmfj006 |
| 3133895 (NO) | `NO-19` and none | 00wge5k78 |
| 3147465 (NO) | `NO-02` and none | 02jqtg033 |

## 4. Cities added for the ILL works (2026-11-03)

`harvest_places.py --affiliations` on the 178 cities that the openlib fetcher (`fetch --check-places`) found missing in the
works of the PANOSC graph plus the ILL publications. All are in `data/cities/` now.
* No Wikidata item (24 cities, no Wikidata `sameAs`; add the QID to `QID_OVERRIDE` in `scripts/harvest_places.py`), GeoNames ids:
  2767961, 13495379, 2659891, 2864435, 3036012, 3035659, 3032349, 3024840, 2989611, 2983073, 2974645, 2972571, 3190261,
  293982, 11611661, 11611625, 1861341, 2110927, 6884965, 2664989, 3059435, 13580106, 5099079.
* Area `NP-P4` (Nepal): no Wikidata item.
* No `AdministrativeArea` (linked to the country): GeoNames cities 285279 (GeoNames area 285153) and 1584071 (13494356).
* `affiliation_place.py`: GeoNames alternate names of 3 characters or fewer are no longer indexed as city names (the "Tum"
  of Thum, DE, took the TUM of "TUM School of ..., Garching" for a city).

## Notes of the same run (information, no action needed)

* 109 areas or countries have several Wikidata items; the lowest QID is kept.
* 26 ISO 3166-2 codes share a GeoNames area, so none of them has a `sameAs`.
* 118 ISO 3166-2 first-level areas have no GeoNames first-level area, so they have no `sameAs`.
