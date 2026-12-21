"""Verify and publish staged chapter data through the regular Pages branch."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

EXPECTED_REMOTE = "https://github.com/garbledhamster/classics.ourstuff.space.git"


def run(repo, args, capture=False):
    result = subprocess.run(args, cwd=repo, check=True, text=True, capture_output=capture)
    return result.stdout.strip() if capture else None


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def publishing_plan(repo, exports):
    installed = load(repo / "assets/reader/catalog.json")
    incoming = load(exports / "catalog.json")
    current = {row["id"]: row for row in installed}
    output = {}
    for edition in incoming:
        slug, version = edition["id"], edition["revision"]
        if not re.fullmatch(r"[a-z0-9-]+", slug) or not re.fullmatch(r"v\d+", version):
            raise ValueError("Unexpected edition name")
        parts = edition["parts"]
        if not parts or len(parts) > edition["expectedParts"]:
            raise ValueError("Invalid edition completeness")
        prior = current.get(slug)
        if prior and not {p["id"] for p in prior["parts"]}.issubset(p["id"] for p in parts):
            raise ValueError(f"{slug} would remove an already published chapter")
        for part in parts:
            name = part["file"]
            if not re.fullmatch(r"\d+-\d+\.json", name):
                raise ValueError("Unexpected chapter filename")
            path = Path(slug) / version / name
            source = exports / path
            # Browser and Node tests validate each resulting chapter and its cues.
            payload = source.read_bytes()
            if sha256(payload).hexdigest()[:16] != part["version"]:
                raise ValueError(f"Chapter bytes do not match the exported version: {path}")
            output[Path("assets/reader") / path] = payload
        current[slug] = edition
    output[Path("assets/reader/catalog.json")] = (
        json.dumps(list(current.values()), ensure_ascii=False, separators=(",", ":")) + "\n"
    ).encode()
    return {p: payload for p, payload in output.items()
            if not (repo / p).exists() or (repo / p).read_bytes() != payload}


def publish(repo, exports, expected, apply):
    if run(repo, ["git", "remote", "get-url", "origin"], True) != EXPECTED_REMOTE:
        raise ValueError("Use the verified Classics publishing checkout")
    if run(repo, ["git", "diff", "--name-only", "HEAD"], True):
        raise ValueError("Commit or move unrelated checkout changes first")
    current = run(repo, ["git", "rev-parse", "HEAD"], True)
    remote = run(repo, ["git", "ls-remote", "--exit-code", "origin", "refs/heads/main"], True).split()[0]
    if expected != current or expected != remote:
        raise ValueError("The checkout and GitHub main must match the expected release")
    changes = publishing_plan(repo, exports)
    print(f"{len(changes)} chapter or registry files to publish.")
    for path in changes:
        print(path)
    if not changes or not apply:
        return
    for path in changes:
        target = repo / path
        if target.exists() and run(repo, ["git", "ls-files", "--", path.as_posix()], True) == "":
            raise ValueError(f"Untracked destination would be overwritten: {path}")
    for path, payload in changes.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    run(repo, ["node", "scripts/version-interface-css.mjs", "--write"])
    tests = sorted(path.relative_to(repo).as_posix() for path in (repo / "tests/interface").glob("*.test.mjs"))
    run(repo, ["node", "--test", *tests])
    run(repo, ["git", "add", "--", *(p.as_posix() for p in changes),
               "index.html", "assets/js/classics/study-shell.js", "assets/js/classics/audiobook-reader.js"])
    run(repo, ["git", "diff", "--cached", "--check"])
    run(repo, ["git", "commit", "-m", "Publish verified Classics reader chapters"])
    run(repo, ["git", "push", "origin", "HEAD:refs/heads/main"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--exports", type=Path, required=True)
    parser.add_argument("--expected-head", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    publish(args.repo, args.exports, args.expected_head, args.apply)
