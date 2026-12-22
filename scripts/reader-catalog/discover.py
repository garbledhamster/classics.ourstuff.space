"""Queue exact, attributed full-work pairs from the reading-plan inventory."""
import argparse
from pathlib import Path
import re
import time
from xml.etree import ElementTree

from auto_boundaries import unique_anchor
from inventory import normalize, normalize_title
from sources import (MIRROR, archive_url, fetch, gutenberg_body, gutenberg_id, matches_gutenberg,
                     project, read, recording_sections, roman, save)

HERE = Path(__file__).resolve().parent
NS = {"dc": "http://purl.org/dc/terms/", "pg": "http://www.gutenberg.org/2009/pgterms/",
      "marc": "http://id.loc.gov/vocabulary/relators/"}


def eligible_recordings(item):
    if any(assignment["selection"] for assignment in item["assignments"]):
        return []
    pinned = item.get("gutenberg_link")
    owner = normalize(item["author"])
    result = []
    for record in item["librivox_candidates"]:
        authors = {
            normalize(" ".join((row["first_name"], row["last_name"])).split("(", 1)[0])
            for row in record.get("authors", [])
        }
        title = re.sub(r"\s*\(version\s+\d+\)\s*$", "", record["title"], flags=re.I)
        ebook = gutenberg_id(record.get("url_text_source"))
        if record["language"] == "English" and owner in authors and (
            normalize_title(title) == normalize_title(item["title"])
            and ebook and (not pinned or ebook == str(pinned))
        ):
            result.append(record)
    return result


def display_name(name):
    parts = name.split(", ", 1)
    return " ".join(reversed(parts))


def body_section(title, work):
    label = re.sub(r"^\d+\s+", "", normalize_title(title))
    return bool(
        label == normalize_title(work) or re.fullmatch(r"\d+", label)
        or re.match(r"^(?:part |chapter |book |act |scene |section |canto |prologue\b|epilogue\b)", label)
    )


def text_catalog(root, summary, ebook):
    path = fetch(f"{MIRROR}{ebook}/pg{ebook}.rdf", root / "sources" / f"pg{ebook}.rdf", 1024**2)
    doc = ElementTree.parse(path).find("pg:ebook", NS)
    if doc is None or doc.findtext("dc:rights", namespaces=NS) != "Public domain in the USA.":
        raise ValueError("Project Gutenberg does not explicitly mark this edition public domain in the US")
    if normalize_title(doc.findtext("dc:title", namespaces=NS)) != normalize_title(summary["title"]):
        raise ValueError("The Gutenberg edition title differs from the assigned work")
    creator = doc.findtext("dc:creator/pg:agent/pg:name", namespaces=NS)
    if not creator or normalize(display_name(creator.split("(", 1)[0].strip())) != normalize(summary["author"]):
        raise ValueError("The Gutenberg edition author differs from the assigned work")
    translator = doc.findtext("marc:trl/pg:agent/pg:name", namespaces=NS)
    return {"key": f"{summary['author']}|{summary['title']}".lower(), "selection": "",
            "title": summary["title"], "author": summary["author"],
            "translator": display_name(translator) if translator else None}


def candidate(root, summary, matches, edition):
    sources = {gutenberg_id(record["url_text_source"]) for record in matches}
    if len(sources) != 1:
        raise ValueError("Multiple attributed Gutenberg editions require a selection")
    ebook = int(sources.pop())
    kind = text_catalog(root, summary, ebook)
    options = []
    for match in matches:
        record = project(int(match["id"]), root)
        if not matches_gutenberg(record["url_text_source"], ebook):
            continue
        sections = record["sections"]
        if not sections or any(section.get("language") != "English" or len(section["readers"]) != 1 for section in sections):
            continue
        if not all(body_section(section["title"], summary["title"]) for section in sections):
            continue
        readers = {section["readers"][0]["display_name"] for section in sections}
        if len(readers) != 1:
            continue
        numbers = [int(section["section_number"]) for section in sections]
        if numbers != list(range(numbers[0], numbers[0] + len(numbers))):
            continue
        for section in sections:
            archive_url(section["listen_url"])
        options.append((record, readers.pop(), len(sections), numbers[0]))
    preferred = [option for option in options if option[1] == "Bob Neufeld"]
    if len(preferred or options) != 1:
        raise ValueError("No unique eligible solo recording. Keep alternative performances for review")
    recording, reader, count, first = (preferred or options)[0]
    return {"edition": edition, "title": recording["title"], "number": 1,
            "gutenberg": ebook, "librivox": int(recording["id"]), "expectedTracks": count,
            "firstTrack": first, "reader": reader,
            "auto": {"label": summary["title"], "scopeEnd": None, "catalog": kind}}


