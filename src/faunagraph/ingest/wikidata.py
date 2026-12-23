"""Downloads facts about every animal from Wikidata (CC0) through the public QLever service.

Each query is saved as its own file, so a restart only repeats the query that was running.
The service gives every client a limited amount of query time. When it asks us to wait, we wait.
"""

import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

ENDPOINT = "https://qlever.cs.uni-freiburg.de/api/wikidata"
PREFIXES = """
PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX wikibase: <http://wikiba.se/ontology#>
"""
ANIMALS, BREED = "Q729", "Q38829"
IS_TAXON = f"?s wdt:P171* wd:{ANIMALS} ."
IS_BREED = f"?s wdt:P31/wdt:P279* wd:{BREED} ."

# Wikidata does not place these in the animal family tree, so `build` attaches them by hand.
PETS = {"Q144": "dog", "Q146": "cat", "Q830": "cattle", "Q7368": "sheep", "Q726": "horse"}
IS_PET = f"VALUES ?s {{ {' '.join(f'wd:{qid}' for qid in PETS)} }}"

# Relation name -> (Wikidata properties, node type at the far end)
THING_RELATIONS = {
    "LIVES_IN": (("P183", "P9714"), "Place"),
    "HAS_HABITAT": (("P2974",), "Habitat"),
    "EATS": (("P1034",), "Food"),
}
THING_PATH = "|".join(
    ["wdt:P141", "wdt:P105"]
    + [f"wdt:{prop}" for props, _ in THING_RELATIONS.values() for prop in props]
)
IS_THING = f"{{ SELECT DISTINCT ?s WHERE {{ ?t wdt:P171* wd:{ANIMALS} . ?t {THING_PATH} ?s }} }}"


@dataclass(frozen=True)
class Query:
    name: str
    body: str


def _facts(name: str, subject: str, pattern: str) -> Query:
    return Query(name, f"SELECT DISTINCT ?s ?o WHERE {{ {subject} {pattern} }}")


def _label(name: str, subject: str, predicate: str, language: str) -> Query:
    return _facts(name, subject, f'?s {predicate} ?o . FILTER(LANG(?o) = "{language}")')


QUERIES: list[Query] = [
    _facts("parent", IS_TAXON, "?s wdt:P171 ?o ."),
    _facts("taxon_scientific", IS_TAXON, "?s wdt:P225 ?o ."),
    # The Catalogue of Life ID, which joins the two sources.
    _facts("taxon_col", IS_TAXON, "?s wdt:P10585 ?o ."),
    _facts("taxon_rank", IS_TAXON, "?s wdt:P105 ?o ."),
    _facts("taxon_status", IS_TAXON, "?s wdt:P141 ?o ."),
    _facts("taxon_picture", IS_TAXON, "?s wdt:P18 ?o ."),
    _facts("breed_kind", IS_BREED, "?s wdt:P31 ?o ."),
    _facts("breed_picture", IS_BREED, "?s wdt:P18 ?o ."),
    _facts("breed_origin", IS_BREED, "?s wdt:P495 ?o ."),
    _facts("pet_picture", IS_PET, "?s wdt:P18 ?o ."),
    _label("taxon_common", IS_TAXON, "wdt:P1843", "en"),
    *(
        _facts(f"rel_{name}_{prop}", IS_TAXON, f"?s wdt:{prop} ?o .")
        for name, (props, _) in THING_RELATIONS.items()
        for prop in props
    ),
    _label("thing_label_en", IS_THING, "rdfs:label", "en"),
    _label("thing_label_mul", IS_THING, "rdfs:label", "mul"),
    _label(
        "origin_label_en",
        f"{{ SELECT DISTINCT ?s WHERE {{ {IS_BREED.replace('?s', '?t')} ?t wdt:P495 ?s }} }}",
        "rdfs:label",
        "en",
    ),
]
for _group, _subject in (("taxon", IS_TAXON), ("breed", IS_BREED), ("pet", IS_PET)):
    QUERIES.append(_label(f"{_group}_label_en", _subject, "rdfs:label", "en"))
    QUERIES.append(_label(f"{_group}_alias", _subject, "skos:altLabel", "en"))
    QUERIES.append(_facts(f"{_group}_popularity", _subject, "?s wikibase:sitelinks ?o ."))
# "mul" holds names that are the same in every language, such as scientific names.
QUERIES.append(_label("breed_label_mul", IS_BREED, "rdfs:label", "mul"))

