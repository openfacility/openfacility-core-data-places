#!/usr/bin/env python3
"""Write the catalogue of the shared places: <places>/data/catalog/places-catalog.json, and the records of its items.

The places of the store (<places>/data/cities and administrative-areas, written by harvest_places.py) are a source
catalogue (openfacility-core mapping/catalogue.md), https://w3id.org/fifi/PLACES-CATALOG, additionalType
http://www.wikidata.org/entity/Q2221906. Its publisher is the store operator, from <places>/store.json
("publisher"). The catalogue lists nothing: every place belongs to it through its record (openfacility-core mapping/record.md)
in <places>/data/catalog/places-records.json. The items are the typed nodes whose IRI matches MEMBERS (GeoNames cities,
Wikidata administrative areas and countries); the type of a place is its rdf:type. The record of a place is about its
catalogue-local node PLACES-CITY-<GeoNames id>, PLACES-AREA-Q<id> or PLACES-COUNTRY-Q<id> (schema:sameAs the place),
dateModified the day its description last changed (dates kept in data/catalog/.records/state.json, committed).
harvest_places.py runs this after every merge; --check exits 1 when a file is not up to date (another publisher, a
place added, removed or changed). See openfacility-core mapping/place.md. <places> is this project, or $OPENFACILITY_PLACES.

Usage:
    python build_place_catalog.py [--check]
"""
import argparse
import json
import os
import sys
from collections import OrderedDict

sys.path.insert(0, os.path.join(os.environ.get("OPENFACILITY_CORE") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "openfacility-core"), "scripts", "lib"))
from openfacility_workspace import repo

PROJECT = repo("places")

OPENFACILITY = "https://w3id.org/fifi/"
CATALOG = OPENFACILITY + "PLACES-CATALOG"
KIND = "http://www.wikidata.org/entity/Q2221906"  # a Wikidata class, as the README and the shapes say
MEMBERS = [  # (IRI regex, catalogue): the places of the catalogue
    (r"^https://sws\.geonames\.org/\d+/$", CATALOG),
    (r"^http://www\.wikidata\.org/entity/Q\d+$", CATALOG),
]
LOCAL = {  # place type -> prefix of its catalogue-local node
    "City": OPENFACILITY + "PLACES-CITY-",
    "AdministrativeArea": OPENFACILITY + "PLACES-AREA-",
    "Country": OPENFACILITY + "PLACES-COUNTRY-",
}
PLACES = os.path.join(PROJECT, "data")
OUT = os.path.join(PLACES, "catalog", "places-catalog.json")
RECORDS = os.path.join(PLACES, "catalog", "places-records.json")
RECORDS_STATE = os.path.join(PLACES, "catalog", ".records", "state.json")


def catalog():
    path = os.path.join(PROJECT, "store.json")
    if not os.path.exists(path):
        sys.exit(f"{path} is missing: it names the store operator, publisher of the shared catalogues")
    with open(path, encoding="utf-8") as fh:
        publisher = json.load(fh)["publisher"]
    return OrderedDict([
        ("@context", "https://schema.org"), ("@id", CATALOG), ("@type", "DataCatalog"),
        ("additionalType", [{"@id": KIND}]),
        ("name", "OpenFacility place reference"),
        ("description", "The places that the records of the store reference, kept once for every facility (source places): "
                        "cities (GeoNames), first-level administrative areas and countries (Wikidata). Each place "
                        "belongs to the catalogue through its record."),
        ("license", "https://creativecommons.org/licenses/by/4.0/"),
        ("isBasedOn", [{"@id": "https://www.geonames.org/"}, {"@id": "https://www.wikidata.org/"},
                       {"@id": "https://salsa.debian.org/iso-codes-team/iso-codes"}]),
        ("publisher", publisher)])


def dump(v, ind=0):
    """2-space JSON, a flat object of at most 3 keys on one line ({"@id": ...})."""
    pad, sub = "  " * ind, "  " * (ind + 1)
    if isinstance(v, dict):
        if len(v) <= 3 and all(not isinstance(x, (dict, list)) for x in v.values()):
            return json.dumps(v, ensure_ascii=False)
        return "{\n" + ",\n".join(f"{sub}{json.dumps(k)}: {dump(x, ind + 1)}" for k, x in v.items()) + f"\n{pad}}}"
    if isinstance(v, list):
        return "[\n" + ",\n".join(sub + dump(x, ind + 1) for x in v) + f"\n{pad}]"
    return json.dumps(v, ensure_ascii=False)


def place_local_of(graph):
    """local_of(item, catalogue) for build_records.records(): PLACES-CITY-<GeoNames id>, PLACES-AREA-Q<id>,
    PLACES-COUNTRY-Q<id>, by the rdf:type of the place in graph."""
    from rdflib import URIRef
    from rdflib.namespace import RDF
    schema = "http://schema.org/"

    def local_of(item, catalogue):
        types = {str(t)[len(schema):] for t in graph.objects(URIRef(item), RDF.type) if str(t).startswith(schema)}
        kinds = [t for t in LOCAL if t in types]
        if len(kinds) != 1:
            sys.exit(f"{item}: a place is one of {', '.join(LOCAL)}, found {sorted(types) or 'no type'}")
        return LOCAL[kinds[0]] + item.rstrip("/").rsplit("/", 1)[-1]
    return local_of


def build_records(check=False):
    """The records of the places (openfacility-core mapping/record.md): RECORDS, its dates in RECORDS_STATE (committed)."""
    sys.path.insert(0, os.path.join(str(repo("core")), "scripts", "build"))
    from build_records import records, write
    from openfacility_load import jsonld_files, parse_jsonld
    from openfacility_records import Ledger
    folders = [os.path.join(PLACES, "cities"), os.path.join(PLACES, "administrative-areas"), os.path.dirname(OUT)]
    graph = parse_jsonld([f for f in jsonld_files(folders) if os.path.abspath(f) != os.path.abspath(RECORDS)])
    ledger = Ledger(RECORDS_STATE)
    nodes = records(graph, [CATALOG], place_local_of(graph), ledger, (OPENFACILITY,), MEMBERS)
    if check:
        if not write(RECORDS, nodes, check=True):
            sys.exit(f"{RECORDS} is not up to date: run build_place_catalog.py")
        print(f"{RECORDS} is up to date")
        return
    write(RECORDS, nodes)
    ledger.save()
    live = sum(1 for e in ledger.new.values() if not e.get("dateDeleted"))
    print(f"write {os.path.relpath(RECORDS, PROJECT)} ({live} places, {len(ledger.new) - live} tombstones)")


def main(check=False):
    text = dump(catalog()) + "\n"
    old = open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else None
    if check:
        if old != text:
            sys.exit(f"{OUT} is not up to date: run build_place_catalog.py")
        print(f"{OUT} is up to date")
        build_records(check=True)
        return
    if old != text:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print(f"write {os.path.relpath(OUT, PROJECT)}")
    build_records()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the catalogue is not up to date")
    main(ap.parse_args().check)
