"""Export checked chapter JSON and the reader registry. MP3s never enter Git."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlparse

from sources import edition_recipe, read, save

HERE = Path(__file__).resolve().parent
PAGES_READER_BUDGET = 750 * 1024**2


def export(root, destination, edition_id, partial):
    recipe = edition_recipe(root, HERE / "editions.json", edition_id)
    edition_root = root / "editions" / edition_id
    status = read(edition_root / "status.json")
    ready = [{**row, "position": position} for position, row in enumerate(status) if "file" in row]
    if not ready:
        raise ValueError("No chapter has passed alignment checks")
    pending = sum(book.get("pendingTracks", 0) for book in recipe["books"])
    expected_parts = len(status) + pending + recipe.get("unmappedRecordings", 0)
    if len(ready) != expected_parts and not partial:
        raise ValueError("This edition is incomplete. A partial release must be deliberate.")
    text_sources = {
        book["label"]: f"https://www.gutenberg.org/ebooks/{book['gutenberg']}" for book in recipe["books"]
    }
    edition = {key: recipe[key] for key in ("key", "selection", "title", "author", "translator")}
    edition.update({"id": edition_id, "revision": "v1", "expectedParts": expected_parts, "parts": []})
    outputs = []
    for row in ready:
        filename = row["file"]
        if not re.fullmatch(r"\d+-\d+\.json", filename):
            raise ValueError("Unexpected chapter filename")
        content = read(edition_root / filename)
        audio = urlparse(content["audio"])
        if audio.scheme != "https" or audio.hostname != "archive.org" or not audio.path.startswith("/download/"):
            raise ValueError("Chapter must use an original Internet Archive MP3")
        metrics = content["metrics"]
        if metrics["coverage"] < .91 or metrics["longestGap"] > 50:
            raise ValueError("Chapter does not meet the alignment gate")
        if not content["sections"] or not 0 < content["speechEnd"] <= content["duration"]:
            raise ValueError("Chapter timing lies outside the recording")
        encoded = json.dumps(content, ensure_ascii=False, separators=(",", ":")) + "\n"
        version = sha256(encoded.encode()).hexdigest()[:16]
        edition["parts"].append({**row, "version": version, "textSource": text_sources[row["group"]]})
        outputs.append((destination / edition_id / edition["revision"] / filename, content))
    registry = destination / "catalog.json"
    current = read(registry) if registry.exists() else []
    current = [row for row in current if row["id"] != edition_id]
    outputs.append((registry, [*current, edition]))
    size = sum(p.stat().st_size for p in destination.rglob("*") if p.is_file())
    for path, content in outputs:
        if path.exists():
            size -= path.stat().st_size
        size += len(json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode()) + 1
    if size > PAGES_READER_BUDGET:
        raise ValueError("The planned Pages reader payload exceeds its 750 MiB budget")
    for path, content in outputs:
        save(path, content)
    print(f"Exported {len(ready)}/{expected_parts} tracks for {edition_id}. No audio binary exported.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("edition")
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args()
    export(args.root, args.destination, args.edition, args.allow_partial)
