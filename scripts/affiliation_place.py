#!/usr/bin/env python3
"""City and country of a raw affiliation string, as a GeoNames City IRI and a Wikidata Country IRI
(the OrganizationRole pattern of the OpenFacility mapping patterns).

The ROR organization of an affiliation can be a head office in another city (CNRS -> Paris, Max Planck Society -> Munich).
The raw string usually names the real city ('…, 71 Avenue des Martyrs, F-38043 Grenoble'): place_of() reads it.
1. Split the string on ',', ';', ' - ', parentheses and new lines.
2. Country: a country name in a segment, a postal prefix ('F-38043', 'CH-1015'), else the countries of the parent RORs
   (<organizations>/data/**/*.json).
3. City: from the last segment back, a segment (postal codes, 'Cedex', 'BP 48' removed) equal to a GeoNames name or
   alternate name in that country. Inside a segment with a postal code, also its word runs ('Amiens F-80039 Cedex 1').
   The first segment is never read: it names the institution ('Lund University', 'Graz University of Technology').
   The city of a parent ROR wins when the string names it ('Saint-Aubin, 91192 Gif-sur-Yvette' -> Saint-Aubin).
   Ties: main name first, then (France) the département of the postal code, then the population.
No match -> None: the city stays the one of the ROR organization, never copied onto the affiliation.
4. Country (always, when known): the country of the city, else the one the string names, else the one of a parent ROR
   (local caches only: <organizations>/data, <cache>/harvest/ror, and the caches a caller adds with
   add_ror_countries(), e.g. the institutions of the works a profile's harvester has cached).
   Wikidata IRI from the Country nodes of the places files, else the Wikidata P297 cache of harvest_places.py.
Gazetteer: GeoNames cities1000, admin1 codes and country info (CC BY 4.0), downloaded once to <cache>/geonames.
Paths: <places> is this project (openfacility-core-data-places), <organizations> the sibling openfacility-core-data-organizations,
<cache> and <dist> the workspace's .cache and dist; see openfacility-core scripts/lib/openfacility_workspace.py.

Usage:
    python affiliation_place.py --test
    python affiliation_place.py --apply <facility>/examples/*-publications/*.json
--apply sets owner[].location (City, Country) on the affiliations of the files (in place) and prints the affiliations
with no country. No network access: only the GeoNames dump is downloaded, once, when it is not in the cache.
"""
import glob, io, json, os, re, sys, unicodedata, zipfile
from collections import OrderedDict, defaultdict
import requests

sys.path.insert(0, os.path.join(os.environ.get("OPENFACILITY_CORE") or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "openfacility-core"), "scripts", "lib"))
from openfacility_workspace import CACHE as WORK_CACHE, DIST, repo

ORGANIZATIONS = os.path.join(repo("organizations"), "data")
PLACES = os.path.join(repo("places"), "data")

CACHE = os.path.join(WORK_CACHE, "geonames")
HARVEST = os.path.join(WORK_CACHE, "harvest")

# ROR (GeoNames) subdivision codes that iso-codes spells differently.
ROR_ISO_ALIAS = {"GT-GU": "GT-01"}


def ror_iso_3166_2(geonames_details):
    """ISO 3166-2 first-level code of a ROR location ('FR-ARA'), or None when ROR has no subdivision.
    ROR country_subdivision_code is already the ISO 3166-2 suffix ('ARA', 'HH', 'PA')."""
    g = geonames_details
    if not g.get("country_subdivision_code"):
        return None
    code = f"{g['country_code']}-{g['country_subdivision_code']}"
    return ROR_ISO_ALIAS.get(code, code)
WD = "http://www.wikidata.org/entity/"
DUMP = "https://download.geonames.org/export/dump/"
GEONAMES = "https://sws.geonames.org/{}/"

