"""Fetch source editions and identify chapters without a hosted model."""
import json
from pathlib import Path
import re
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

MIRROR = "https://gutenberg.pglaf.org/cache/epub/"
API = "https://librivox.org/api/feed/audiobooks/?"
UA = "The Classics public-domain reader (classics.ourstuff.space)"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    temp.replace(path)


def fetch(url, target, max_bytes):
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".partial")
    try:
        with urlopen(Request(url, headers={"User-Agent": UA}), timeout=60) as response, temp.open("wb") as out:
            origin = urlparse(url).hostname
            final = urlparse(response.url)
            if final.scheme != "https" or not (final.hostname == origin or (
                origin == "archive.org" and final.hostname.endswith(".archive.org")
            )):
                raise ValueError("Source redirected outside its approved provider")
            declared = response.headers.get("Content-Length")
            size = 0
            while chunk := response.read(256 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError("Source exceeds the per-file download limit")
                out.write(chunk)
        if not size or (declared and size != int(declared)):
            raise ValueError("Source returned an empty or incomplete file")
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def project(book_id, root):
    path = root / "sources" / f"librivox-{book_id}.json"
    fetch(API + urlencode({"id": book_id, "extended": 1, "format": "json"}), path, 4 * 1024**2)
    row, = read(path)["books"]
    if row["id"] != str(book_id) or row["language"] != "English":
        raise ValueError("Wrong LibriVox edition or language")
    return row


def archive_url(raw):
    url = urlparse(raw)
    if url.hostname not in ("archive.org", "www.archive.org") or not re.fullmatch(
        r"/download/[\w.-]+/[\w% .()+,-]+\.mp3", url.path, flags=re.I
    ) or url.query or url.fragment:
        raise ValueError("The LibriVox track is outside the Internet Archive MP3 path")
    return "https://archive.org" + url.path.replace(" ", "%20")


def range_check(url):
    req = Request(url, headers={"User-Agent": UA, "Range": "bytes=0-255"})
    with urlopen(req, timeout=30) as response:
        final = urlparse(response.url)
        if final.scheme != "https" or not (
            final.hostname == "archive.org" or final.hostname.endswith(".archive.org")
        ):
            raise ValueError("Audio redirected outside the Internet Archive")
        if response.status != 206 or not response.headers.get("Content-Range", "").startswith("bytes 0-255/"):
            raise ValueError("Audio server did not honor the byte range")
        if len(response.read(256)) != 256:
            raise ValueError("Audio server returned an incomplete range")


def roman(number):
    result = ""
    for value, glyph in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        count, number = divmod(number, value)
        result += glyph * count
    return result


def paragraphs(raw):
    clean = re.sub(r"^\s*\[Illustration[^\[\]]*\]\s*$", "", raw, flags=re.M)
    return [" ".join(part.split()) for part in re.split(r"\n\s*\n", clean) if part.strip()]


def tracks(book, root):
    recording = project(book["librivox"], root)
    if not re.search(rf"/ebooks/{book['gutenberg']}(?:$|[/?#])", recording["url_text_source"]):
        raise ValueError("LibriVox does not attribute the exact configured Gutenberg edition")
    identifier = book["gutenberg"]
    text = fetch(f"{MIRROR}{identifier}/pg{identifier}.txt", root / "sources" / f"pg{identifier}.txt", 12 * 1024**2)
    text = text.read_text(encoding="utf-8-sig")
    _, begin, body = text.partition("*** START OF THE PROJECT GUTENBERG EBOOK ")
    body, end, _ = body.partition("*** END OF THE PROJECT GUTENBERG EBOOK ")
    if not begin or not end:
        raise ValueError("The Gutenberg file has missing start or end markers")
    body = body.split("\n", 1)[1]
    sections = recording["sections"]
    if book.get("recordedTitle"):
        sections = [track for track in sections if track["title"] == book["recordedTitle"]]
        if len(sections) != 1:
            raise ValueError("Cannot identify the exact assigned LibriVox section")
        first, last = book["start"], book["bodyEnd"]
        if body.count(first) != 1 or body.count(last) != 1:
            raise ValueError("The exact Gutenberg selection boundaries are ambiguous")
        chunks = [paragraphs(body[body.index(first):body.index(last)])]
        first_number = int(sections[0]["section_number"])
    else:
        has_front = book.get("front", True)
        front_start = body.index(book["start"]) if has_front else 0
        body_start = book.get("bodyStart")
        story = body[body.index(body_start, front_start):] if body_start else body
        if book.get("bodyEnd"):
            story = story[:story.index(book["bodyEnd"])]
        pattern = book.get("headings") or rf"^Chapter {book['number']}\.([IVXLCDM]+)\.[ \t]*$"
        headings = list(re.finditer(pattern, story, flags=re.M))
        if [m[1] for m in headings] != [roman(i) for i in range(1, len(headings)+1)]:
            raise ValueError("Gutenberg headings are not consecutive")
        if len(headings) + int(has_front) != len(sections):
            raise ValueError("The Gutenberg chapter and LibriVox track counts differ")
        chunks = []
        if has_front:
            front_end = body.index(book["frontEnd"], front_start) if book.get("frontEnd") else headings[0].start()
            chunks.append(paragraphs(body[front_start:front_end]))
        chunks += [paragraphs(story[head.start():headings[i+1].start() if i+1<len(headings) else len(story)])
                   for i, head in enumerate(headings)]
        first_number = 0 if has_front else 1
    for index, (section, content) in enumerate(zip(sections, chunks, strict=True)):
        if int(section["section_number"]) != index + first_number:
            raise ValueError("LibriVox track numbering changed")
        yield {
            "id": f"{book['number']}-{index:02}",
            "title": section["title"],
            "group": book["label"],
            "audio": archive_url(section["listen_url"]),
            "source": recording["url_librivox"],
            "reader": ", ".join(item["display_name"] for item in section["readers"]),
            "paragraphs": content,
        }
