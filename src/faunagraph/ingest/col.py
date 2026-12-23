"""Downloads the Catalogue of Life (CC BY 4.0), a scientific list of the world's species.

It is the main source: the family tree and the lists of species come from here.
"""

import zipfile
from collections.abc import Callable
from pathlib import Path

import duckdb
import httpx

from faunagraph.ingest.files import atomic_path, write_json

URL = "https://download.catalogueoflife.org/col/latest_coldp.zip"
# Table -> the columns that are kept. The archive also holds references and museum specimens.
TABLES = {
    "NameUsage": ["ID", "parentID", "status", "scientificName", "rank", "extinct"],
    "VernacularName": ["taxonID", "name", "language"],
    "Distribution": ["taxonID", "areaID", "area", "gazetteer", "establishmentMeans"],
    "SpeciesInteraction": ["taxonID", "relatedTaxonScientificName", "type"],
}


def download(folder: Path, log: Callable[[str], None] = print) -> Path:
    """About 1 GB. A broken download continues where it stopped."""
    target = folder / "coldp.zip"
    if target.exists():
        log("Catalogue of Life is already downloaded")
        return target
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / "coldp.zip.part"
    for _ in range(50):
        have = partial.stat().st_size if partial.exists() else 0
        try:
            with httpx.stream(
                "GET", URL, headers={"Range": f"bytes={have}-"}, follow_redirects=True, timeout=60
            ) as response:
                response.raise_for_status()
                mode = "ab" if response.status_code == 206 else "wb"
                with partial.open(mode) as out:
                    for chunk in response.iter_bytes(1 << 20):
                        out.write(chunk)
            break
        except httpx.HTTPError as error:
            log(f"The download stopped ({type(error).__name__}). Continuing.")
    if (broken := zipfile.ZipFile(partial).testzip()) is not None:
        raise RuntimeError(f"The Catalogue of Life file is damaged at {broken}.")
    partial.replace(target)
    return target


def convert(archive: Path, folder: Path, log: Callable[[str], None] = print) -> None:
    """Unpack the needed tables into small Parquet files."""
    with zipfile.ZipFile(archive) as source:
        for table, columns in TABLES.items():
            target = folder / f"{table}.parquet"
            if target.exists():
                continue
            text = Path(source.extract(f"{table}.tsv", folder / "tmp"))
            chosen = ", ".join(f'"col:{name}" AS {name}' for name in columns)
            with duckdb.connect(config={"memory_limit": "2GB"}) as db, atomic_path(target) as path:
                db.execute(
                    f"COPY (SELECT {chosen} FROM read_csv(?, delim='\t', header=true, quote='',"  # noqa: S608
                    " escape='', all_varchar=true, max_line_size=20000000))"
                    f" TO '{path.as_posix()}' (FORMAT parquet, COMPRESSION zstd)",
                    [text.as_posix()],
                )
            text.unlink()
            log(f"{table}: ready")
        about = source.read("metadata.yaml").decode("utf-8").splitlines()
    keep = ("doi:", "version:", "issued:", "title:", "license:")
    write_json(
        folder / "about.json",
        dict(line.split(": ", 1) for line in about if line.startswith(keep) and ": " in line),
    )
