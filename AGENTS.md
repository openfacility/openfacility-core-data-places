# Rules for agents

This project is the OpenFacility shared source `places` (`data/`: cities, administrative areas, countries, and their catalogue), its harvesters, and the store operator (`store.json`). It is one of the OpenFacility projects, checked out side by side in one workspace folder (openfacility-core, openfacility-core-alignment, openfacility-core-data-places, openfacility-core-data-organizations, the skill and tool projects, and the profile and facility projects); commands below run from this project's root, with the siblings next to it.

The rules of the model are in [patterns.md](https://github.com/openfacility/openfacility-core/blob/HEAD/mapping/patterns.md) (openfacility-core). Read that file before you write or change any JSON-LD, mapping doc or generator script. The rules below are the ones most often broken.

## schema.org

* **Follow schema.org strictly.** Every type and property must be used as schema.org defines it: its types, domains and ranges. Run the validator on every file you write; it must report no error:

  ```bash
  python ../openfacility-core/scripts/validate/validate_schemaorg.py <files or folders>
  ```

* **Never edit `../openfacility-core/scripts/validate/schemaorg-allow.txt`** to silence a finding. Change the data or the mapping instead. If schema.org has no valid way to express something, stop and ask the maintainer.
* **One `@type` per data node, a schema.org type.** Never give a node two types, such as `["Dataset", "Product"]` or `["Product", "sosa:Sample"]`. The only exceptions are the pairs a profile declares (`multi_types` in its `profile.json`; `validate_schemaorg.py --profile` or `--facility` allows them). A class from another vocabulary goes in `additionalType` as an IRI (`{"@id": "sosa:Sample"}`), and only where patterns.md §1 allows it: `sosa:Sample` on samples, the kind of a `DataCatalog` (a Wikidata class, `http://www.wikidata.org/entity/Q<id>`; an extension may name any class) and of a `ResearchProject` (a term of the facility's project-kind vocabulary).
* **PROV and SOSA/SSN live in the alignment** (openfacility-core-alignment), never in the data. Check it:

  ```bash
  python ../openfacility-core-alignment/scripts/check_prov.py <files or folders>
  python ../openfacility-core-alignment/scripts/check_sosa.py <files or folders>
  ```

## Layers

* The OpenFacility core projects (openfacility-core, openfacility-core-alignment, the skill core, the shared data projects) name no scientific domain and no facility, and never link to a profile or facility project. A profile names no facility. Check with `check_layout.py` (usage in openfacility-core `scripts/README.md`).
* Each project has one responsibility: change a file in the project that owns it, never a copy of it in another.
* This project is public (GitHub `openfacility`, CC0): no personal data, no internal host names, no facility records.
