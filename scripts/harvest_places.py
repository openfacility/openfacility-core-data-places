#!/usr/bin/env python3
"""Write the places of the organization records: one administrative-area file and one city file per country.

Run after harvest_organizations.py. For every country of the records of <organizations>/data/**/*.json:
1. <places>/data/administrative-areas/<CC>.json: the Country and its ISO 3166-2 first-level subdivisions
   (Debian iso-codes entries without a parent) as AdministrativeArea, with the Wikidata entity IRI as @id
   (Wikidata P297 for the country, P300 for the areas). sameAs is the GeoNames IRI: the country from GeoNames
   countryInfo; an area its GeoNames first-level area (ADM1), found by
   a. the Wikidata item of the ISO 3166-2 code (P300) whose GeoNames id (P1566) is a GeoNames ADM1,
   b. else the GeoNames id (P1566) of that item when it is a city (Hamburg, Vienna): the ADM1 of that city,
   c. else a GeoNames ADM1 of the country with the same name, d. else ADM1_OVERRIDE.
   Overseas territories that GeoNames has as countries (FR-971 Guadeloupe, US-PR Puerto Rico: their Wikidata item has
   an ISO 3166-1 code P297, else TERRITORY_OVERRIDE) are a Country containedInPlace the country, in their own file,
   with their ISO 3166-2 code P300. Areas with no GeoNames ADM1 (statistical regions, Taiwan counties) have no sameAs.
   Identifiers: the GeoNames id, the ISO 3166-1 alpha-2 P297, alpha-3 P298 and numeric P299 codes of the country or
   the ISO 3166-2 code P300 of the area, and the Wikidata item.
2. <places>/data/cities/<CC>.json: the GeoNames City of each organization, linked to its AdministrativeArea
   (ROR country_code + "-" + country_subdivision_code), else to the area of its GeoNames ADM1, if any, and to the
   Country (and to the country of a territory), so the Country is one containedInPlace hop away.
   Wikidata QID from P1566 (GeoNames id) as sameAs and identifier.
   Also the cities of the affiliations (OrganizationRole owner location, see affiliation_place.py) that no organization
   has: name and coordinates from GeoNames cities1000, area from its GeoNames ADM1.
   The countries of the affiliation Country locations (strings that name no city) also get their Country file.
Existing city files win over the organization records, which win over ROR: a city keeps its first name and coordinates.
iso-codes, Wikidata and ROR responses are cached in <cache>/harvest. See openfacility-core mapping/place.md.
Paths: <places> is this project (openfacility-core-data-places), <organizations> the sibling openfacility-core-data-organizations,
<cache> and <dist> the workspace's .cache and dist; see openfacility-core scripts/lib/openfacility_workspace.py.

<places>/data is the one place reference of all sources (every facility's records and imports), pushed as
its own source `places`.
Every run merges into it: nodes computed by the run replace theirs, the others are kept, so a city that only another
source references (e.g. an affiliation of a publication import) is never dropped. A file is only rewritten when it changes.
The records read are those of --from (recursively, e.g. the facility folders) and the organizations. With --affiliations,
the cities of the records in those directories are added instead (e.g. a publication import in <dist>/publications); cities already in the reference are left as they are.
At the end, build_place_catalog.py rewrites <places>/data/catalog/places-catalog.json and the records of the places
(places-records.json).

Usage:
    python harvest_places.py --from <facility folder> ... [--dry-run]
    python harvest_places.py --affiliations <dist>/publications
"""
import argparse, glob, json, os, re, sys
from collections import OrderedDict, defaultdict
import requests
sys.path.insert(0, os.path.join(os.environ.get("OPENFACILITY_CORE") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "openfacility-core"), "scripts", "lib"))
from affiliation_place import city as geonames_city, cc_of_country, gazetteer, geonames_country_iris, norm, ror_iso_3166_2
from openfacility_workspace import CACHE as WORK_CACHE, WORKSPACE, repo

ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
ap.add_argument("--dry-run", action="store_true", help="list the files that would be written")
ap.add_argument("--from", dest="sources", nargs="+", help="directories of JSON-LD records whose cities are added, recursively (e.g. the facility folders)")
ap.add_argument("--affiliations", nargs="+", help="directories of JSON-LD records whose affiliation cities are added (not recursive), instead of --from")
args = ap.parse_args()
if not (args.sources or args.affiliations):
    ap.error("give --from or --affiliations")