# Country names that GeoNames countryInfo does not give.
COUNTRY_ALIAS = {"usa": "US", "u s a": "US", "united states of america": "US", "uk": "GB", "u k": "GB",
                 "england": "GB", "scotland": "GB", "wales": "GB", "northern ireland": "GB", "great britain": "GB",
                 "pr china": "CN", "p r china": "CN", "people s republic of china": "CN", "czech republic": "CZ",
                 "korea": "KR", "republic of korea": "KR", "south korea": "KR", "russia": "RU",
                 "russian federation": "RU", "the netherlands": "NL", "holland": "NL", "deutschland": "DE",
                 "italia": "IT", "espana": "ES", "schweiz": "CH", "suisse": "CH", "osterreich": "AT",
                 "belgique": "BE", "belgie": "BE", "sverige": "SE", "danmark": "DK", "norge": "NO", "polska": "PL",
                 "taiwan roc": "TW", "republic of china": "TW", "turkiye": "TR", "iran": "IR", "viet nam": "VN"}
# Postal prefixes used in addresses ('F-38043', 'D-91056', 'CH-1015').
POSTAL_PREFIX = {"F": "FR", "D": "DE", "I": "IT", "CH": "CH", "A": "AT", "B": "BE", "E": "ES", "S": "SE", "DK": "DK",
                 "N": "NO", "NL": "NL", "PL": "PL", "CZ": "CZ", "SK": "SK", "H": "HU", "L": "LU", "P": "PT",
                 "FI": "FI", "SF": "FI", "GR": "GR", "IL": "IL"}
CITY_STATE = {"SG": "1880252", "MC": "2993458"}  # the country name is the city

PREFIXED = re.compile(r"\b(%s)\s?-\s?(\d{3,6})\b" % "|".join(sorted(POSTAL_PREFIX, key=len, reverse=True)))
POSTCODE = re.compile(r"\b\d{2}\s\d{3}\b|\b\d{2}-\d{3}\b|\b\d{3}\s\d{2}\b|\b\d{4}\s?[A-Z]{2}\b|\b\d{3,6}\b"
                      r"|\b[A-Z]{1,2}\d[A-Z\d]?\s\d[A-Z]{2}\b")
NOISE = re.compile(r"\b(cedex|bp|cs|po box|p o box)\b(\s*\d+)?|\S+@\S+", re.I)

_gaz = None  # (index, rows, countries, admin1)
_ror_cc = None  # ROR IRI -> country code
_country = None  # country code -> Wikidata IRI
_geonames_country = None  # country code -> GeoNames IRI
_cc_of = None  # Country IRI (Wikidata or GeoNames) -> country code


