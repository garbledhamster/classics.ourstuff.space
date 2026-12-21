# Classics Catalog Pipeline Implementation Plan

**Goal** Add verified, matching human narration to the works and selections in the ten-year plan.

## Processing and proof

- [x] Verify the live Apology sample and find the authoritative plan.
- [x] Build a reproducible inventory with one row per work and the exact assignments it serves. Cache Gutenberg metadata and LibriVox results with candidate evidence.
- [x] Acquire machine-readable text from an official Gutenberg mirror. Acquire the exact track listed by LibriVox from the Internet Archive. Require matching edition, English, public-domain sources and assignment scope, plus playable byte ranges.
- [x] Split vetted text into tracked sections, cache one transcript at a time on Blackbox, and save alignment metrics and timed text atomically. Withhold tracks that fail the timing checks and label a partial release by its actual track count.
- [x] Connect the Chapters menu, model-free playback and native seek to a published registry of verified editions. Keep Apology's original link and controls.
- [x] Install one locked, restartable cron entry using the existing Blackbox service. Verify the installed schedule, overlap check and visible gaps. Keep the free-space guard in the worker.
- [x] Publish proven slices through the regular Classics GitHub Pages release, verify source-hosted audio there, and provide Chapter JSON for Prof's independently managed integration.

## Media capacity

Keep audio masters at the recording source. Blackbox needs one track at a time and never serves public traffic for this phase. GitHub Pages serves text, timing and a manifest, with each chapter loaded on request. Record the upstream audio URL and expected duration. A source failure permits independent reading and remains visible in status. Proof of one stream cannot guarantee future availability. A durable alternate location can use the same timing records when it serves byte-identical copies.

## Remaining catalog work

Joe chose to keep production publishing through the existing authenticated checkout. Blackbox processes and exports approved recipes without a production credential. Verified partial editions can ship while the local queue continues.

Books I–II and Books III–IV are different assignments. The Book III source has individual chapter tracks. Book IV has nine grouped recordings. The reader keeps the assignments separate, and the Book IV tracks await verified text boundaries before alignment and publication.

- [ ] Complete and check all recorded tracks for the queued editions. Resolve poor alignment before releasing each held chapter.
- [ ] Review candidate editions and exact plan selections for the rest of the catalog. Record sources that need another edition or provider.
- [ ] Publish independently tested batches from the existing checkout and check each new release at the custom domain.
