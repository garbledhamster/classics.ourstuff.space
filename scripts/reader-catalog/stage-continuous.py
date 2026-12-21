"""Prepare resumable transcripts for recordings whose tracks span arbitrary text boundaries."""
import argparse
import fcntl
from pathlib import Path
import re
import shutil
from subprocess import SubprocessError, check_output
import time
from urllib.error import URLError

from sources import archive_url, gutenberg_body, matches_gutenberg, project, read, save
from worker import MIN_FREE, WORD, tokens, transcribe

HERE = Path(__file__).resolve().parent


def recording_tracks(item, root):
    recording = project(item["librivox"], root)
    sections = recording["sections"]
    if recording["title"] != item["title"] or not matches_gutenberg(recording["url_text_source"], item["gutenberg"]):
        raise ValueError("Recording title or exact Gutenberg edition does not match")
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
        supported = [(sp, tx) for i, (sp, tx) in enumerate(matches)
                     if any(width <= other_sp-sp <= 100 and abs((other_sp-sp)-(other_tx-tx)) <= 12
                            for other_sp, other_tx in matches[i+1:i+101])]
        row = {"id":track["id"],"status":"manual boundary check"}
        for label, marker in (("first", supported[:1]), ("last", supported[-1:])):
            if not marker:
                continue
            sp, tx = marker[0]
            start, end = source[tx][1], source[tx + width - 1][2]
            row[label] = {
                "seconds":round(spoken[sp][1],3), "sourceOffset":start, "sourcePhrase":body[start:end],
                "sourceContext":body[max(0,start-90):min(len(body),end+90)],
            }
        rows.append(row)
    return rows


def stage(root, preview):
    image_id = (root / "whisper-image").read_text().strip()
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise ValueError("Existing Whisper image must be pinned")
    for item in read(HERE / "continuous-queue.json"):
        edition = item["edition"]
        playlist = list(recording_tracks(item, root))
        body = gutenberg_body(item["gutenberg"], root)
        print(f"{edition} book {item['number']}: exact edition and {len(playlist)} ordered audio tracks verified", flush=True)
        if preview:
            continue
        for track in playlist:
            folder = root / "work" / edition / track["id"]
            transcript = folder / "transcript.json"
            if transcript.exists() and read(transcript).get("audio") == track["audio"]:
                continue
            retry_path = folder / "continuous-retry.json"
            retry = read(retry_path) if retry_path.exists() else {}
            if retry.get("after",0) > time.time() or retry.get("attempts",0) >= 3:
                continue
            if shutil.disk_usage(root).free < MIN_FREE:
                print("Continuous queue paused below 20 GiB free.", flush=True)
                return
            print(f"Transcribing {edition}/{track['id']} {track['title']}", flush=True)
            try:
                transcribe(root, edition, track, image_id)
            except (OSError, ValueError, URLError, SubprocessError) as error:
                tries = retry.get("attempts",0) + 1
                save(retry_path,{"attempts":tries,"after":int(time.time())+900*tries,"reason":str(error)[:300]})
                print(f"Continuous track deferred after attempt {tries}.", flush=True)
            else:
                retry_path.unlink(missing_ok=True)
                print(f"Transcript staged for boundary verification: {edition}/{track['id']}", flush=True)
            report = root / "research" / f"{edition}-book-{item['number']}-boundaries.json"
            save(report, boundary_evidence(body, playlist, root, edition))
            return
        report = root / "research" / f"{edition}-book-{item['number']}-boundaries.json"
        if not report.exists():
            save(report, boundary_evidence(body, playlist, root, edition))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan", action="store_true")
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
        if active:
            print("Paused while an earlier Classics transcription container is running.", flush=True)
            return
        stage(root, False)


if __name__ == "__main__":
    main()
