# Operate the Classics reader catalog

The worker runs on Blackbox from `/home/ouradmin/classics-reader-catalog`. The site publishes chapter text and timing files. Browsers stream the exact LibriVox MP3s from the Internet Archive and request a byte range when readers seek. The original Apology stays on its existing release path.

## Check and resume

Use the established `blackbox-codex` SSH connection. From the installed workspace:

```sh
cd /home/ouradmin/classics-reader-catalog
tail -n 25 "logs/worker-$(date +%F).log"
python3 -m json.tool editions/rabelais-books-1-2/status.json
python3 reader-catalog/inventory.py --root . --repo classics-source --fetch-catalogs
python3 reader-catalog/worker.py --root . rabelais-books-1-2 --limit 1
```

The cron entry runs every five minutes. It skips an overlapping run and resumes by chapter. One active job uses up to two CPU cores and 4 GiB of memory. The worker pauses before fetching audio if free disk space falls below 20 GiB. It deletes the one temporary MP3 after saving the transcript. Valid transcripts are reused. Network and model failures retry with a delay. After three failures the track goes to review with the error.

The inventory includes every plan assignment. Exact-title matches are candidates. Confirm the title, author, translation, selected text, complete corresponding narration, U.S. rights and source attribution before adding an edition to `editions.json`. The worker checks the LibriVox record's link to the exact Gutenberg edition and checks the text and recording boundaries. It requires at least 91% aligned tokens and withholds any chapter with a run of more than 50 unmatched source tokens. These checks identify likely alignment gaps. Use the review file and source text for spot checks or repair. Some works need other licensed sources.

## Prepare and publish chapters

```sh
python3 reader-catalog/export.py --root . --destination exports rabelais-books-1-2 --allow-partial
```

Omit `--allow-partial` for a complete edition. Copy `exports/catalog.json` and the matching edition folder to `assets/reader/` in the verified publishing checkout. Run `node --test tests/interface/*.test.mjs`. Test playback and a seek through the real site entry before the ordinary GitHub Pages release, then repeat them on the custom domain. The worker on Blackbox prepares the files. Publication uses the existing authenticated release checkout.

GitHub Pages publishes at most 1 GB per site. This exporter reserves headroom by keeping the reader payload under 750 MiB. The service can pause if that budget fills. Keep audio binaries out of new Git history. For perspective, the two Rabelais recordings alone total about 412 MB at their published download sizes. If an Archive recording stops serving or loses seek support, leave the text available and verify any replacement stream uses the same bytes and timing before switching. A mirror for affected recordings needs its own storage, bandwidth and availability budget. [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) · [LibriVox hosting and reuse](https://librivox.org/pages/about-librivox/)

## Pause or recover

Pause only this scheduler with `python3 reader-catalog/install-cron.py . --remove`. Install the same entry again without `--remove`. An active bounded batch can finish safely. Keep the recipe, metadata and cue files for recovery. Revert a bad Pages commit through Git and confirm the public deployment. The cron worker cannot alter learner records or push to the site.
