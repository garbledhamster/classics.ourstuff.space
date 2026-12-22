"""Run and report the resumable Classics catalog passes."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import json
import re
import shutil
import subprocess
import time
from xml.etree.ElementTree import ParseError

from coverage import read_live
from discover import candidate, collection_candidate, eligible_recordings, numbered_candidate
from export import export
from inventory import normalize_title
from sources import edition_recipe, read, save
from worker import MIN_FREE, process

HERE = Path(__file__).resolve().parent


def plan(inventory):
    rows = {}
    for work in inventory:
        for assignment in work["assignments"]:
            pair = (f"{work['author']}|{work['title']}".lower(), assignment["selection"])
            key = json.dumps(pair, ensure_ascii=False)
            row = rows.setdefault(key, {"key": key, "pair": pair, "title": work["title"],
                                       "author": work["author"], "selection": assignment["selection"],
                                       "appearances": [], "work": work})
            row["appearances"].append(assignment)
    return sorted(rows.values(), key=lambda row: min((i["year"], i["order"]) for i in row["appearances"]))


def load(path, default):
    return read(path) if path.exists() else default


def run_pass(root, rows, processor, *, steps):
    path = root / "catalog-pass.json"
    ledger = load(path, {})
    for phase in ("first", "retry"):
        for row in rows:
            attempts = ledger.setdefault(row["key"], {})
            past = attempts.get(phase, {})
            if past and past["state"] != "working":
                continue
            if phase == "retry" and attempts["first"]["state"] != "review":
                continue
            if steps == 0:
                return
            previous = past
            if phase == "retry" and not past.get("updated"):
                previous = attempts["first"]
            started = datetime.now(timezone.utc).isoformat(timespec="seconds")
            attempts[phase] = {**past, "state": "working", "started": started}
            save(path, ledger)
            result = processor(row, phase, previous)
            stop = result.pop("stop", False)
            if result["state"] == "paused":
                return
            result["started"] = started
            result["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            attempts[phase] = result
            save(path, ledger)
            print(f"{phase}: {row['title']} [{row['selection'] or 'whole work'}] {result['state']}"
                  f" {result.get('reason', '')}", flush=True)
            steps -= 1
            if stop or result["state"] == "working":
                return


def report(root, rows):
    ledger = load(root / "catalog-pass.json", {})
    public = load(root / "catalog-public.json", {})
    live = {(r["key"], r["selection"]): r for r in public.get("editions", [])}
    counts = {}
    assignments = []
    for row in rows:
        attempts = ledger.get(row["key"], {})
        latest = attempts.get("retry") or attempts.get("first") or {}
        release = live.get(row["pair"], {})
        published = len(release.get("parts", []))
        state = "live" if published and published == release["expectedParts"] else latest.get("state", "pending")
        counts[state] = counts.get(state, 0) + 1
        assignments.append({**{k: row[k] for k in ("title", "author", "selection", "appearances")},
                            "state": state, "liveTracks": published, "attempts": attempts})
    return {"planAppearances": sum(len(row["appearances"]) for row in rows),
            "firstPassRemaining": sum(not ledger.get(row["key"], {}).get("first") or
                                      ledger[row["key"]]["first"]["state"] == "working" for row in rows),
            "publicChecked": public.get("checked"), "counts": counts, "assignments": assignments}


def public_catalog(root):
    path = root / "catalog-public.json"
    saved = load(path, {})
    now = int(time.time())
    if saved.get("checked", 0) + 900 <= now:
        try:
            editions = read_live("assets/reader/catalog.json")
            if not any(row["id"] == "apology" for row in editions):
                sample = read_live("assets/reader/apology/v1/edition.json")
                if sample.get("audio") and sample.get("sections"):
                    editions.append({"key": "plato|apology", "selection": "", "id": "apology",
                                     "expectedParts": 1, "parts": [{"id": "apology"}]})
        except (OSError, ValueError) as error:
            if not saved:
                raise
            print(f"Using last verified public coverage: {error}", flush=True)
        else:
            saved = {"checked": now, "editions": editions}
            save(path, saved)
    return {(row["key"], row["selection"]): row for row in saved["editions"]}


def retry_source(root, work, slug, records, prior_queue):
    tried = {str(entry["librivox"]) for entry in prior_queue}
    alternatives = [record for record in records if str(record["id"]) not in tried]
    reasons = []
    if alternatives and tried:
        try:
            return "alternate recording", candidate(root, work, alternatives, slug)
        except ValueError as error:
            reasons.append(str(error))
    try:
        return "collection attribution", collection_candidate(root, work, slug, tried)
    except ValueError as error:
        reasons.append(str(error))
        raise ValueError("; ".join(reasons)) from error


def prepare(root, row, phase, past, public, defaults, continuous, discovered):
    # Imported here so --status and the queue tests also work on Windows.
    from importlib import import_module
    stage_item = import_module("stage-continuous").stage_item

    pair = row["pair"]
    installed = public.get(pair, {})
    live_count = len(installed.get("parts", []))
    if live_count and live_count == installed["expectedParts"]:
        return {"state": "live", "tracks": live_count, "expected": live_count, "edition": installed["id"]}

    recipe_id = next((slug for slug, entry in defaults.items() if (entry["key"], entry["selection"]) == pair), None)
    configured = []
    for entry in continuous:
        identity = entry.get("auto", {}).get("catalog") or defaults.get(entry["edition"], {})
        if (identity.get("key"), identity.get("selection")) == pair:
            configured.append(entry)
    saved_queue = past.get("queue") if past.get("state") == "working" else None
    slug = installed.get("id") or recipe_id or normalize_title(row["title"]).replace(" ", "-")
    if configured:
        slug = configured[0]["edition"]
    if not re.fullmatch(r"[a-z0-9-]+", slug):
        return {"state": "review", "reason": "No safe edition identifier for this work"}

    method = past.get("method", "") if saved_queue else "configured" if configured or recipe_id else "direct"
    queue = saved_queue or configured
    tracks_prepared = past.get("tracks", 0)
    prior_queue = past.get("queue", [])
    if phase == "retry" and not saved_queue:
        if prior_queue and " transcription failed:" in past.get("reason", ""):
            method, queue = "resume cached audio after download or transcription failure", prior_queue
        elif recipe_id or tracks_prepared or live_count:
            return {"state": "review", "method": "preserve existing edition", "edition": slug,
                    "tracks": max(tracks_prepared, live_count), "expected": past.get("expected"),
                    "reason": "The saved edition needs a source or timing repair before replacing its chapters"}
        else:
            method = "alternate source search"
            queue = []

    if not queue and not recipe_id:
        work = {**row["work"], "assignments": [{"selection": ""}]}
        records = eligible_recordings(work)
        if row["selection"]:
            method = "numbered book boundaries"
            slug = slug + "-" + normalize_title(row["selection"]).replace(" ", "-")
            tried = {str(entry["librivox"]) for entry in prior_queue} if phase == "retry" else set()
            records = [entry for entry in records if str(entry["id"]) not in tried]
            try:
                queue = [numbered_candidate(root, work, row["selection"], records, slug)]
            except ValueError as error:
                return {"state": "review", "method": method, "reason": str(error)[:500]}
        elif phase == "retry":
            try:
                method, entry = retry_source(root, work, slug, records, prior_queue)
            except ValueError as error:
                return {"state": "review", "method": method, "reason": str(error)[:500]}
            queue = [entry]
        elif not records:
            return {"state": "review", "method": method, "reason": "No eligible attributed edition found by this method"}
        elif slug in discovered and (discovered[slug]["auto"]["catalog"]["key"],
                                     discovered[slug]["auto"]["catalog"]["selection"]) == pair:
            queue = [discovered[slug]]
        else:
            try:
                queue = [candidate(root, work, records, slug)]
            except ValueError as error:
                return {"state": "review", "method": method, "reason": str(error)[:500]}

    if queue:
        slug = queue[0]["edition"]
    details = {"edition": slug, "method": method, "queue": queue}
    used_audio = False
    reason = None
    for item in queue:
        try:
            used_audio, reason = stage_item(root, item, (root / "whisper-image").read_text().strip(), False, False)
        except (OSError, ValueError, ParseError, subprocess.SubprocessError) as error:
            reason = str(error)[:500]
            break
        if shutil.disk_usage(root).free < MIN_FREE:
            return {"state": "paused"}
        if used_audio or reason:
            break

    generated = (root / "generated-editions" / f"{slug}.json").exists()
    stop = used_audio or bool(recipe_id)
    if recipe_id or generated:
        if not used_audio or not recipe_id:
            process(root, slug, 1 if recipe_id else 12, cached_only=not recipe_id)
        playlist = load(root / "editions" / slug / "status.json", [])
        ready = [part for part in playlist if "file" in part]
        recipe = edition_recipe(root, HERE / "editions.json", slug)
        expected = len(playlist) + recipe.get("unmappedRecordings", 0) + sum(
            book.get("pendingTracks", 0) for book in recipe["books"])
        details.update({"tracks": len(ready), "expected": expected})
        if ready:
            prior = {part["id"] for part in installed.get("parts", [])}
            staged = next((edition for edition in load(root / "exports-auto" / "catalog.json", [])
                           if edition["id"] == slug), {})
            prior.update(part["id"] for part in staged.get("parts", []))
            ready_ids = {part["id"] for part in ready}
            if not prior.issubset(ready_ids):
                reason = "The export would drop existing chapters. The previous export is retained."
            elif ready_ids != prior:
                export(root, root / "exports-auto", slug, partial=True)
        if ready and len(ready) == expected and not reason:
            return {**details, "state": "ready", "stop": stop}
        if recipe_id and any(part.get("state") == "queued" for part in playlist):
            return {**details, "state": "working"}

    if reason:
        return {**details, "state": "review", "reason": reason, "stop": stop}
    if used_audio:
        return {**details, "state": "working"}
    return {**details, "state": "review", "stop": stop,
            "reason": "Remaining chapters need source, boundary, or alignment review"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--steps", type=int, choices=range(1, 41), default=12)
    args = parser.parse_args()
    root = args.root.resolve()
    rows = plan(read(root / "inventory.json"))
    if args.status:
        print(json.dumps(report(root, rows), ensure_ascii=True, indent=2))
        return

    import fcntl

    with (root / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("An earlier Classics batch owns the worker.", flush=True)
            return
        if shutil.disk_usage(root).free < MIN_FREE:
            print("Catalog pass paused below 20 GiB free.", flush=True)
            return
        docker = ["docker", "ps", "--filter", "label=org.ourstuff.classics-reader=transcription", "-q"]
        if subprocess.check_output(docker, text=True, timeout=20).strip():
            print("An earlier transcription is still running.", flush=True)
            return
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", (root / "whisper-image").read_text().strip()):
            raise ValueError("Existing Whisper image must be pinned")
        public = public_catalog(root)
        defaults = read(HERE / "editions.json")
        continuous = read(HERE / "continuous-queue.json")
        discovered = {key: value["queue"] for key, value in
                      load(root / "discovery.json", {}).items() if "queue" in value}

        def execute(row, phase, past):
            try:
                return prepare(root, row, phase, past, public, defaults, continuous, discovered)
            except (OSError, ValueError, ParseError, subprocess.SubprocessError) as error:
                return {"state": "review", "reason": str(error)[:500]}

        run_pass(root, rows, execute, steps=args.steps)


if __name__ == "__main__":
    main()
