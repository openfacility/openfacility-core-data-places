# OpenFacility shared source: places

The place reference of a [OpenFacility](https://github.com/openfacility/openfacility-core/blob/HEAD/README.md) store: the cities, first-level administrative areas and countries that the records of every facility reference, kept once by the store operator and pushed as the source `places`, graph `https://w3id.org/fifi/places`. Facility records reference these nodes by `@id` and are validated with them as `--shacl-context`. The model and the harvest mapping are in openfacility-core [mapping/place.md](https://github.com/openfacility/openfacility-core/blob/HEAD/mapping/place.md).

License: [CC0 1.0](LICENSE) for the work of this project; the City records come from GeoNames (CC BY 4.0), see [NOTICE](NOTICE).

| Path | What |
|---|---|
| [data/administrative-areas/](data/administrative-areas/) | `Country` and `AdministrativeArea` nodes (Wikidata IRIs), one file per country |
| [data/cities/](data/cities/) | `City` nodes (GeoNames IRIs), one file per country |
| [data/catalog/](data/catalog/) | the catalogue `https://w3id.org/fifi/PLACES-CATALOG` (`additionalType` `http://www.wikidata.org/entity/Q2221906`); the record of every place, through which it belongs to the catalogue (`places-records.json`, openfacility-core [mapping/record.md](https://github.com/openfacility/openfacility-core/blob/HEAD/mapping/record.md)): its catalogue-local node `PLACES-CITY-<geonamesId>`, `PLACES-AREA-Q<id>` or `PLACES-COUNTRY-Q<id>` (`sameAs` the place) and `…/record` (dates in `.records/state.json`) |
| [store.json](store.json) | the store operator (`publisher`, ROR): the publisher of the store-wide catalogues. It is the operator's, like the rest of this project; a store with its own shared data sets its own. |
| [scripts/](scripts/) | the harvesters (below) |

## Update and build

The harvesters find the sibling projects next to this one (openfacility-core for its lib, openfacility-core-data-organizations for the ROR records), or through `$OPENFACILITY_CORE`, `$OPENFACILITY_ORGANIZATIONS`, `$OPENFACILITY_PLACES`; downloads are cached in the workspace's `.cache/` (`$OPENFACILITY_CACHE`). From this project's root:

```bash
python scripts/affiliation_place.py --test
python scripts/harvest_places.py --from <facility data folders> --dry-run
python scripts/harvest_places.py --from <facility data folders>
python scripts/build_place_catalog.py --check
```

| Script | Role |
|---|---|
| `affiliation_place.py` | City and Country of a raw affiliation string, as a GeoNames `City` IRI and a Wikidata `Country` IRI. `--apply` sets it on existing files, `--test` checks real strings. Offline: GeoNames dumps cached in `<cache>/geonames`. Used by the facilities' harvesters. |
| `harvest_places.py` | Builds the place files in `data/`, one per country: `administrative-areas/<CC>.json` and `cities/<CC>.json`, for the organizations of openfacility-core-data-organizations and the records of `--from`. Every run merges into it, so a place is never dropped. `--affiliations <dir>` adds the places of other records (a large publication import). Ends with `build_place_catalog.py`. |
| `build_place_catalog.py` | Writes `data/catalog/places-catalog.json`: the catalogue `https://w3id.org/fifi/PLACES-CATALOG`, publisher from `store.json`; then `data/catalog/places-records.json`, the records of the places (the items: the typed nodes with a GeoNames or Wikidata IRI). `--check` (CI) fails when one is not up to date. |

Run `harvest_organizations.py` (openfacility-core-data-organizations) first: the cities come from the organizations.

Build the source with openfacility-core (from the workspace folder):

```bash
python openfacility-core/scripts/build/build_nquads.py --source places --input openfacility-core-data-places/data/administrative-areas openfacility-core-data-places/data/cities openfacility-core-data-places/data/catalog --out dist/places.nq.gz
```