def collection_candidate(root, summary, edition, excluded):
    """Accept one whole work inside a collection only with a cited exact row."""
    records = summary.get("other_recordings_citing_linked_edition", [])
    if not records or not summary.get("gutenberg_link"):
        raise ValueError("No collection cites the assigned Gutenberg text")
    ebook = int(summary["gutenberg_link"])
    kind = text_catalog(root, summary, ebook)
    options = []
    for raw in records:
        if str(raw["id"]) in excluded:
            continue
        record = project(int(raw["id"]), root)
        for section in record.get("sections", []):
            readers = section["readers"]
            if (normalize_title(section["title"]) != normalize_title(summary["title"]) or
                    section.get("language") != "English" or len(readers) != 1):
                continue
            entry = {"edition": edition, "title": record["title"], "recordedTitle": section["title"],
                     "collection": True, "number": 1, "gutenberg": ebook, "librivox": int(record["id"]),
                     "reader": readers[0]["display_name"], "expectedTracks": 1,
                     "firstTrack": int(section["section_number"]),
                     "auto": {"label": summary["title"], "scopeEnd": None, "catalog": kind}}
            try:
                recording_sections(record, entry, root)
                archive_url(section["listen_url"])
            except ValueError:
                continue
            options.append(entry)
    preferred = [entry for entry in options if entry["reader"] == "Bob Neufeld"]
    if len(preferred or options) != 1:
        raise ValueError("No unique collection row verifies the work and exact text")
    return (preferred or options)[0]


def book_number(label):
    if label.isdecimal():
        return int(label)
    return next((number for number in range(1, 101) if roman(number) == label.upper()), None)


def book_range(selection):
    match = re.fullmatch(r"books?\s+(\d+|[ivxlc]+)(?:\s*[-–]\s*(\d+|[ivxlc]+))?", selection, re.I)
    if match:
        first, last = book_number(match[1]), book_number(match[2] or match[1])
        if first and last and first <= last <= 100:
            return first, last
    raise ValueError("No automatic source method for this exact selection")


def book_tracks(sections, first, last):
    selected = []
    labels = {}
    for section in sections:
        match = re.fullmatch(r"book (\d+|[ivxlc]+)(?: part (\d+))?", normalize(section["title"]))
        number = book_number(match[1]) if match else None
        if number is not None and first <= number <= last:
            selected.append(section)
            labels.setdefault(number, []).append(int(match[2]) if match[2] else None)
    if list(labels) != list(range(first, last + 1)):
        raise ValueError("The recording does not label every assigned book in order")
    for parts in labels.values():
        if parts != [None] and parts != list(range(1, len(parts) + 1)):
            raise ValueError("The recorded parts are not consecutive")
    numbers = [int(section["section_number"]) for section in selected]
    if numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        raise ValueError("The assigned audio tracks are not contiguous")
    return selected


def numbered_candidate(root, work, selection, records, edition):
    first, last = book_range(selection)
    options = []
    for source in records:
        ebook = int(gutenberg_id(source["url_text_source"]))
        record = project(int(source["id"]), root)
        if not matches_gutenberg(record["url_text_source"], ebook):
            continue
        try:
            selected = book_tracks(record["sections"], first, last)
            readers = {reader["display_name"] for section in selected for reader in section["readers"]}
            if len(readers) != 1 or any(len(section["readers"]) != 1 or section.get("language") != "English"
                                         for section in selected):
                continue
            for section in selected:
                archive_url(section["listen_url"])
            kind = text_catalog(root, work, ebook)
            body = gutenberg_body(ebook, root)
            headings = list(re.finditer(r"(?im)^book[ \t]+(\d+|[ivxlc]+)\.?[ \t]*$", body))
            wanted = [m for m in headings if (book_number(m[1]) or 0) in range(first, last + 2)]
            if [book_number(m[1]) for m in wanted] != list(range(first, last + 2)):
                continue
            start, end = (unique_anchor(body, m.start()) for m in (wanted[0], wanted[-1]))
            if not start or not end:
                continue
        except ValueError:
            continue
        options.append({"edition": edition, "title": record["title"], "number": 1, "gutenberg": ebook,
                        "librivox": int(record["id"]), "expectedTracks": len(selected), "trackSlice": len(selected),
                        "firstTrack": int(selected[0]["section_number"]), "reader": readers.pop(),
                        "auto": {"label": selection, "scopeStart": start, "scopeEnd": end,
                                 "catalog": {**kind, "selection": selection}}})
    preferred = [entry for entry in options if entry["reader"] == "Bob Neufeld"]
    if len(preferred or options) != 1:
        raise ValueError("No unique edition with numbered audio and unambiguous text boundaries")
    return (preferred or options)[0]


def discover(root, limit):
    inventory = root / "inventory.json"
    if not inventory.exists():
        return
    defaults = read(HERE / "editions.json")
    queue = read(HERE / "continuous-queue.json")
    reserved = {*defaults, "apology", *(item["edition"] for item in queue)}
    path = root / "discovery.json"
    statuses = read(path) if path.exists() else {}
    now = int(time.time())
    for summary in read(inventory):
        edition = normalize_title(summary["title"]).replace(" ", "-")
        matches = eligible_recordings(summary)
        if not matches or edition in reserved or limit == 0 or not re.fullmatch(r"[a-z0-9-]+", edition):
            continue
        reserved.add(edition)
        if statuses.get(edition, {}).get("recheck", 0) > now:
            continue
        limit -= 1
        try:
            entry = candidate(root, summary, matches, edition)
        except (OSError, ValueError, ElementTree.ParseError) as error:
            statuses[edition] = {"reason": str(error)[:280], "recheck": now + 86400}
        else:
            statuses[edition] = {"queue": entry, "recheck": now + 86400 * 30}
            print(f"Discovered exact authorized source pair: {edition}, LibriVox {entry['librivox']}, Gutenberg {entry['gutenberg']}")
    save(path, statuses)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--limit", type=int, choices=range(1, 9), default=2)
    args = parser.parse_args()
    discover(args.root, args.limit)
