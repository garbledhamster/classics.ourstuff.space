"""Add or remove this worker's cron line without replacing other jobs."""
import argparse
from pathlib import Path
import shlex
import subprocess

MARKER = "# classics-reader-catalog"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    if not (root / "reader-catalog" / "run-blackbox.sh").is_file() and not args.remove:
        raise SystemExit("Install the worker scripts first")
    previous = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    if previous.returncode and "no crontab for" not in previous.stderr:
        raise SystemExit("Unable to read the current crontab")
    existing = previous.stdout.splitlines(keepends=True)
    lines = [line for line in existing if not line.rstrip().endswith(MARKER)]
    if not args.remove:
        if "%" in str(root) or "\n" in str(root):
            raise SystemExit("Cron workspace path contains unsupported characters")
        command = shlex.join(["/bin/sh", str(root / "reader-catalog" / "run-blackbox.sh"), str(root)])
        lines.append("*/5 * * * * " + command + " " + MARKER + "\n")
    if lines != existing:
        subprocess.run(["crontab", "-"], input="".join(lines), text=True, check=True)
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=True).stdout
    expected = 0 if args.remove else 1
    if sum(line.endswith(MARKER) for line in current.splitlines()) != expected:
        raise SystemExit("Could not verify the Classics cron entry")
    print(f"Verified {expected} Classics cron entries.")
