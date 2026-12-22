"""Prepare resumable transcripts for recordings whose tracks span arbitrary text boundaries."""
import argparse
import fcntl
from pathlib import Path
import re
import shutil
from subprocess import SubprocessError, check_output
import time
from urllib.error import URLError

from auto_boundaries import unique_anchor, verified_prefix
from discover import discover
from priority import inventory_for, prioritize
from sources import archive_url, gutenberg_body, project, read, recording_sections, save, tracks
from worker import MIN_FREE, WORD, align, tokens, transcribe

HERE = Path(__file__).resolve().parent


def recording_tracks(item, root):
    recording = project(item["librivox"], root)
    if recording["title"] != item["title"]:
        raise ValueError("The LibriVox project title does not match")
    sections = recording_sections(recording, item, root)
    if len(sections) != item["expectedTracks"]:
        raise ValueError("Unexpected recording track count")
    for index, section in enumerate(sections):
        if int(section["section_number"]) != index + item["firstTrack"]:
            raise ValueError("Unexpected recording track order")
        if [reader["display_name"] for reader in section["readers"]] != [item["reader"]]:
            raise ValueError("Unexpected reader")
        yield {
            "id": f"{item['number']}-{index:02}",
            "title": section["title"],
            "audio": archive_url(section["listen_url"]),
        }


def boundary_evidence(body, playlist, root, edition):
    # Unique phrases shared by the transcript and source give reviewers
    # repeatable places to listen. Only a checked recipe may supply cuts.
    width = 6
    source = [(normalized, match.start(), match.end())
              for match in WORD.finditer(body) for normalized in tokens(match.group())]
    source_terms = [term for term, _, _ in source]
    indexes = {}
    for index in range(len(source) - width + 1):
        phrase = tuple(source_terms[index:index + width])
        indexes[phrase] = index if phrase not in indexes else None
    rows = []
    for track in playlist:
        path = root / "work" / edition / track["id"] / "transcript.json"
        if not path.exists():
            rows.append({"id": track["id"], "status": "not transcribed"})
            continue
        result = read(path)
        if result.get("audio") != track["audio"]:
            rows.append({"id": track["id"], "status": "source changed"})
            continue
        spoken = [(term, begin, end) for word, begin, end in result["words"] for term in tokens(word)]
        spoken_terms = [term for term, _, _ in spoken]
        matches = []
        for index in range(len(spoken) - width + 1):
            possible = indexes.get(tuple(spoken_terms[index:index + width]))
            if possible is not None:
                matches.append((index, possible))
        # Multiple nearby hits with a compatible spoken/text offset are
        # stronger evidence than one phrase that happens to match.
        first = last = None
        for i, (sp, tx) in enumerate(matches):
            for other_sp, other_tx in matches[i+1:i+101]:
                spoken_distance = other_sp - sp
                if spoken_distance > 100:
                    break
                if width <= spoken_distance and abs(spoken_distance - (other_tx - tx)) <= 12:
                    if first is None:
                        first = sp, tx
                    if last is None or other_sp > last[0]:
                        last = other_sp, other_tx
        row = {"id":track["id"],"status":"manual boundary check"}
        for label, marker in (("first", first), ("last", last)):
            if not marker:
                continue
            sp, tx = marker
            start, end = source[tx][1], source[tx + width - 1][2]
            row[label] = {
                "seconds":round(spoken[sp][1],3), "sourceOffset":start, "sourcePhrase":body[start:end],
                "sourceContext":body[max(0,start-90):min(len(body),end+90)],
            }
            if label == "first":
                row[label]["headTokens"] = spoken_terms[max(0, sp - 30):sp]
            else:
                row[label]["tailTokens"] = spoken_terms[sp + width:sp + width + 30]
        rows.append(row)
    return rows


