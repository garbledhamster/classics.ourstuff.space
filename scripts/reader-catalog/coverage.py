"""Report assignment-by-assignment audiobook coverage from the public site."""
import argparse
import json
from urllib.request import Request, urlopen

ORIGIN = "https://classics.ourstuff.space/"
AGENT = "The Classics audiobook coverage check (classics.ourstuff.space)"


def read_live(path):
    request = Request(ORIGIN + path, headers={"User-Agent": AGENT, "Cache-Control": "no-cache"})
    with urlopen(request, timeout=25) as response:
        return json.load(response)


def assignments(plan, catalog, year):
    published = {(row["key"], row["selection"]): row for row in catalog}
    schedule = next(row for row in plan["years"] if row["year"] == year)
    for reading in schedule["readings"]:
        for work in reading["works"]:
            author, title = reading["author"], work["title"]
            selection = work.get("selection") or ""
            edition = published.get((f"{author}|{title}".lower(), selection))
            ready = len(edition["parts"]) if edition else 0
            expected = edition["expectedParts"] if edition else None
            state = "complete" if ready and ready == expected else "partial" if ready else "unverified"
            yield {"order": reading["order"], "author": author, "title": title, "selection": selection,
                   "status": state, "liveTracks": ready, "expectedTracks": expected,
                   "reader": ORIGIN + "?reader=" + edition["id"] if edition else None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, choices=range(1, 11), default=1)
    args = parser.parse_args()
    plan = read_live("data/bookclub.json")
    catalog = read_live("assets/reader/catalog.json")
    if not any(edition["id"] == "apology" for edition in catalog):
        apology = read_live("assets/reader/apology/v1/edition.json")
        if apology.get("audio") and apology.get("sections"):
            catalog.append({"key": "plato|apology", "selection": "", "id": "apology",
                            "parts": [apology], "expectedParts": 1})
    print(json.dumps({"year": args.year, "assignments": list(assignments(plan, catalog, args.year))},
                     ensure_ascii=True, indent=2))
