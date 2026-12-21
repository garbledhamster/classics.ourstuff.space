"""Produce a ranked source-discovery inventory, never an edition approval."""
import argparse
import csv
from pathlib import Path
import re
import time
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlencode

from sources import API, MIRROR, fetch, gutenberg_id, read, save


def normalize(value):
    expanded = unicodedata.normalize("NFKD", value or "")
    return " ".join("".join(c if c.isalnum() else " " for c in expanded
                            if not unicodedata.combining(c)).lower().split())


def normalize_title(value):
    return re.sub(r"^(?:the|an|a) ", "", normalize(value))


def catalogue(root, refresh):
    source = root / "sources"
    pg_file = source / "gutenberg-catalog.csv"
    lv_dir = source / "librivox-catalog"
    if refresh:
        fetch(MIRROR + "feeds/pg_catalog.csv", pg_file, 48 * 1024**2)
        offset = 0
        while True:
            path = lv_dir / f"{offset:05}.json"
            if not path.exists() and offset:
                time.sleep(2)
            query = {"format": "json", "limit": 500, "offset": offset,
                     "fields": "{id,title,authors,language,url_text_source,url_librivox}"}
            try:
                fetch(API + urlencode(query), path, 12 * 1024**2)
            except HTTPError as error:
                if error.code != 404 or offset == 0:
                    raise
                break
            books = read(path).get("books", [])
            if len(books) < 500:
                break
            offset += 500
    pg = {}
    if pg_file.exists():
        with pg_file.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row.get("Language") == "en" and row.get("Type") == "Text":
                    pg.setdefault(normalize_title(row["Title"]), []).append({
                        "id": row["Text#"], "title": row["Title"], "authors": row["Authors"]})
    lv = {}
    lv_by_ebook = {}
    for path in sorted(lv_dir.glob("*.json")):
        for row in read(path).get("books", []):
            if row.get("language") == "English":
                title = re.sub(r"\s*\((?:version|dramatic reading)\b.*\)\s*$", "", row["title"], flags=re.I)
                lv.setdefault(normalize_title(title), []).append(row)
                source_id = ebook_id(row.get("url_text_source"))
                if source_id:
                    lv_by_ebook.setdefault(source_id, []).append(row)
    return pg, lv, lv_by_ebook


def ebook_id(url):
    return gutenberg_id(url)


def catalog_inventory(repo, root, refresh):
    pg, lv, lv_by_ebook = catalogue(root, refresh)
    plan = read(repo / "data" / "bookclub.json")
    source_rows = read(repo / "data" / "library.json")
    links = {}
    for row in source_rows:
        source_id = ebook_id(row.get("sourceUrl"))
        if source_id:
            links[(normalize(row.get("author")), normalize(row.get("title")))] = source_id
    works = {}
    for year in plan["years"]:
        for reading in year["readings"]:
            for entry in reading["works"]:
                author, title = reading["author"], entry["title"]
                key = normalize(author), normalize(title)
                candidates = normalize_title(title)
                row = works.setdefault(key, {
                    "author": author, "title": title, "assignments": [],
                    "gutenberg_link": links.get(key), "gutenberg_candidates": pg.get(candidates, []),
                    "librivox_candidates": lv.get(candidates, []),
                })
                row["assignments"].append({
                    "year": year["year"], "order": reading["order"], "selection": entry.get("selection") or "",
                })
    result = list(works.values())
    for row in result:
        row["recordings_citing_gutenberg"] = [
            {"recording": record["id"], "ebook": identifier}
            for record in row["librivox_candidates"] if (identifier := ebook_id(record.get("url_text_source")))
        ]
        row["state"] = "needs-edition-review" if row["librivox_candidates"] and (
            row["gutenberg_link"] or row["gutenberg_candidates"] or row["recordings_citing_gutenberg"]) else "needs-source-discovery"
        book_id = row["gutenberg_link"]
        row["recording_of_linked_edition"] = [
            record["id"] for record in row["librivox_candidates"]
            if book_id and ebook_id(record.get("url_text_source")) == book_id
        ]
        # Anthologies and separately published volumes may cite the same ebook
        # under another title. Report these for selection review only.
        row["other_recordings_citing_linked_edition"] = [
            record for record in lv_by_ebook.get(book_id, [])
            if record["id"] not in row["recording_of_linked_edition"]
        ]
    save(root / "inventory.json", result)
    print(f"{len(result)} distinct works and {sum(len(x['assignments']) for x in result)} assignments indexed.")
    print(f"{sum(x['state']=='needs-edition-review' for x in result)} works have title matches and a Gutenberg candidate or attribution.")
    print(f"{sum(bool(x['recording_of_linked_edition']) for x in result)} have a recording that cites the existing Gutenberg link.")
    print(f"{sum(bool(x['other_recordings_citing_linked_edition']) for x in result)} also have title variants or collections citing that link.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--fetch-catalogs", action="store_true")
    args = parser.parse_args()
    catalog_inventory(args.repo, args.root, args.fetch_catalogs)