def update_edition(root, item, body, rows):
    automatic = item.get("auto")
    if not automatic:
        return
    edition, number = item["edition"], item["number"]
    destination = root / "generated-editions" / f"{edition}.json"
    defaults = read(HERE / "editions.json")
    recipe = read(destination) if destination.exists() else defaults.get(edition) or {**automatic["catalog"], "books": []}
    prior = next((book for book in recipe["books"] if book["number"] == number), None)
    if prior and (prior["gutenberg"], prior["librivox"]) != (item["gutenberg"], item["librivox"]):
        raise ValueError("The automatic source differs from the already staged edition")
    if prior:
        fixed = prior["trackBoundaries"]
    else:
        first = rows[0].get("first")
        if not first:
            return
        start = automatic.get("scopeStart") or unique_anchor(body, len(body) - len(body.lstrip()))
        if not start or body.count(start) != 1:
            raise ValueError("The start of the assigned work is ambiguous")
        opening = body[body.index(start):first["sourceOffset"]]
        if first["sourceOffset"] < body.index(start) or len(tokens(opening)) > 35:
            raise ValueError("The recording starts too far from the assigned opening")
        fixed = [start]
    scope_end = automatic["scopeEnd"]
    anchors = verified_prefix(body, rows, fixed, scope_end)
    if len(anchors) <= len(fixed):
        return

    book = {name: item[name] for name in ("number", "gutenberg", "librivox", "firstTrack", "recordedTitle", "collection", "trackSlice")
            if name in item}
    book["label"] = prior["label"] if prior else automatic["label"]
    book["trackBoundaries"] = anchors
    book["pendingTracks"] = item["expectedTracks"] - len(anchors) + 1
    verified = len(fixed) - 1
    hold = None
    for index, track in enumerate(tracks(book, root)):
        if index < verified:
            continue
        transcript = read(root / "work" / edition / track["id"] / "transcript.json")
        if transcript.get("audio") != track["audio"]:
            raise ValueError("The automatic track has a different transcript source")
        _, coverage, gap = align(track["paragraphs"], transcript)
        if coverage < .91 or gap > 50:
            hold = f"{track['id']}: {coverage:.1%} alignment, {gap} longest unmatched run"
            print(f"Held {edition}/{hold}", flush=True)
            break
        verified += 1
    if verified <= len(fixed) - 1:
        return hold
    book["trackBoundaries"] = anchors[:verified + 1]
    book["pendingTracks"] = item["expectedTracks"] - verified
    recipe["books"] = sorted([entry for entry in recipe["books"] if entry["number"] != number] + [book],
                             key=lambda entry: entry["number"])
    if not prior and "unmappedRecordings" in recipe:
        recipe["unmappedRecordings"] -= item["expectedTracks"]
        if recipe["unmappedRecordings"] < 0:
            raise ValueError("Automatic recording exceeds the count of unmapped tracks")
    save(destination, recipe)
    print(f"Automatically resolved {verified}/{item['expectedTracks']} tracks for {edition} book {number}", flush=True)
    return hold


def stage_item(root, item, image_id, preview, generate_only):
    edition = item["edition"]
    playlist = list(recording_tracks(item, root))
    body = gutenberg_body(item["gutenberg"], root)
    print(f"{edition} book {item['number']}: exact edition and {len(playlist)} ordered audio tracks verified", flush=True)
    if preview:
        return False, None
    report = root / "research" / f"{edition}-book-{item['number']}-boundaries.json"
    rows = boundary_evidence(body, playlist, root, edition)
    save(report, rows)
    hold = update_edition(root, item, body, rows)
    if hold:
        return False, hold
    if generate_only:
        return False, None
    for track in playlist:
        folder = root / "work" / edition / track["id"]
        transcript = folder / "transcript.json"
        if transcript.exists() and read(transcript).get("audio") == track["audio"]:
            continue
        retry_path = folder / "continuous-retry.json"
        retry = read(retry_path) if retry_path.exists() else {}
        if retry.get("audio", track["audio"]) != track["audio"]:
            retry = {}
        if retry.get("after",0) > time.time() or retry.get("attempts",0) >= 3:
            continue
        if shutil.disk_usage(root).free < MIN_FREE:
            print("Continuous queue paused below 20 GiB free.", flush=True)
            return False, "Paused below 20 GiB free"
        print(f"Transcribing {edition}/{track['id']} {track['title']}", flush=True)
        try:
            transcribe(root, edition, track, image_id)
        except (OSError, ValueError, URLError, SubprocessError) as error:
            tries = retry.get("attempts",0) + 1
            save(retry_path, {"attempts": tries, "after": int(time.time()) + 900 * tries,
                              "reason": str(error)[:300], "audio": track["audio"]})
            print(f"Continuous track deferred after attempt {tries}.", flush=True)
            return True, f"{track['id']} transcription failed: {str(error)[:300]}"
        else:
            retry_path.unlink(missing_ok=True)
            print(f"Transcript staged for boundary verification: {edition}/{track['id']}", flush=True)
            rows = boundary_evidence(body, playlist, root, edition)
            save(report, rows)
            try:
                hold = update_edition(root, item, body, rows)
            except ValueError as error:
                hold = str(error)
        return True, hold
    return False, None


def stage(root, preview, generate_only=False):
    image_id = (root / "whisper-image").read_text().strip()
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise ValueError("Existing Whisper image must be pinned")
    queue = read(HERE / "continuous-queue.json")
    if not preview and not generate_only:
        discover(root, 2)
    results = root / "discovery.json"
    if results.exists():
        queue.extend(status["queue"] for status in read(results).values() if "queue" in status)
    defaults = read(HERE / "editions.json")

    def assignment(item):
        return item.get("auto", {}).get("catalog") or defaults.get(item["edition"])

    for item in prioritize(queue, inventory_for(root), assignment):
        try:
            changed_audio, hold = stage_item(root, item, image_id, preview, generate_only)
        except (OSError, ValueError, URLError) as error:
            if preview:
                raise
            print(f"Held {item['edition']} book {item['number']}: {error}", flush=True)
        else:
            if hold:
                print(f"Held {item['edition']} book {item['number']}: {hold}", flush=True)
            if changed_audio:
                return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--generate-only", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.plan:
        stage(root, True)
        return
    with (root / "worker.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("An earlier Classics batch owns the worker.", flush=True)
            return
        active = check_output([
            "docker", "ps", "--filter", "label=org.ourstuff.classics-reader=transcription", "-q",
        ], text=True, timeout=20).strip()
        if active and not args.generate_only:
            print("Paused while an earlier Classics transcription container is running.", flush=True)
            return
        stage(root, False, args.generate_only)


if __name__ == "__main__":
    main()
