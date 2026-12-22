"""Fetch source editions and identify chapters without a hosted model."""
from html.parser import HTMLParser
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


def edition_recipe(root, defaults, edition):
    generated = root / "generated-editions" / f"{edition}.json"
    return read(generated) if generated.exists() else read(defaults)[edition]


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


def gutenberg_id(url):
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or parsed.netloc.lower() not in ("gutenberg.org", "www.gutenberg.org"):
        return None
    parts = parsed.path.strip("/").split("/")
    if any(part in (".", "..") for part in parts):
        return None
    if len(parts) >= 2 and parts[0] in ("ebooks", "etext", "files"):
        number = parts[1]
    elif len(parts) >= 3 and parts[:2] == ["cache", "epub"]:
        number = parts[2]
    else:
        return None
    return number if re.fullmatch(r"[0-9]+", number) else None


def matches_gutenberg(url, identifier):
    return gutenberg_id(url) == str(identifier)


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


def gutenberg_body(identifier, root):
    text = fetch(f"{MIRROR}{identifier}/pg{identifier}.txt", root / "sources" / f"pg{identifier}.txt", 12 * 1024**2)
    text = text.read_text(encoding="utf-8-sig")
    _, begin, body = text.partition("*** START OF THE PROJECT GUTENBERG EBOOK ")
    body, end, _ = body.partition("*** END OF THE PROJECT GUTENBERG EBOOK ")
    if not begin or not end:
        raise ValueError("The Gutenberg file has missing start or end markers")
    return body.split("\n", 1)[1]


def split_recording_text(body, anchors, section_count):
    if len(anchors) != section_count + 1:
        raise ValueError("Supply start, every track boundary, and end for the exact text")
    offsets = []
    for index, phrase in enumerate(anchors):
        if phrase is None and index == section_count:
            offsets.append(len(body))
        elif not isinstance(phrase, str) or not phrase.strip() or body.count(phrase) != 1:
            raise ValueError("Each checked text boundary must occur once in the source")
        else:
            offsets.append(body.index(phrase))
    if any(left >= right for left, right in zip(offsets, offsets[1:])):
        raise ValueError("Checked text boundaries must follow recording order")
    chunks = [paragraphs(body[left:right]) for left, right in zip(offsets, offsets[1:])]
    if not all(chunks):
        raise ValueError("Each recording needs nonempty text between its boundaries")
    return chunks


class RecordingRows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.links = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.links = []
        if tag == "a" and self.links is not None:
            href = dict(attrs).get("href")
            if href:
                self.links.append(href.strip())

    def handle_endtag(self, tag):
        if tag == "tr" and self.links is not None:
            self.rows.append(self.links)
            self.links = None


def recording_sections(recording, book, root):
    sections = recording["sections"]
    title = book.get("recordedTitle")
    if title:
        sections = [section for section in sections if section["title"] == title]
        if len(sections) != 1:
            raise ValueError("Cannot identify the exact assigned LibriVox section")
    if book.get("collection"):
        url = urlparse(recording["url_librivox"])
        if not title or url.scheme != "https" or url.netloc not in ("librivox.org", "www.librivox.org"):
            raise ValueError("A collection recording requires one section on its official LibriVox page")
        path = root / "sources" / f"librivox-{recording['id']}.html"
        page = fetch(url.geturl(), path, 1024**2)
        parser = RecordingRows()
        parser.feed(page.read_text(encoding="utf-8"))
        rows = [row for row in parser.rows if sections[0]["listen_url"] in row]
        if len(rows) != 1 or {item for link in rows[0] if (item := gutenberg_id(link))} != {str(book["gutenberg"])}:
            raise ValueError("The exact LibriVox collection row has no unambiguous Gutenberg attribution")
    elif not matches_gutenberg(recording["url_text_source"], book["gutenberg"]):
        raise ValueError("LibriVox does not attribute the exact configured Gutenberg edition")
    if "trackSlice" in book:
        first, count = book["firstTrack"], book["trackSlice"]
        sections = [section for section in sections if first <= int(section["section_number"]) < first + count]
        if [int(section["section_number"]) for section in sections] != list(range(first, first + count)):
            raise ValueError("The assigned recording range has changed")
    return sections


def tracks(book, root):
    recording = project(book["librivox"], root)
    sections = recording_sections(recording, book, root)
    body = gutenberg_body(book["gutenberg"], root)
    if "trackBoundaries" in book:
        first_number = book["firstTrack"]
        pending = book.get("pendingTracks", 0)
        anchors = book["trackBoundaries"]
        if type(pending) is not int or not 0 <= pending < len(sections):
            raise ValueError("The pending track count must leave at least one checked track")
        if pending:
            if not anchors or anchors[-1] is None:
                raise ValueError("A checked prefix needs the exact start of the next track")
            sections = sections[:-pending]
        chunks = split_recording_text(body, anchors, len(sections))
    elif book.get("recordedTitle"):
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
