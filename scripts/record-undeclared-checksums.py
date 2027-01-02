"""Record which files Metabolomics Workbench lists without a checksum.

    python scripts/record-undeclared-checksums.py ST004850 ST004892
    python scripts/record-undeclared-checksums.py --catalog <catalog.sqlite>      every study with such a file
    python scripts/record-undeclared-checksums.py --check ST004850                 reads and compares, writes nothing

Metabolomics Workbench states an MD5 beside most of its archives and none beside many of its newer ones.
The gate's SUM-1 refuses a file that comes without a checksum, because a lost declaration looks the same.
This program reads the study's own download page and writes one row per raw archive the page lists without
a checksum into scripts/undeclared-checksums.tsv: its address, the size the page states and the day it was
read. SUM-1 accepts exactly those files, as a warning, where the download has that size.

It reads web pages and, with --catalog, the Catalog read-only. It downloads no raw data. A row whose file
the page now gives a checksum for is removed and named: the Catalog should then be refreshed, so that the
download is compared with it. A page that cannot be read changes nothing and is reported.
"""

from __future__ import annotations

import argparse
import html
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

REPOSITORY = "metabolomics_workbench"
REGISTER = Path(__file__).resolve().parent / "undeclared-checksums.tsv"
COLUMNS = ("repository", "accession", "file_name", "url", "stated_size", "read_on")
BASE = "https://www.metabolomicsworkbench.org"
PAGE = BASE + "/data/DRCCStudySummary.php?Mode=SetupRawDataDownload&StudyID={accession}"
ENTRY = re.compile(
    r'<a\s+href=["\'](?P<href>[^"\']+)["\'][^>]*>(?P<name>[^<]+)</a>(?:\s*<b>\((?P<size>[^)]*)\)</b>)?'
    r'(?:\s*\(Checksum:\s*(?P<checksum>[a-fA-F0-9]+)\s*\))?',
    re.IGNORECASE,
)
ACCESSION = re.compile(r"ST\d{6}")
# The same list carries results tables and metadata documents. They are no input of an analysis.
DOCUMENTS = (".txt", ".csv", ".tsv", ".json", ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf",
             ".htm", ".html")


def listed_files(text: str, accession: str) -> list[dict]:
    """The raw files of one study a download page lists: name, address, stated size, checksum ("" for none)."""
    found = []
    for match in ENTRY.finditer(text):
        url = urllib.parse.urljoin(BASE + "/data/", html.unescape(match["href"]))
        if "/studydownload/" not in url.casefold() or accession.casefold() not in url.casefold():
            continue
        if url.casefold().endswith(DOCUMENTS) or match["name"].strip().casefold().endswith(DOCUMENTS):
            continue
        found.append({"file_name": html.unescape(match["name"]).strip(), "url": url,
                      "stated_size": (match["size"] or "").strip(), "checksum": (match["checksum"] or "").lower()})
    return found


def read_register(path: Path) -> dict[str, dict]:
    if not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or tuple(lines[0].split("\t")) != COLUMNS:
        raise SystemExit(f"{path} is not a register with the columns {', '.join(COLUMNS)}.")
    rows = [dict(zip(COLUMNS, line.split("\t"), strict=True)) for line in lines[1:] if line.strip()]
    return {row["url"]: row for row in rows}


def updated(rows: dict[str, dict], accession: str, files: list[dict], read_on: str) -> tuple[dict, list[str], list[str]]:
    """The register after one page: (rows, addresses added, addresses removed because a checksum is stated now).

    A file without a stated size is not recorded: nothing would then say that a download is that file. A
    recorded file the page no longer lists is left as it was read.
    """
    rows, added, removed = dict(rows), [], []
    for item in files:
        url = item["url"]
        if item["checksum"]:
            if rows.pop(url, None) is not None:
                removed.append(url)
            continue
        if not item["stated_size"]:
            continue
        row = {"repository": REPOSITORY, "accession": accession, "file_name": item["file_name"], "url": url,
               "stated_size": item["stated_size"], "read_on": read_on}
        if any("\t" in value or "\n" in value for value in row.values()):
            raise SystemExit(f"{accession}: a file name or address holds a tab or a line break.")
        if rows.get(url, {}).get("stated_size") != row["stated_size"]:
            added.append(url)
            rows[url] = row
    return rows, added, removed


def write_register(path: Path, rows: dict[str, dict]) -> None:
    ordered = sorted(rows.values(), key=lambda row: (row["accession"], row["url"]))
    text = "\n".join(["\t".join(COLUMNS), *("\t".join(row[key] for key in COLUMNS) for row in ordered)]) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


def catalog_accessions(database: Path) -> list[str]:
    """The Workbench studies of which the Catalog holds a file without a checksum."""
    connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=60)
    try:
        return [row[0] for row in connection.execute(
            "SELECT DISTINCT s.accession FROM raw_file r JOIN analysis_unit a ON a.unit_id = r.unit_id "
            "JOIN study s ON s.study_id = a.study_id WHERE s.repository = ? AND TRIM(COALESCE(r.checksum, '')) = '' "
            "ORDER BY s.accession", (REPOSITORY,))]
    finally:
        connection.close()


def fetch(accession: str) -> tuple[str, str, str]:
    """(accession, page, problem). Three attempts, and a pause after each page."""
    problem = ""
    for _attempt in range(3):
        try:
            request = urllib.request.Request(PAGE.format(accession=accession), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=60) as response:
                text = response.read().decode("utf-8", errors="replace")
            time.sleep(0.5)
            return accession, text, ""
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            problem = str(error)
            time.sleep(3)
    return accession, "", problem


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("accessions", nargs="*")
    parser.add_argument("--catalog", type=Path, help="take the studies from this Catalog, opened read-only")
    parser.add_argument("--register", type=Path, default=REGISTER)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if the register would change, 3 if a page was not read")
    arguments = parser.parse_args(argv)
    accessions = sorted({*arguments.accessions, *(catalog_accessions(arguments.catalog) if arguments.catalog else [])})
    if not accessions or any(not ACCESSION.fullmatch(item) for item in accessions):
        parser.error("name Workbench studies (ST004850) or give --catalog")
    rows = read_register(arguments.register)
    read_on = datetime.now(timezone.utc).date().isoformat()
    added, removed, unread, unsized = [], [], [], []
    with ThreadPoolExecutor(4) as pool:
        for accession, text, problem in pool.map(fetch, accessions):
            files = listed_files(text, accession)
            if problem or not files:
                unread.append(f"{accession}: {problem or 'the page lists no file'}")
                continue
            unsized += [item["url"] for item in files if not item["checksum"] and not item["stated_size"]]
            rows, new, gone = updated(rows, accession, files, read_on)
            added += new
            removed += gone
    print(f"{len(accessions)} studies read, {len(added)} files recorded, {len(removed)} removed, "
          f"{len(rows)} in the register")
    for url in removed:
        print(f"  a checksum is stated now, refresh the Catalog: {url}")
    for url in unsized:
        print(f"  neither a checksum nor a size is stated, not recorded: {url}")
    for line in unread:
        print(f"  not read: {line}")
    if arguments.check:
        return 1 if added or removed else 3 if unread else 0
    if added or removed:
        write_register(arguments.register, rows)
    return 3 if unread else 0


if __name__ == "__main__":
    sys.exit(main())
