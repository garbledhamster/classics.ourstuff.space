"""Run one resumable edition-processing batch on Blackbox."""
import argparse
from difflib import SequenceMatcher
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import time
import unicodedata
from urllib.error import URLError
from uuid import uuid4

from sources import edition_recipe, fetch, range_check, read, save, tracks

HERE = Path(__file__).resolve().parent
MIN_FREE = 20 * 1024**3
WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


def tokens(value):
    text = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    return [re.sub("['’]", "", word).casefold() for word in WORD.findall(text)]


def align(content, transcript):
    paragraphs = [re.findall(r"\S+\s*", paragraph) for paragraph in content]
    book_words, piece_ids = [], []
    editorial_notes = []
    note_start = None
    note_depth = 0
    for paragraph_index, pieces in enumerate(paragraphs):
        paragraph = content[paragraph_index]
        if note_start is None and re.match(r"^\(Compare [^:]+:--", paragraph):
            note_start = len(book_words)
        for piece_index, piece in enumerate(pieces):
            for token in tokens(piece):
                book_words.append(token)
                piece_ids.append((paragraph_index, piece_index))
        if note_start is not None:
            note_depth += paragraph.count("(") - paragraph.count(")")
            if note_depth <= 0:
                if note_depth == 0 and paragraph.endswith(")"):
                    editorial_notes.append((note_start, len(book_words)))
                note_start = None
                note_depth = 0
    spoken = []
    for word, lo, hi in transcript["words"]:
        terms = tokens(word)
        for index, term in enumerate(terms):
            size = (hi - lo) / len(terms)
            spoken.append((term, lo + size * index, lo + size * (index + 1)))
    matched = {}
    matcher = SequenceMatcher(None, book_words, [item[0] for item in spoken], autojunk=False)
    matched_tokens, longest_gap, prior, prior_spoken = 0, 0, 0, 0
    for a, b, size in matcher.get_matching_blocks():
        gap = a - prior
        if gap and 0 < b < len(spoken) and b == prior_spoken and spoken[b][1] - spoken[b-1][2] <= 2.5:
            # The narrator moved directly past a marked editorial note.
            # Retain its printed words without assigning any audio cues to them.
            gap -= sum(end - start for start, end in editorial_notes if prior <= start < end <= a)
        longest_gap = max(longest_gap, gap)
        prior = a+size
        prior_spoken = b+size
        matched_tokens += size
        for i in range(size):
            key = piece_ids[a+i]
            _, lo, hi = spoken[b+i]
            if key in matched:
                matched[key][1] = hi
            else:
                matched[key] = [lo, hi]
    end = 0
    rendered = []
    for pi, words in enumerate(paragraphs):
        result = []
        for wi, word in enumerate(words):
            timing = matched.get((pi, wi))
            if timing:
                lo, hi = round(max(end, timing[0]), 3), round(timing[1], 3)
                if hi > lo:
                    result.append([word, lo, hi])
                    end = hi
                    continue
            result.append([word])
        rendered.append(result)
    return rendered, matched_tokens / len(book_words), longest_gap


def transcribe(root, edition, track, image_id):
    folder = root / "work" / edition / track["id"]
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / "transcript.json"
    audio = folder / "track.mp3"
    if not output.exists() or read(output).get("audio", track["audio"]) != track["audio"]:
        range_check(track["audio"])
        fetch(track["audio"], audio, 120 * 1024**2)
        name = "classics-reader-" + uuid4().hex
        try:
            raw = subprocess.run([
                "docker", "run", "--rm", "--name", name, "--label", "org.ourstuff.classics-reader=transcription",
                "--network", "none", "--cpus", "2", "--memory", "4g",
                "-e", "HF_HUB_OFFLINE=1", "-v", f"{folder}:/job:ro",
                "-v", f"{HERE / 'transcribe.py'}:/transcribe.py:ro",
                "--entrypoint", "python", image_id, "/transcribe.py", "/job/track.mp3",
            ], check=True, stdout=subprocess.PIPE, text=True, timeout=3600)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            subprocess.run(["docker", "rm", "-f", name], check=False, timeout=30)
            raise
        save(output, {**json.loads(raw.stdout), "audio": track["audio"]})
    result = read(output)
    audio.unlink(missing_ok=True)
    return result


