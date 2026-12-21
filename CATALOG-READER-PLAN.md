# Classics Catalog Pipeline Implementation Plan

**Goal** Add verified, matching human narration to the works and selections in the ten-year plan.

## Processing and proof

- [x] Verify the live Apology sample and find the authoritative plan.
- [ ] Build a reproducible inventory with one row per work and the exact assignments it serves. Cache Gutenberg metadata and LibriVox results with candidate evidence.
- [ ] Acquire machine-readable text from an official Gutenberg mirror. Acquire the exact track listed by LibriVox from the Internet Archive. Require matching edition, English, public-domain sources and assignment scope, plus playable byte ranges.
- [ ] Split vetted text into tracked sections, cache one transcript at a time on Blackbox, and save alignment metrics and timed text atomically. Test an unknown translation and an incomplete edition as withheld cases.
- [ ] Connect the Chapters menu, model-free playback and native seek to a published registry of verified editions. Keep Apology's original link and controls.
- [ ] Install one locked, restartable cron entry using the existing Blackbox service. Verify startup, no duplicate work, below-floor pause and visible gaps.
- [ ] Publish proven slices through the regular Classics GitHub Pages release, verify source-hosted audio there, and provide Chapter JSON for Prof's independently managed integration.

## Media capacity

Keep audio masters at the recording source. Blackbox needs one track at a time and never serves public traffic for this phase. GitHub Pages serves text, timing and a manifest, with each chapter loaded on request. Record the upstream audio URL and expected duration. A source failure permits independent reading and remains visible in status. Proof of one stream cannot guarantee future availability. A durable alternate location can use the same timing records when it serves byte-identical copies.
