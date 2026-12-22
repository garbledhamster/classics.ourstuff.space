# Operate the Classics reader catalog

The worker runs on Blackbox from `/home/ouradmin/classics-reader-catalog`. The site publishes chapter text and timing files. Browsers stream the exact LibriVox MP3s from the Internet Archive and request a byte range when readers seek. The original Apology stays on its existing release path.

## Check and resume

Use the established `blackbox-codex` SSH connection. From the installed workspace:

```sh
cd /home/ouradmin/classics-reader-catalog
tail -n 25 "logs/worker-$(date +%F).log"
python3 -m json.tool editions/rabelais-books-1-2/status.json
python3 reader-catalog/inventory.py --root . --repo classics-source --fetch-catalogs
python3 -B reader-catalog/catalog_pass.py --root . --status
```

The cron entry runs every five minutes. It skips an overlapping run and resumes by chapter. One active job uses up to two CPU cores and 4 GiB of memory. The worker pauses before fetching audio if free disk space falls below 20 GiB. It deletes the temporary MP3 after saving the transcript. Valid transcripts are reused. A failed download or transcription is logged and can resume from the last good track on the retry pass.

The scheduled catalog pass starts with Year 1, then follows the reading plan. Identical assignments that occur in multiple years reuse the same audiobook result. A batch can screen several books, with one audio transcription at a time. Each book's result is written atomically to `catalog-pass.json`. A restart reuses the saved position and local transcripts. A source or quality hold records a reason and lets the next book proceed.

The first pass can handle whole works and numbered book ranges when the printed headings and consecutive audio labels identify the exact assignment. After every assignment has had a first pass, the worker tries the review queue with alternate eligible recordings and exact Gutenberg attributions on individual LibriVox collection rows. Holds that need a source or scope decision stay visible with the earlier attempt. `--status` includes both attempts, known public track counts, and the number of first attempts still pending. `ready` means the full assignment has passed the local checks and is eligible to publish. The publisher and the public coverage check confirm what has reached the site. Run `python -B scripts/reader-catalog/coverage.py --year 1` for a fresh public check. The review reasons do not establish that an audiobook is unavailable.

The inventory includes every plan assignment. Exact-title matches are candidates. Confirm the title, author, translation, selected text, complete corresponding narration, U.S. rights and source attribution before adding an edition to `editions.json`. The worker checks the LibriVox record's link to the exact Gutenberg edition and checks the text and recording boundaries. It requires at least 91% aligned tokens and withholds any chapter with a run of more than 50 unmatched source tokens. These checks identify likely alignment gaps. Use the review file and source text for spot checks or repair. Some works need other licensed sources.

For recordings whose tracks divide the text differently from the printed chapters, add the verified source metadata to `continuous-queue.json`. Run `python3 reader-catalog/stage-continuous.py --root . --plan` on Blackbox to check the metadata and fetch the Gutenberg source. The transcripts stay under `work/<edition>/<track>/transcript.json`. Candidate text phrases and audio times go to `research/<edition>-book-<number>-boundaries.json`. Listen at both sides of each split before adding exact source phrases as `trackBoundaries` to an edition recipe. Supply the assigned start, every internal track boundary and the exclusive end. The last value can be null when the assigned text ends with the Gutenberg body. Set `firstTrack` to the verified first LibriVox section number. A separate guarded export makes approved chapters eligible for the publisher.

For a partial release starting at the first track, set `pendingTracks` to the number of recording tracks after the reviewed prefix. End the prefix at the exact Gutenberg opening of the next track. The published track count still describes the whole edition.

For a work recorded as part of a LibriVox collection, set `collection: true` and identify the exact `recordedTitle`. The Gutenberg link must appear on that recording's row of the official project page. Set `firstTrack` to its actual collection track number when staging.

Blackbox discovers full-work recordings with a direct attribution to the Gutenberg edition. When the plan links an edition, discovery checks that edition. Otherwise it requires one unambiguous attributed edition. It checks title and author in both providers, Gutenberg’s US public-domain marker, continuous numbering, and a single named reader. It prefers Bob Neufeld when one verified edition qualifies. An explicit queue entry can enable the same resolver under `auto` with the assigned outer text bounds. Within that selection, the resolver compares adjacent transcripts to find the cuts, keeps the existing published prefix, and runs the alignment gate before including another track. Missing or ambiguous boundaries stay in review. Use `stage-continuous.py --root . --generate-only` to retry the resolver from saved transcripts, or `worker.py --root . <edition> --cached-only` to rebuild a verified edition without downloading audio.

The timing gate keeps marked Gutenberg editorial comparisons in the reading text. When the adjacent transcript proves the narrator passed straight over a complete comparison, it remains visible without audio cues and does not count as a break in the spoken passage. The overall coverage check still counts the entire source.

## Prepare and publish chapters

On the authenticated Windows host, `python -B scripts/reader-catalog/publish-ready.py` previews automatic releases and `--apply` publishes them. It only pulls Blackbox’s `exports-auto` snapshot, uses the regular guarded publishing procedure and checks that the changed files are served by the custom domain. Explicitly reviewed exports can follow the process below.

```sh
python3 reader-catalog/export.py --root . --destination exports rabelais-books-1-2 --allow-partial
```

Omit `--allow-partial` for a complete edition. Copy the export directory to the authenticated publishing machine through the existing Blackbox SSH connection. From that machine run `python scripts/reader-catalog/publish.py --repo . --exports path/to/exports --expected-head <verified-main-commit>` and inspect the proposed changes. Test playback and seeking through the normal entry with the candidate export, then use `--apply` against the verified checkout to run the regression tests and publish. Repeat playback and seek checks on the custom domain. Joe chose to keep the production credential on the existing publishing machine.

GitHub Pages publishes at most 1 GB per site. This exporter reserves headroom by keeping the reader payload under 750 MiB. The service can pause if that budget fills. Keep audio binaries out of new Git history. For perspective, the two Rabelais recordings alone total about 412 MB at their published download sizes. If an Archive recording stops serving or loses seek support, leave the text available and verify any replacement stream uses the same bytes and timing before switching. A mirror for affected recordings needs its own storage, bandwidth and availability budget. [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) · [LibriVox hosting and reuse](https://librivox.org/pages/about-librivox/)

## Pause or recover

Pause only this scheduler with `python3 reader-catalog/install-cron.py . --remove`. Install the same entry again without `--remove`. An active bounded batch can finish safely. Keep the recipe, metadata and cue files for recovery. Revert a bad Pages commit through Git and confirm the public deployment. The cron worker cannot alter learner records or push to the site.