def process(root, edition, limit, cached_only=False):
    recipe = edition_recipe(root, HERE / "editions.json", edition)
    image_id = (root / "whisper-image").read_text().strip()
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise ValueError("Pin the existing local Whisper image by image ID")
    if not cached_only:
        active = subprocess.check_output([
            "docker", "ps", "--filter", "label=org.ourstuff.classics-reader=transcription", "-q",
        ], text=True, timeout=20).strip()
        if active:
            print("Paused while an earlier Classics transcription container is still running.", flush=True)
            return
    playlist = [track for book in recipe["books"] for track in tracks(book, root)]
    out = root / "editions" / edition
    status = []
    for track in playlist:
        name = track["id"]
        output = out / f"{name}.json"
        review = out / f"{name}.review.json"
        record = {k: track[k] for k in ("id", "title", "group", "reader", "source")}
        signature = sha256(json.dumps(track, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        track["signature"] = signature
        if output.exists() and read(output).get("sourceSignature") == signature:
            record["file"] = output.name
        elif review.exists() and read(review).get("sourceSignature") == signature:
            record["state"] = "review"
        else:
            retry_path = out / f"{name}.retry.json"
            retry = read(retry_path) if retry_path.exists() else None
            if retry and retry["after"] > time.time():
                record["state"] = "retry"
            else:
                record["state"] = "queued"
        status.append(record)
    save(out / "status.json", status)
    queue = zip(playlist, status, strict=True)
    # Build the same chapter number in each book before advancing. The
    # published contents still keep the source's book and chapter order.
    for track, record in sorted(queue, key=lambda item: int(item[0]["id"].split("-")[1])):
        if record.get("state") != "queued":
            continue
        cached = root / "work" / edition / track["id"] / "transcript.json"
        if cached_only and (not cached.exists() or read(cached).get("audio") != track["audio"]):
            continue
        if limit == 0:
            break
        if shutil.disk_usage(root).free < MIN_FREE:
            print("Paused below 20 GiB free before starting another track", flush=True)
            return
        limit -= 1
        name = track["id"]
        print(f"Processing {edition}/{name} {track['title']}", flush=True)
        retry_path = out / f"{name}.retry.json"
        try:
            transcript = read(cached) if cached_only else transcribe(root, edition, track, image_id)
        except (OSError, ValueError, URLError, subprocess.SubprocessError) as error:
            attempts = (read(retry_path)["attempts"] if retry_path.exists() else 0) + 1
            evidence = {"attempts": attempts, "reason": str(error)[:500], "after": int(time.time()) + 900 * attempts,
                        "sourceSignature": track["signature"]}
            if attempts >= 3:
                save(out / f"{name}.review.json", evidence)
                record["state"] = "review"
            else:
                save(retry_path, evidence)
                record["state"] = "retry"
            print(f"Track {name} {record['state']}: {evidence['reason']}", flush=True)
            save(out / "status.json", status)
            continue
        retry_path.unlink(missing_ok=True)
        text, coverage, gap = align(track["paragraphs"], transcript)
        metrics = {"coverage": round(coverage, 4), "longestGap": gap, "duration": transcript["duration"]}
        if coverage < 0.91 or gap > 50:
            save(out / f"{name}.review.json", {**metrics, "sourceSignature": track["signature"]})
            record["state"] = "review"
            print(f"Withheld {name}: {metrics}", flush=True)
        else:
            first = next(piece[1] for p in text for piece in p if len(piece) == 3)
            last = max(piece[2] for p in text for piece in p if len(piece) == 3)
            output = out / f"{name}.json"
            save(output, {"audio": track["audio"], "duration": transcript["duration"], "metrics": metrics,
                          "sections": [{"title": track["title"], "start": first, "paragraphs": text}],
                          "speechEnd": last, "sourceSignature": track["signature"]})
            del record["state"]
            record["file"] = output.name
            print(f"Ready {name}: {metrics}", flush=True)
        save(out / "status.json", status)
    print(f"{edition}: {sum('file' in row for row in status)}/{len(status)} verified tracks.", flush=True)


def main():
    import fcntl

    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("edition")
    parser.add_argument("--limit", type=int, default=4, choices=range(1, 13))
    parser.add_argument("--cached-only", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "worker.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("The previous batch still owns the worker.", flush=True)
            return
        process(root, args.edition, args.limit, args.cached_only)


if __name__ == "__main__":
    main()