def norm(s):
    s = unicodedata.normalize("NFKD", s.replace("ß", "ss"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _file(name):
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        os.makedirs(CACHE, exist_ok=True)
        r = requests.get(DUMP + (name.replace(".txt", ".zip") if name == "cities1000.txt" else name), timeout=300)
        r.raise_for_status()
        if name == "cities1000.txt":
            zipfile.ZipFile(io.BytesIO(r.content)).extract(name, CACHE)
        else:
            open(path, "wb").write(r.content)
    return open(path, encoding="utf-8")


def gazetteer():
    """(country, normalised name) -> [geonames ids], GeoNames rows by id, country names, admin1 ids. Loaded once."""
    global _gaz
    if _gaz:
        return _gaz
    index, rows, countries, admin1 = defaultdict(list), {}, {}, {}
    for line in _file("countryInfo.txt"):
        if not line.startswith("#"):
            f = line.rstrip("\n").split("\t")
            countries[norm(f[4])] = f[0]
    countries.update(COUNTRY_ALIAS)
    for line in _file("admin1CodesASCII.txt"):
        f = line.rstrip("\n").split("\t")
        admin1[f[0]] = f[3]
    for line in _file("cities1000.txt"):
        f = line.rstrip("\n").split("\t")
        gid, cc = f[0], f[8]
        rows[gid] = {"id": gid, "name": f[1], "ascii": f[2], "lat": float(f[4]), "lng": float(f[5]), "cc": cc, "fcode": f[7],
                     "admin1": admin1.get(f"{cc}.{f[10]}"), "admin2": f[11], "pop": int(f[14] or 0),
                     "main": {norm(f[1]), norm(f[2])}}
        names = {norm(f[1]), norm(f[2])}
        # alternate names, without codes (airport 'GNO', 'SXD'), non-Latin scripts and the short ones of 3 characters
        # or fewer ('Tum' of Thum, DE: it would take the TUM of "TUM School of ..., Garching" for a city); the main
        # names are always indexed
        names |= {norm(a) for a in f[3].split(",") if a and not (a.isupper() and len(a) <= 4) and len(norm(a)) > 3
                  and sum(c.isascii() for c in a) > len(a) / 2}
        for n in names:
            if len(n) > 2:
                index[(cc, n)].append(gid)
    _gaz = (index, rows, countries, admin1)
    return _gaz


def city(gid):
    """GeoNames row of a city id: name, lat, lng, cc, admin1 (GeoNames id of its first-level area)."""
    return gazetteer()[1].get(gid)


def segments(raw):
    return [s.strip(" .") for s in re.split(r"[,;()\n]|\s[-–]\s", raw) if s.strip(" .")]


def ror_records():
    """ROR IRI -> (country code, GeoNames City IRI) of its full record, and City IRI -> names (city files).
    Country code: of the City in GeoNames cities1000, else of the cached ROR record."""
    orgs, names = {}, defaultdict(set)
    rows = gazetteer()[1]
    for f in glob.glob(os.path.join(ORGANIZATIONS, "**", "*.json"), recursive=True):
        o = json.load(open(f, encoding="utf-8"))
        if "@id" not in o:  # not an organization (organizations-records.json: an @graph of records)
            continue
        iri = next((l["@id"] for l in o.get("location", []) if l.get("@type") == "City"), None)
        row = iri and rows.get(iri.rstrip("/").rsplit("/", 1)[1])
        cc = row["cc"] if row else None
        ror = os.path.join(HARVEST, "ror", o["@id"].rsplit("/", 1)[1] + ".json")
        if not cc and os.path.exists(ror):
            cc = ((load(ror).get("locations") or [{}])[0].get("geonames_details") or {}).get("country_code")
        orgs[o["@id"]] = (cc, iri)
    for f in glob.glob(os.path.join(PLACES, "cities", "*.json")):
        for c in json.load(open(f, encoding="utf-8"))["@graph"]:
            names[c["@id"]].add(norm(c["name"]))
    return orgs, names


_ror = None


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


_EXTRA_ROR_COUNTRIES = []


def add_ror_countries(source):
    """Add a fallback for the country of a ROR organization: source() yields (ROR IRI, alpha-2 code) pairs from
    another local cache (e.g. the institutions of the works a profile's harvester has cached, in <cache>/harvest).
    Read once, after the organization records and the ROR responses, when a country is first needed."""
    if source not in _EXTRA_ROR_COUNTRIES:
        _EXTRA_ROR_COUNTRIES.append(source)


def ror_country():
    """ROR IRI -> ISO 3166-1 alpha-2 code, from local files only: the organization records, the cached ROR responses
    and the sources added with add_ror_countries()."""
    global _ror_cc
    if _ror_cc is None:
        _ror_cc = {iri: cc for iri, (cc, _) in ror_records()[0].items() if cc}
        for f in glob.glob(os.path.join(HARVEST, "ror", "*.json")):
            g = (load(f).get("locations") or [{}])[0].get("geonames_details", {})
            if g.get("country_code"):
                _ror_cc.setdefault("https://ror.org/" + os.path.basename(f)[:-5], g["country_code"])
        for source in _EXTRA_ROR_COUNTRIES:
            for iri, cc in source():
                if iri and cc:
                    _ror_cc.setdefault(iri, cc)
    return _ror_cc


def geonames_country_iris():
    """Alpha-2 code -> GeoNames IRI of every country of GeoNames countryInfo."""
    global _geonames_country
    if _geonames_country is None:
        _geonames_country = {}
        for line in _file("countryInfo.txt"):
            if not line.startswith("#"):
                f = line.rstrip("\n").split("\t")
                _geonames_country[f[0]] = GEONAMES.format(f[16])
    return _geonames_country


def country_iris():
    """Alpha-2 code -> Wikidata IRI of the Country, from local files only: the Country nodes of the places files,
    else the Wikidata P297 cache of harvest_places.py (lowest QID, as qid() there)."""
    global _country
    if _country is None:
        _country = {}
        for f in sorted(glob.glob(os.path.join(PLACES, "administrative-areas", "*.json"))
                        + glob.glob(os.path.join(DIST, "*", "administrative-areas", "*.json"))):
            for n in load(f)["@graph"]:
                if n.get("@type") == "Country" and n["@id"].startswith(WD):
                    for i in n.get("identifier", []):
                        if i.get("propertyID") == WD + "P297":
                            _country.setdefault(i["value"], n["@id"])
        p297 = os.path.join(HARVEST, "wikidata", "P297.json")
        for k, v in (load(p297) if os.path.exists(p297) else {}).items():
            if v:
                _country.setdefault(k, WD + min(v, key=lambda q: int(q[1:])))
    return _country


def country_iri(cc):
    """Wikidata IRI of the Country of an alpha-2 code, None when unknown."""
    return country_iris().get(cc)


def cc_of_country(iri):
    """Alpha-2 code of a Country IRI, Wikidata or GeoNames; None when unknown."""
    global _cc_of
    if _cc_of is None:
        _cc_of = {v: k for d in (geonames_country_iris(), country_iris()) for k, v in d.items()}
    return _cc_of.get(iri)


def locations(city_iri, cc):
    """owner location: the City (if any), then the Country (if its Wikidata IRI is known)."""
    out = [OrderedDict([("@type", "City"), ("@id", city_iri)])] if city_iri else []
    c = cc and country_iri(cc)
    if c:
        out.append(OrderedDict([("@type", "Country"), ("@id", c)]))
    return out


def runs_of(words):
    """Word runs of a segment, longest first."""
    return [" ".join(words[i:i + k]) for k in range(len(words), 0, -1) for i in range(len(words) - k + 1)]


def place_of(raw, parents=()):
    """(GeoNames City IRI or None, alpha-2 country code or None) of a raw affiliation string.
    parents: the ROR IRIs the string resolves to. Country: of the city, else named in the string, else of a parent ROR."""
    ror_cc = next((ror_country()[p] for p in parents if p in ror_country()), None)
    if not raw:
        return None, ror_cc
    iri, named = city_of(raw, parents)
    row = iri and city(iri.rstrip("/").rsplit("/", 1)[1])
    return iri, (row["cc"] if row else None) or (named[0] if named else ror_cc)


def city_of(raw, parents=()):
    """(GeoNames City IRI or None, country codes named in the string). parents: the ROR IRIs the string resolves to."""
    global _ror
    if not raw:
        return None, []
    index, rows, countries, _ = gazetteer()
    if _ror is None:
        _ror = ror_records()
    orgs, city_names = _ror
    segs = segments(raw)
    found = []  # countries named in the string, last first
    for s in reversed(segs):
        n = norm(NOISE.sub(" ", POSTCODE.sub(" ", s)))
        if n in countries and countries[n] not in found:
            found.append(countries[n])
    for m in PREFIXED.finditer(raw):
        if POSTAL_PREFIX[m.group(1)] not in found:
            found.append(POSTAL_PREFIX[m.group(1)])
    named = list(found)
    if not found:
        found = list(OrderedDict.fromkeys(orgs[p][0] for p in parents if orgs.get(p, (None,))[0]))
    for cc in found:
        if cc in CITY_STATE and any(norm(s) in countries for s in segs):
            return GEONAMES.format(CITY_STATE[cc]), named
    cands = []  # (word runs, postal code, département) of each segment, from the last one back, the first left out
    for s in reversed(segs[1:]):
        post = re.search(r"\d{2}", PREFIXED.sub(r"\2", s))
        dept = post.group(0) if post and re.search(r"\d{5}|\d{2}\s\d{3}", PREFIXED.sub(r"\2", s)) else None
        words = norm(NOISE.sub(" ", POSTCODE.sub(" ", PREFIXED.sub(" ", s)))).split()
        if words and " ".join(words) not in countries:
            cands.append((runs_of(words), post, dept))
    # 1. the city of a parent ROR, named anywhere in the string
    for runs, _, _ in cands:
        for p in parents:
            iri = orgs.get(p, (None, None))[1]
            row = iri and rows.get(iri.rstrip("/").rsplit("/", 1)[1])
            if iri and set(runs) & (city_names[iri] | (row["main"] if row else set())):
                return iri, named
    # 2. a GeoNames city of the country: the whole segment, or a word run of an address segment (postal code)
    for runs, post, dept in cands:
        for run in (runs if post else runs[:1]):
            for cc in found:
                hits = [rows[g] for g in index.get((cc, run), [])]
                if hits:
                    best = max(hits, key=lambda r: (run in r["main"], cc == "FR" and r["admin2"] == dept,
                                                    r["fcode"] != "PPLX", r["pop"]))
                    return GEONAMES.format(best["id"]), named
    return None, named


def owners(doc):
    """Affiliation blank nodes (OrganizationRole owner) of a JSON-LD document."""
    if isinstance(doc, dict):
        if doc.get("@type") == "OrganizationRole":
            own = doc.get("owner", [])
            yield from (o for o in (own if isinstance(own, list) else [own]) if isinstance(o, dict))
        for v in doc.values():
            yield from owners(v)
    elif isinstance(doc, list):
        for v in doc:
            yield from owners(v)


def as_list(v):
    return v if isinstance(v, list) else [v] if v else []


def key(o):
    return o.get("name"), tuple(p.get("@id") for p in as_list(o.get("parentOrganization")) if isinstance(p, dict))


def with_location(o, locs):
    """Copy of an owner with location after name (after @type when it has no name); no location if locs is empty."""
    out = OrderedDict()
    for k, v in o.items():
        if k != "location":
            out[k] = v
        if locs and k == ("name" if "name" in o else "@type"):
            out["location"] = locs
    return out


def apply(path):
    """Set owner[].location (City, Country) on the affiliations of one file, keeping its layout.
    Returns (name, ROR IRIs, city, country code) of each distinct affiliation."""
    text = open(path, encoding="utf-8").read()
    doc = json.loads(text, object_pairs_hook=OrderedDict)
    plain = json.dumps(doc, ensure_ascii=False, indent=2) + "\n" == text
    found, places = [], {}
    for o in owners(doc):
        if key(o) not in places:
            city_iri, cc = place_of(o.get("name"), list(key(o)[1]))
            places[key(o)] = locations(city_iri, cc)
            found.append((o.get("name"), key(o)[1], city_iri, cc))
    if plain:  # generated file (indent 2): rewrite it
        def walk(d):
            if isinstance(d, dict):
                if d.get("@type") == "OrganizationRole" and d.get("owner"):
                    own = [with_location(o, places[key(o)]) if isinstance(o, dict) else o for o in as_list(d["owner"])]
                    d["owner"] = own if isinstance(d["owner"], list) else own[0]
                for v in d.values():
                    walk(v)
            elif isinstance(d, list):
                for v in d:
                    walk(v)
        walk(doc)
        text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    else:  # hand-written file: one compact line after the "name" line, replacing a compact location line
        by_name = {k[0]: v for k, v in places.items() if k[0]}
        lines = text.split("\n")
        for i in range(len(lines) - 1, -1, -1):
            m = re.match(r'^(\s*)"name": (".*?"),?$', lines[i])
            if not m or json.loads(m.group(2)) not in by_name:
                continue
            locs = by_name[json.loads(m.group(2))]
            if re.match(r'^\s*"location": \[.*\],?$', lines[i + 1]):
                if not lines[i + 1].endswith(","):  # it was the last key
                    lines[i] = lines[i].rstrip(",")
                del lines[i + 1]
            elif '"location"' in lines[i + 1]:
                print(f"WARNING {path}: multi-line location after {m.group(2)}: left as is")
                continue
            if not locs:
                continue
            ref = '"location": [%s]' % ", ".join(json.dumps(l, ensure_ascii=False) for l in locs)
            last = not lines[i].endswith(",")
            if last:
                lines[i] += ","
            lines.insert(i + 1, m.group(1) + ref + ("" if last else ","))
        text = "\n".join(lines)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return found


TESTS = [
    ("University of Erlangen-Nuremberg, Department of Biology, Staudtstr. 5, D-91056 Erlangen", [], "Erlangen"),
    ("Institut Laue-Langevin, 71 Avenue des Martyrs, F-38042 Grenoble", [], "Grenoble"),
    ("Institute of Biochemistry, Graz University of Technology, Graz, Austria", [], "Graz"),
    ("Weizmann Institute of Science, Rehovot, Israel", [], "Rehovot"),
    ("ALISTORE-ERI - Advanced Lithium Energy Storage Systems - ALISTORE-ERI (33 rue Saint-Leu - 80039 AMIENS CEDEX 1 - France)", [], "Amiens"),
    ("RS2E, Réseau Français sur le Stockage Electrochimique de l'Energie, FR CNRS #3459, Amiens F-80039 Cedex 1, France", [], "Amiens"),
    ("Fédération OSUG (Domaine universitaire, bâtiment OSUG-D\n122 rue de la piscine\n38 400 Saint Martin d’Hères - France)", [], "Saint-Martin-d'Hères"),
    ("Electron Spectrometry and Microscopy Laboratory (LSME), EPFL, Lausanne CH-1015, Switzerland", [], "Lausanne"),
    ("Department of Chemistry and Molecular Biology, University of Gothenburg, Gothenburg, Sweden. j.doe@gu.se", [], "Gothenburg"),
    ("Department of Interface Science, Fritz-Haber-Institute of the Max-Planck Society, Faradayweg 4-6, 14195 Berlin, Germany", [], "Berlin"),
    ("SOLEIL, L'Orme des Merisiers, Saint-Aubin, 91192 Gif-sur-Yvette, France", ["https://ror.org/01ydb3330"], "Saint-Aubin"),
    ("SSOLEIL - SOLEIL (L'Orme des Merisiers Saint-Aubin - BP 48 91192 GIF-sur-YVETTE CEDEX - France)", ["https://ror.org/01ydb3330"], "Saint-Aubin"),
    ("Empa, Laboratory for Mechanics of Materials and Nanostructures, Feuerwerkerstrasse 39, 3602 Thun, Switzerland", [], "Thun"),
    ("Technical University of Munich, TUM School of Natural Sciences Department of Physics Chair for Functional Materials  James-Franck-Str. 1 85748 Garching Germany", ["https://ror.org/02kkvpp62"], "Garching"),
    ("Lund University", ["https://ror.org/012a77v79"], None),
    ("Institut Laue-Langevin 71", ["https://ror.org/01xtjs520"], None),
]
# Country: of the city, else named in the string, else of a parent ROR.
COUNTRY_TESTS = [
    ("SOLEIL, L'Orme des Merisiers, Saint-Aubin, 91192 Gif-sur-Yvette, France", ["https://ror.org/01ydb3330"], "FR"),
    ("Department of Physics, Faculty of Sciences, Morocco", [], "MA"),
    ("Lund University", ["https://ror.org/012a77v79"], "SE"),
    (None, ["https://ror.org/01xtjs520"], "FR"),
    ("Some Institute", [], None),
]

if __name__ == "__main__":
    if sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--test"]:
        bad = 0
        for raw, parents, want in TESTS:
            iri, _ = place_of(raw, parents)
            row = city(iri.rstrip("/").rsplit("/", 1)[1]) if iri else None
            got = row["name"] if row else iri and ", ".join(_ror[1][iri])  # cities1000 misses small towns
            ok = norm(want or "") in ((row["main"] if row else _ror[1][iri]) if iri else {""})
            bad += not ok
            print(("ok  " if ok else "FAIL") + f" {got!s:22} {iri or ''}  {raw[:70]!r}")
        for raw, parents, want in COUNTRY_TESTS:
            got = place_of(raw, parents)[1]
            bad += got != want
            print(("ok  " if got == want else "FAIL") + f" {got!s:22} {country_iri(got) or ''}  {(raw or '')[:70]!r}")
        sys.exit(1 if bad else 0)
    elif sys.argv[1:2] == ["--apply"]:
        n = no_city = no_country = 0
        unknown = defaultdict(int)  # country codes with no Wikidata IRI
        for p in sys.argv[2:]:
            for raw, parents, city_iri, cc in apply(p):
                n += 1
                no_city += not city_iri
                if cc and not country_iri(cc):
                    unknown[cc] += 1
                if not (cc and country_iri(cc)):
                    no_country += 1
                    print(f"no country: {os.path.basename(p)}: {raw!r} {' '.join(parents)}")
        print(f"{n} affiliations: {n - no_city} with a city, {n - no_country} with a country")
        if unknown:
            print("country codes with no Wikidata IRI:", dict(unknown))
    else:
        sys.exit(__doc__)
