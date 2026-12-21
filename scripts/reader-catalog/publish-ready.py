"""Publish the automatically verified Blackbox exports using the Windows checkout."""
import argparse
from hashlib import sha256
import msvcrt
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from publish import publish, publishing_plan, run

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "blackbox-codex:/home/ouradmin/classics-reader-catalog/exports-auto"
LIVE = "https://classics.ourstuff.space/"
AGENT = "The Classics public release verifier (classics.ourstuff.space)"


def verify_live(changes):
    deadline = time.monotonic() + 360
    remaining = dict(changes)
    while remaining:
        for path, expected in list(remaining.items()):
            version = sha256(expected).hexdigest()[:16]
            try:
                req = Request(LIVE + path.as_posix() + f"?verify={version}",
                              headers={"User-Agent": AGENT, "Cache-Control": "no-cache"})
                with urlopen(req, timeout=12) as response:
                    actual = response.read(len(expected) + 1)
            except (OSError, URLError):
                continue
            if actual == expected:
                del remaining[path]
        if remaining and time.monotonic() >= deadline:
            raise ValueError(f"GitHub pushed the release, but these live URLs have not caught up: {list(remaining)}")
        if remaining:
            time.sleep(10)
    print("The published catalog and chapter files match the verified local bytes.", flush=True)


def release(snapshot, apply):
    if run(ROOT, ["git", "diff", "--name-only", "HEAD"], capture=True):
        raise ValueError("The publishing checkout has uncommitted changes")
    if apply:
        run(ROOT, ["git", "fetch", "--no-tags", "origin", "refs/heads/main"])
        run(ROOT, ["git", "merge", "--ff-only", "FETCH_HEAD"])
    expected_head = run(ROOT, ["git", "rev-parse", "HEAD"], capture=True)
    changes = publishing_plan(ROOT, snapshot)
    publish(ROOT, snapshot, expected_head, apply)
    if apply and changes:
        verify_live(changes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--exports", type=Path, help="Use an existing verified snapshot for a release rehearsal")
    args = parser.parse_args()
    with (Path(tempfile.gettempdir()) / "classics-reader-publish.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print("Another Classics publisher owns the checkout.", flush=True)
            return
        if args.exports:
            release(args.exports.resolve(), args.apply)
            return
        with tempfile.TemporaryDirectory(prefix="classics-reader-publish-") as folder:
            subprocess.run(["scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-r", SOURCE, folder],
                           check=True, timeout=540)
            release(Path(folder) / "exports-auto", args.apply)


if __name__ == "__main__":
    main()
