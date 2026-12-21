"""Queue exact, attributed full-work pairs from the reading-plan inventory."""
import argparse
from pathlib import Path
import re
import time
from xml.etree import ElementTree

from inventory import normalize, normalize_title
from sources import MIRROR, archive_url, fetch, matches_gutenberg, project, read, save

HERE = Path(__file__).resolve().parent
NS = {"dc": "http://purl.org/dc/terms/", "pg": "http://www.gutenberg.org/2009/pgterms/",
      "marc": "http://id.loc.gov/vocabulary/relators/"}


def eligible_recordings(item):
    if not item.get("gutenberg_link") or any(assignment["selection"] for assignment in item["assignments"]):
        return []
    owner = normalize(item["author"])
    result = []
    for record in item["librivox_candidates"]:
        authors = {
            normalize(" ".join((row["first_name"], row["last_name"])).split("(", 1)[0])
            for row in record.get("authors", [])
        }
        title = re.sub(r"\s*\(version\s+\d+\)\s*$", "", record["title"], flags=re.I)
        if record["language"] == "English" and owner in authors and (
            normalize_title(title) == normalize_title(item["title"])
            and matches_gutenberg(record.get("url_text_source"), item["gutenberg_link"])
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


def candidate(root, summary, matches, edition):
    ebook = int(summary["gutenberg_link"])
    path = fetch(f"{MIRROR}{ebook}/pg{ebook}.rdf", root / "sources" / f"pg{ebook}.rdf", 1024**2)
    doc = ElementTree.parse(path).find("pg:ebook", NS)
    if doc is None or doc.findtext("dc:rights", namespaces=NS) != "Public domain in the USA.":
        raise ValueError("Project Gutenberg does not explicitly mark this edition public domain in the US")
    if normalize_title(doc.findtext("dc:title", namespaces=NS)) != normalize_title(summary["title"]):
        raise ValueError("The Gutenberg edition title differs from the assigned work")
    translator = doc.findtext("marc:trl/pg:agent/pg:name", namespaces=NS)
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
    kind = {"key": f"{summary['author']}|{summary['title']}".lower(), "selection": "",
            "title": summary["title"], "author": summary["author"],
            "translator": display_name(translator) if translator else None}
    return {"edition": edition, "title": recording["title"], "number": 1,
            "gutenberg": ebook, "librivox": int(recording["id"]), "expectedTracks": count,
            "firstTrack": first, "reader": reader,
            "auto": {"label": summary["title"], "scopeEnd": None, "catalog": kind}}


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