ENTITY = re.compile(r"<http://www\.wikidata\.org/entity/(Q\d+)>")
PICTURE = re.compile(r"<http://commons\.wikimedia\.org/wiki/Special:FilePath/([^>]+)>")
LITERAL = re.compile(r'"(.*)"(?:@[\w-]+|\^\^<[^>]+>)?')
ESCAPES = {"n": "\n", "t": "\t", "r": "\r"}
PLAIN = re.compile(r"[-+]?\d+(\.\d+)?([eE][-+]?\d+)?|-?\d{4,}-\d\d-\d\d(T[\d:.]+Z?)?")
# Unknown values, and word entries, which are not animals.
UNKNOWN = re.compile(
    r"<http://www\.wikidata\.org/entity/[LP][^>]+>|_:\S+|<http://www\.wikidata\.org/\.well-known/genid/[^>]*>|"
)


class BadResponseError(RuntimeError):
    """The service sent something that is not a complete result."""


def parse_value(raw: str) -> str | None:
    """An entity ID, text or number. None means Wikidata records the value as unknown."""
    if match := ENTITY.fullmatch(raw):
        return match[1]
    if match := PICTURE.fullmatch(raw):
        return match[1]
    if match := LITERAL.fullmatch(raw):
        return re.sub(r"\\(.)", lambda m: ESCAPES.get(m[1], m[1]), match[1])
    if PLAIN.fullmatch(raw):
        return raw
    if UNKNOWN.fullmatch(raw):
        return None
    raise BadResponseError(f"Unexpected value in the result: {raw[:80]!r}")


def parse_rows(lines: Iterator[str]) -> Iterator[tuple[str, str]]:
    if next(lines, "").rstrip("\r\n") != "?s\t?o":
        raise BadResponseError("The result does not start with the expected header.")
    for line in lines:
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) != 2:
            raise BadResponseError(f"Unexpected line in the result: {line[:80]!r}")
        subject, value = parse_value(parts[0]), parse_value(parts[1])
        if subject and value:
            yield subject, value


def _save(rows: Iterator[tuple[str, str]], path: Path) -> int:
    schema = pa.schema([("s", pa.string()), ("o", pa.string())])
    count = 0
    with pq.ParquetWriter(path, schema) as writer:
        batch: list[tuple[str, str]] = []
        for row in rows:
            batch.append(row)
            if len(batch) == 100_000:
                count += _write(writer, batch, schema)
        count += _write(writer, batch, schema)
    return count


def _write(writer: pq.ParquetWriter, batch: list[tuple[str, str]], schema: pa.Schema) -> int:
    columns = [[row[0] for row in batch], [row[1] for row in batch]]
    writer.write_table(pa.table(columns, schema=schema))
    size = len(batch)
    batch.clear()
    return size


def fetch(
    client: httpx.Client,
    query: Query,
    target: Path,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
    attempts: int = 5,
) -> int:
    from faunagraph.ingest.files import atomic_path

    failures = 0
    while True:
        try:
            with client.stream(
                "POST",
                ENDPOINT,
                data={"query": PREFIXES + query.body},
                headers={"Accept": "text/tab-separated-values"},
            ) as response:
                if response.status_code == 429:
                    wait = min(int(response.headers.get("Retry-After", "60")), 3600) + 1
                    log(f"{query.name}: the service asked us to wait {wait}s")
                    sleep(wait)
                    continue
                response.raise_for_status()
                with atomic_path(target) as path:
                    count = _save(parse_rows(response.iter_lines()), path)
                    if count == 0:
                        raise BadResponseError("The result is empty.")
                return count
        except (httpx.HTTPError, BadResponseError) as error:
            failures += 1
            if failures >= attempts:
                raise
            log(f"{query.name}: {type(error).__name__}: {error}. Trying again.")
            sleep(5 * 2**failures)


def download_facts(folder: Path, log: Callable[[str], None] = print) -> None:
    missing = [query for query in QUERIES if not (folder / f"{query.name}.parquet").exists()]
    log(f"Facts: {len(QUERIES) - len(missing)} of {len(QUERIES)} files already saved")
    with httpx.Client(
        timeout=httpx.Timeout(300, connect=20),
        follow_redirects=True,
        headers={"User-Agent": "faunagraph/0.1 (portfolio dataset build)"},
    ) as client:
        for query in missing:
            start = time.perf_counter()
            count = fetch(client, query, folder / f"{query.name}.parquet", log=log)
            log(f"{query.name}: {count:,} rows in {time.perf_counter() - start:.1f}s")