REPO = WORKSPACE  # for the relative paths in the messages
ORGS = os.path.join(repo("organizations"), "data")
PLACES = os.path.join(repo("places"), "data")
CITIES = os.path.join(PLACES, "cities")
OUT_AREAS, OUT_CITIES = os.path.join(PLACES, "administrative-areas"), CITIES
CACHE = os.path.join(WORK_CACHE, "harvest")
ISO = "https://salsa.debian.org/iso-codes-team/iso-codes/-/raw/main/data"
WD = "http://www.wikidata.org/entity/"
GEONAMES = "https://sws.geonames.org/{}/"
S = requests.Session(); S.headers.update({"User-Agent": "openfacility-harvest/0.1"})
for d in ("iso-codes", "wikidata"):
    os.makedirs(os.path.join(CACHE, d), exist_ok=True)

# Wikidata QID when P300/P297/P1566 finds none or several (default: the lowest QID number).
# Areas: their P300 statement is not best rank, so wdt:P300 misses it.
# Cities: Wikidata gives the municipality GeoNames id (ADM4), not the populated place that ROR uses.
# ISO 3166-2 subdivisions that are also ISO 3166-1 countries, with the same Wikidata item (one node cannot be both):
# kept as Country only (HK, MO, TW); their cities have that country code in GeoNames.
ALSO_COUNTRY = {"CN-HK", "CN-MO", "CN-TW"}
# Overseas territories: ISO 3166-2 subdivisions whose Wikidata item has its own ISO 3166-1 code (FR-971 Guadeloupe GP,
# US-PR Puerto Rico PR), which GeoNames has as countries. They are Country nodes containedInPlace their country, in
# their own file. Here the ones whose ISO 3166-1 country is a group of them (no P300 on that Country).
TERRITORY_OVERRIDE = {
    "NL-BQ1": "BQ", "NL-BQ2": "BQ", "NL-BQ3": "BQ",  # Bonaire, Saba, Sint Eustatius
    "NO-21": "SJ", "NO-22": "SJ",  # Svalbard, Jan Mayen
}

QID_OVERRIDE = {
    "BQ-BO": "Q25396",  # Bonaire
    "BQ-SA": "Q25528",  # Saba
    "NL-BQ3": "Q26180",  # Sint Eustatius
    "US-VI": "Q11703",  # United States Virgin Islands
    "geonames:2661552": "Q70",  # Bern
    "geonames:2659994": "Q807",  # Lausanne
    "geonames:3016089": "Q607642",  # Gières
    "geonames:2981603": "Q1076384",  # Saint-Aubin (Essonne)
    "geonames:2978317": "Q243868",  # Saint-Martin-d'Hères
    "geonames:2929567": "Q3126",  # Erlangen (P1566 is on a duplicate item)
    "geonames:2523920": "Q2656",  # Palermo
    "geonames:2658377": "Q68978",  # Thun
    # Cities of publication affiliations whose Wikidata item has another GeoNames id (P1566) or none: same name,
    # same country, within 12 km of the GeoNames point (checked 2026-10-22).
    "geonames:11611487": "Q269634",  # Tachikawa
    "geonames:12908892": "Q244898",  # New Taipei City
    "geonames:13118054": "Q6433814",  # Kota Samarahan
    "geonames:13631691": "Q96413936",  # Victoria (NZ, suburb)
    "geonames:1848932": "Q1354919",  # Waki
    "geonames:2497411": "Q1642636",  # El Oued
    "geonames:2658761": "Q9009",  # Schaffhausen
    "geonames:2660747": "Q69954",  # Flums
    "geonames:2661842": "Q68290",  # Affoltern am Albis
    "geonames:2817220": "Q3865",  # Villingen-Schwenningen
    "geonames:2823812": "Q257018",  # Taufkirchen
    "geonames:2853924": "Q516500",  # Pfungstadt
    "geonames:2881485": "Q3974",  # Landshut
    "geonames:2884245": "Q199988",  # Kreuzau
    "geonames:2933799": "Q254001",  # Eching
    "geonames:2936977": "Q158408",  # Dillingen
    "geonames:2958580": "Q199968",  # Aldenhoven
    "geonames:3020401": "Q274816",  # Écuelles
    "geonames:3037218": "Q632422",  # Archamps
    "geonames:3052342": "Q386977",  # Gellérthegy (Budapest)
    "geonames:4016122": "Q49999485",  # California (MX)
    "geonames:6573901": "Q42134",  # Uiwang
    "geonames:7373656": "Q10943512",  # Jiangxi (town)
    "geonames:8604682": "Q368233",  # Johnston (Rhode Island)
    "geonames:11523293": "Q20929",  # Sejong
    "geonames:2659297": "Q68129",  # Olten
    "geonames:1812536": "Q10869468",  # Dongguang (town)
    "geonames:1802787": "Q10910872",  # Liyang (town)
}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cached(path, fetch):
    if os.path.exists(path):
        return load(path)
    data = fetch()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data


