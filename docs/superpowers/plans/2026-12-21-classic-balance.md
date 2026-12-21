# Classic Balance Implementation Plan

> Use Superpowers executing-plans. Track verification in repo issue #182.

**Goal** Build the approved Classic Balance reader in the existing Classics application.

**Architecture** The reader controls reading position and playback. A thin adapter reuses the current Bookclub model and Notes dialog. Both Apology voices read the same canonical paragraphs and keep independent source timings.

**Spec** ../specs/2026-12-21-classic-balance-design.md

## Work

- [ ] Add the shared reader overview using the selected Bookclub occurrence. Keep Contents, section navigation and the bottom player at their normal entry points. Verify Bookclub and direct links at desktop and phone sizes.
- [ ] Integrate the Notes drawer and its existing editor. Verify New note location, automatic book fields, passage persistence, focus return and safe saving/reopening in a disposable profile.
- [ ] Add the checked Neufeld source cues. Verify real playback, a paused and playing narrator switch, source part continuation, missing-cue fallback and the existing single-recording path.
- [ ] Run the preservation suite and check the built desktop, portrait and short landscape views. Confirm publication scope before any production step outside existing authorization.

## Review focus

- A Library launch with more than one assigned selection must select the right occurrence.
- A note created while audio and scrolling differ must capture the selected or intended text.
- Older notes without passage metadata must still edit and export.
- An alternate recording load failure must leave a working recording and readable text.
- An account change must not carry another reader’s position into the session.