def iso(name):
    return cached(os.path.join(CACHE, "iso-codes", name + ".json"),
                  lambda: S.get(f"{ISO}/{name}.json", timeout=60).json())


def wikidata(prop, values):
    """QIDs by value of a Wikidata property, cached per property; fetches only the values not cached yet."""
    path = os.path.join(CACHE, "wikidata", prop + ".json")
    known = load(path) if os.path.exists(path) else {}
    todo = sorted(v for v in values if v not in known)
    for i in range(0, len(todo), 500):  # WDQS query size
        chunk = todo[i:i + 500]
        q = "SELECT ?v ?item WHERE { VALUES ?v { %s } ?item wdt:%s ?v }" % (" ".join(json.dumps(v) for v in chunk), prop)
        r = S.post("https://query.wikidata.org/sparql", data={"query": q},
                   headers={"Accept": "application/sparql-results+json"}, timeout=120)
        r.raise_for_status()
        for v in chunk:
            known[v] = []
        for b in r.json()["results"]["bindings"]:
            known[b["v"]["value"]].append(b["item"]["value"].rsplit("/", 1)[1])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(known, f, ensure_ascii=False, indent=0, sort_keys=True)
    return known


def labels(qids):
    """English Wikidata labels, cached."""
    path = os.path.join(CACHE, "wikidata", "labels-en.json")
    known = load(path) if os.path.exists(path) else {}
    todo = sorted(q for q in qids if q not in known)
    for i in range(0, len(todo), 500):  # WDQS query size
        chunk = todo[i:i + 500]
        q = 'SELECT ?item ?l WHERE { VALUES ?item { %s } ?item rdfs:label ?l FILTER(LANG(?l) = "en") }' % " ".join("wd:" + x for x in chunk)
        r = S.post("https://query.wikidata.org/sparql", data={"query": q},
                   headers={"Accept": "application/sparql-results+json"}, timeout=120)
        r.raise_for_status()
        for x in chunk:
            known[x] = None
        for b in r.json()["results"]["bindings"]:
            known[b["item"]["value"].rsplit("/", 1)[1]] = b["l"]["value"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(known, f, ensure_ascii=False, indent=0, sort_keys=True)
    return known


def wikidata_of(prop, qids):
    """Values of a Wikidata property by QID, cached per property (<prop>-of.json)."""
    path = os.path.join(CACHE, "wikidata", prop + "-of.json")
    known = load(path) if os.path.exists(path) else {}
    todo = sorted(q for q in qids if q not in known)
    for i in range(0, len(todo), 500):  # WDQS query size
        chunk = todo[i:i + 500]
        q = "SELECT ?item ?v WHERE { VALUES ?item { %s } ?item wdt:%s ?v }" % (" ".join("wd:" + x for x in chunk), prop)
        r = S.post("https://query.wikidata.org/sparql", data={"query": q},
                   headers={"Accept": "application/sparql-results+json"}, timeout=120)
        r.raise_for_status()
        for x in chunk:
            known[x] = []
        for b in r.json()["results"]["bindings"]:
            known[b["item"]["value"].rsplit("/", 1)[1]].append(b["v"]["value"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(known, f, ensure_ascii=False, indent=0, sort_keys=True)
    return known


def qid(key, found):
    if key in QID_OVERRIDE:
        return QID_OVERRIDE[key]
    if not found:
        print(f"WARNING no Wikidata item for {key}: add it to QID_OVERRIDE")
        return None
    if len(found) > 1:
        print(f"note: {key} has several Wikidata items {sorted(found)}, keeping the lowest")
    return min(found, key=lambda q: int(q[1:]))


# GeoNames ADM1 id of an ISO 3166-2 code that a.-c. (above) do not find or get wrong.
# Taiwan: GeoNames still has the old provinces as ADM1 (Taiwan, Fukien) and the special municipalities Taipei and Takao.
ADM1_OVERRIDE = {
    "TW-TPE": "7280290",  # Taipei
}


def pv(prop_id, value, url=None):
    out = OrderedDict([("@type", "PropertyValue"), ("propertyID", prop_id), ("value", value)])
    if url:
        out["url"] = url
    return out


def geonames_pv(gid):
    return pv("https://bioregistry.io/registry/geonames", f"geonames:{gid}", f"https://www.geonames.org/{gid}")


def gid_of(iri):
    return iri.rstrip("/").rsplit("/", 1)[1]


def wikidata_pv(q):
    return pv("https://registry.identifiers.org/registry/wikidata", f"wikidata:{q}", f"https://www.wikidata.org/wiki/{q}")


def wikidata_ids(node, q):
    """City: the Wikidata item as sameAs and as the last identifier."""
    if q:
        node["sameAs"] = {"@id": WD + q}
        node["identifier"] = node.get("identifier", []) + [wikidata_pv(q)]
    return node


def geonames_ids(node, q, gid):
    """Country or AdministrativeArea (Wikidata @id): GeoNames as sameAs and first identifier, Wikidata last."""
    if gid:
        node["identifier"].insert(0, geonames_pv(gid))
    if q:
        node["identifier"].append(wikidata_pv(q))
    if gid:
        node["sameAs"] = {"@id": GEONAMES.format(gid)}
    return node


# Nodes of the reference. With --affiliations its cities and countries are not computed again.
KNOWN = {n["@id"] for f in glob.glob(os.path.join(PLACES, "**", "*.json"), recursive=True)
         for n in load(f).get("@graph", [])} if args.affiliations else set()


def write(path, nodes, key=None):
    """Merge into the reference file: the nodes of this run replace theirs, the other nodes of the file are kept.
    key: sort order of the merged nodes (default: this run's nodes first, then the kept ones)."""
    old = load(path)["@graph"] if os.path.exists(path) else []
    ids = {n["@id"] for n in nodes}
    nodes = nodes + [n for n in old if n["@id"] not in ids]
    if key:
        nodes.sort(key=key)
    if not nodes or json.loads(json.dumps(nodes)) == old:
        return
    added = len(ids - {n["@id"] for n in old})
    print(("would write " if args.dry_run else "write ") + os.path.relpath(path, REPO) + (f" (+{added})" if added else ""))
    if not args.dry_run:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(OrderedDict([("@context", "https://schema.org"), ("@graph", nodes)]), f, ensure_ascii=False, indent=2)
            f.write("\n")


# Cities of the organizations: name and coordinates from the city files, else the organization records, else ROR.
city = OrderedDict()
for f in sorted(glob.glob(os.path.join(CITIES, "*.json"))):
    for c in load(f)["@graph"]:
        city[c["@id"]] = {"name": c["name"], "lat": c["latitude"], "lng": c["longitude"]}
def org_records():
    """The organization records of <organizations>/data (sub-folders included, not the dot-folders), not its catalogue files."""
    return sorted(f for f in glob.glob(os.path.join(ORGS, "**", "*.json"), recursive=True)
                  if not os.path.basename(f).startswith("organizations-")
                  and not any(p.startswith(".") for p in os.path.relpath(f, ORGS).split(os.sep)))


area_of = {}
# With --affiliations the organization cities are already in the reference: skip them (no ROR cache needed).
for f in [] if args.affiliations else org_records():
    o = load(f)
    rid = o["@id"].rsplit("/", 1)[1]
    # Each City is described by its own ROR location; a City ROR does not list (a Wikidata headquarters) is read from GeoNames below.
    ror_loc = {str(x["geonames_id"]): x["geonames_details"] for x in load(os.path.join(CACHE, "ror", rid + ".json")).get("locations", [])}
    for l in o.get("location", []):
        g = ror_loc.get(str(l.get("@id", "")).rstrip("/").rsplit("/", 1)[-1])
        if l.get("@type") == "City" and g:
            city.setdefault(l["@id"], {"name": l.get("name") or g["name"], "lat": l.get("latitude", g["lat"]),
                                       "lng": l.get("longitude", g["lng"])})
            code = ror_iso_3166_2(g)
            prev = area_of.setdefault(l["@id"], (g["country_code"], code))
            if prev != (g["country_code"], code):
                print(f"WARNING {l['@id']} is in {prev} and {(g['country_code'], code)} ({o['@id']}): keeping the first")

# Other cities: of the affiliations (OrganizationRole owner location, parsed from the raw strings) and of the Places
# (containedInPlace, e.g. an event venue). Name and coordinates from GeoNames cities1000, area from its GeoNames ADM1.
records = (sorted(f for d in args.affiliations for f in glob.glob(os.path.join(d, "*.json"))) if args.affiliations else
           sorted([f for d in args.sources for f in glob.glob(os.path.join(d, "**", "*.json"), recursive=True)]
                  + org_records()))
aff_countries = set()  # IRIs of the Country references (affiliations)
def place_refs(doc):
    """City and Country nodes (references) anywhere in a JSON-LD document."""
    if isinstance(doc, dict):
        if doc.get("@type") in ("City", "Country") and "@id" in doc:
            yield doc
        for v in doc.values():
            yield from place_refs(v)
    elif isinstance(doc, list):
        for v in doc:
            yield from place_refs(v)


for f in records:
    for l in place_refs(load(f)):
        iri = l.get("@id", "")
        if l.get("@type") == "Country" and iri not in KNOWN:
            aff_countries.add(iri)
        if l.get("@type") != "City" or iri in area_of or iri in KNOWN:
            continue
        g = geonames_city(iri.rstrip("/").rsplit("/", 1)[1])
        if not g:
            print(f"WARNING {iri} ({os.path.relpath(f, REPO)}) is not in GeoNames cities1000: add it by hand")
            continue
        city.setdefault(iri, {"name": g["name"], "lat": g["lat"], "lng": g["lng"]})
        area_of[iri] = (g["cc"], "geonames:" + g["admin1"] if g["admin1"] else None)

rows = gazetteer()[1]
for iri in sorted(i for i in aff_countries if not cc_of_country(i)):
    print(f"WARNING affiliation country {iri} is not a known country: skipped")
countries = {cc for cc, _ in area_of.values()} | {cc_of_country(i) for i in aff_countries if cc_of_country(i)}
first_level = [s for s in iso("iso_3166-2")["3166-2"] if "parent" not in s and s["code"] not in ALSO_COUNTRY]
country_iso = {c["alpha_2"]: c for c in iso("iso_3166-1")["3166-1"]}
# Overseas territories (see TERRITORY_OVERRIDE) of the countries: ISO 3166-2 code -> ISO 3166-1 code.
q_country = {q: cc for cc, qs in wikidata("P297", country_iso).items() for q in qs if cc in geonames_country_iris()}
codes = [s["code"] for s in first_level if s["code"][:2] in countries]
area_qid = wikidata("P300", codes)
territory = {c: TERRITORY_OVERRIDE.get(c) or next(
    (q_country[q] for q in ([QID_OVERRIDE[c]] if c in QID_OVERRIDE else area_qid[c]) if q_country.get(q, c[:2]) != c[:2]), None)
    for c in codes}
territory = {c: t for c, t in territory.items() if t}
parent_of = {t: c[:2] for c, t in territory.items()}
territory_codes = defaultdict(list)  # ISO 3166-1 code -> its ISO 3166-2 codes (same Wikidata item)
for c, t in sorted(territory.items()):
    if c not in TERRITORY_OVERRIDE:
        territory_codes[t].append(c)
countries = sorted(countries | set(parent_of))
for iri, (cc, code) in list(area_of.items()):
    if code in territory:  # a ROR subdivision code of a territory (US-PR)
        area_of[iri] = (territory[code], None)
subdivisions = [s for s in first_level if s["code"][:2] in countries and s["code"] not in territory]
iso_codes = {s["code"] for s in subdivisions}
for iri, (cc, code) in area_of.items():
    if code and not code.startswith("geonames:") and code not in iso_codes:
        print(f"WARNING {iri}: {code} is not an ISO 3166-2 first-level code: add it to ROR_ISO_ALIAS in affiliation_place.py")
area_qid = wikidata("P300", iso_codes)
country_qid = wikidata("P297", countries)
city_qid = wikidata("P1566", [gid_of(iri) for iri in city])
c_qids = {cc: qid(cc, country_qid[cc]) for cc in countries}
a_qids = {s["code"]: qid(s["code"], area_qid[s["code"]]) for s in subdivisions}
# Names: English Wikidata label, else the iso-codes name (local language, "Name [Other name]").
label = labels([q for q in list(c_qids.values()) + list(a_qids.values()) if q])

# GeoNames ADM1 of each ISO 3166-2 code (a.-d. in the module docstring).
adm1, adm1_names = {}, defaultdict(dict)  # "CC.code" -> ADM1 id; CC -> normalised name -> ADM1 id
for line in open(os.path.join(WORK_CACHE, "geonames", "admin1CodesASCII.txt"), encoding="utf-8"):
    f = line.rstrip("\n").split("\t")
    if f[0][:2] in countries:
        adm1[f[0]] = f[3]
        for n in (f[1], f[2]):
            adm1_names[f[0][:2]][norm(n)] = f[3]
adm1_ids = set(adm1.values())
qid_adm1 = defaultdict(set)  # Wikidata QID -> GeoNames ADM1 ids (P1566)
for g, qs in wikidata("P1566", adm1_ids).items():
    if g in adm1_ids:
        for q in qs:
            qid_adm1[q].add(g)
item_gids = wikidata_of("P1566", [q for q in a_qids.values() if q])
found = defaultdict(list)  # GeoNames ADM1 id -> [(rank: 0 override or a., 1 b., 2 c., ISO 3166-2 code)]
for s in subdivisions:
    code, cc, q = s["code"], s["code"][:2], a_qids[s["code"]]
    names = {norm(re.sub(r"\s*\[.*\]$", "", s["name"])), norm((q and label[q]) or "")}
    for rank, hit in ((0, [ADM1_OVERRIDE[code]] if code in ADM1_OVERRIDE else []),
                      (0, sorted(qid_adm1.get(q, ()), key=int)),
                      (1, [rows[g]["admin1"] for g in item_gids.get(q, [])
                           if g in rows and rows[g]["cc"] == cc and rows[g]["admin1"]]),
                      (2, [adm1_names[cc][n] for n in sorted(names) if n in adm1_names[cc]])):
        if hit:
            found[hit[0]].append((rank, code))
            break
# One ISO 3166-2 code per GeoNames area: the best rank, unless several codes share it (a province that b. finds for
# each of its cities, Taiwan): then none.
area_gid = {}  # ISO 3166-2 code -> GeoNames ADM1 id
for g, hits in found.items():
    best = [c for r, c in hits if r == min(hits)[0]]
    if len(best) == 1:
        area_gid[best[0]] = g
    for r, c in hits:
        if area_gid.get(c) != g:
            print(f"note: {c} shares GeoNames area {g} with {', '.join(x for _, x in hits if x != c)}: no sameAs")
for s in subdivisions:
    if s["code"] not in area_gid and all(s["code"] not in [c for _, c in h] for h in found.values()):
        print(f"note: {s['code']} {s['name']} has no GeoNames first-level area: no sameAs")
code_of = {g: c for c, g in area_gid.items()}  # GeoNames ADM1 id -> ISO 3166-2 code
# City area: the ROR ISO 3166-2 code when it has a Wikidata item, else the area of the GeoNames ADM1 of the city.
for iri, (cc, code) in list(area_of.items()):
    if code and a_qids.get(code):
        continue
    g = code[9:] if code and code.startswith("geonames:") else rows.get(gid_of(iri), {}).get("admin1")
    area_of[iri] = (cc, code_of.get(g))
    if code and g not in code_of:
        print(f"WARNING {iri}: no AdministrativeArea for {code}, linked to the country")

def country_node_iri(cc):
    """Wikidata IRI of a Country, else (no Wikidata item) its GeoNames IRI."""
    return WD + c_qids[cc] if c_qids.get(cc) else geonames_country_iris()[cc]


for cc in countries:
    c_iri = country_node_iri(cc)
    if not c_qids[cc]:
        print(f"WARNING Country {cc} has no Wikidata item: GeoNames @id {c_iri}")
    c = country_iso.get(cc, {})
    # ISO 3166-1 alpha-2, alpha-3 and numeric (the id of Vega/D3 world maps such as world-110m)
    ids = [pv(WD + "P297", cc)]
    ids += [pv(WD + p, c[k]) for p, k in (("P298", "alpha_3"), ("P299", "numeric")) if c.get(k)]
    q = c_qids[cc]
    ids += [pv(WD + "P300", code) for code in territory_codes[cc]]
    node = OrderedDict([("@type", "Country"), ("@id", c_iri), ("name", (q and label[q]) or c["name"])])
    if cc in parent_of:
        node["containedInPlace"] = {"@id": country_node_iri(parent_of[cc])}
    node["identifier"] = ids
    nodes = [geonames_ids(node, q, gid_of(geonames_country_iris()[cc]) if q else None)]
    area_iri = {}
    for s in sorted((s for s in subdivisions if s["code"][:2] == cc and a_qids[s["code"]]), key=lambda s: s["code"]):
        q, g = a_qids[s["code"]], area_gid.get(s["code"])
        area_iri[s["code"]] = WD + q
        nodes.append(geonames_ids(OrderedDict([
            ("@type", "AdministrativeArea"), ("@id", WD + q),
            ("name", label[q] or re.sub(r"\s*\[.*\]$", "", s["name"])),
            ("containedInPlace", {"@id": c_iri}),
            ("identifier", [pv(WD + "P300", s["code"])])]), q, g))
    write(os.path.join(OUT_AREAS, cc + ".json"), nodes)

    # A City is containedInPlace its area (if any) and every Country above it (its own, then the country of a
    # territory): the Country is one hop away, so queries need no containedInPlace+ (a costly path, see queries.md).
    countries_up = [c_iri] + ([country_node_iri(parent_of[cc])] if cc in parent_of else [])
    cities = []
    for iri in sorted((i for i, (k, _) in area_of.items() if k == cc), key=lambda i: city[i]["name"]):
        gid = gid_of(iri)
        c = city[iri]
        area = area_iri.get(area_of[iri][1])
        node = OrderedDict([("@type", "City"), ("@id", iri), ("name", c["name"]),
                            ("latitude", c["lat"]), ("longitude", c["lng"]),
                            ("containedInPlace", [{"@id": p} for p in ([area] if area else []) + countries_up]),
                            ("identifier", [geonames_pv(gid)])])
        cities.append(wikidata_ids(node, qid(f"geonames:{gid}", city_qid[gid])))
    write(os.path.join(OUT_CITIES, cc + ".json"), cities, key=lambda n: (n["name"], n["@id"]))

# The catalogue of the places (PLACES-CATALOG) and the records of the places follow every merge.
if not args.dry_run:
    import build_place_catalog
    build_place_catalog.main()
