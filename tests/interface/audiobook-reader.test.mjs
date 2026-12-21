import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';
import test from 'node:test';
import { availableEditions, cueAt } from '../../assets/js/classics/audiobook-reader.js';

test('separate Bookclub assignments can share a Library title without sharing the wrong recording', () => {
  const key = 'rabelais|gargantua and pantagruel';
  const first = {id: 'one-two', key, selection: 'Book I-II'};
  const later = {id: 'three-four', key, selection: 'Book III-IV'};
  const list = [first, later];
  assert.deepEqual(availableEditions(list, 'Rabelais', 'Gargantua and Pantagruel', 'Book I-II'), [first]);
  assert.deepEqual(availableEditions(list, 'Rabelais', 'Gargantua and Pantagruel', 'Book III-IV'), [later]);
  assert.deepEqual(availableEditions(list, 'Rabelais', 'Gargantua and Pantagruel', null), list);
  assert.deepEqual(availableEditions(list, 'Rabelais', 'Gargantua and Pantagruel', 'Book V'), []);
});

test('word lookup respects cue boundaries, gaps and the end of narration', () => {
  const cues = [[1.1, 1.4, 'first'], [1.4, 1.9, 'second'], [2.2, 2.6, 'third']];
  assert.equal(cueAt(cues, 0), null);
  assert.equal(cueAt(cues, 1.1), 'first');
  assert.equal(cueAt(cues, 1.4), 'second');
  assert.equal(cueAt(cues, 2), null);
  assert.equal(cueAt(cues, 2.3), 'third');
  assert.equal(cueAt(cues, 2.6), null);
});

test('Apology supplies a complete speech with ordered audio cues and contents', () => {
  const url = new URL('../../assets/reader/apology/v1/edition.json', import.meta.url);
  const {sections, audio} = JSON.parse(readFileSync(url, 'utf8'));
  assert.deepEqual(sections.map(section => section.title), [
    'The defense', 'The philosopher’s duty', 'The verdict', 'The farewell',
  ]);
  assert.ok(statSync(new URL(audio, url)).size > 1_000_000);

  let previousEnd = 0;
  let matched = 0;
  let total = 0;
  for (const section of sections) {
    assert.ok(section.start >= previousEnd);
    assert.equal(section.start, section.paragraphs.flat().find(piece => piece.length === 3)[1]);
    for (const paragraph of section.paragraphs) {
      for (const [text, start, end] of paragraph) {
        assert.ok(text.trim().length > 0);
        total++;
        if (start == null) continue;
        assert.ok(start >= previousEnd && end > start, 'Timings increase without overlap');
        previousEnd = end;
        matched++;
      }
    }
  }
  const paragraphs = sections.flatMap(section => section.paragraphs);
  assert.match(paragraphs[0].map(piece => piece[0]).join(''), /^How you, O Athenians/);
  assert.match(paragraphs.at(-1).map(piece => piece[0]).join(''), /God only knows\.$/);
  assert.ok(matched / total > 0.94, 'Spoken text should cover the complete reading');
});

test('the catalog publishes only validated chapter timing with source-hosted MP3s', () => {
  const root = new URL('../../assets/reader/', import.meta.url);
  const editions = JSON.parse(readFileSync(new URL('catalog.json', root), 'utf8'));
  assert.ok(editions.length > 0);
  for (const edition of editions) {
    assert.ok(edition.parts.length > 0 && edition.parts.length <= edition.expectedParts);
    let previousPosition = -1;
    for (const part of edition.parts) {
      assert.ok(part.position > previousPosition && part.position < edition.expectedParts);
      previousPosition = part.position;
      assert.match(part.file, /^\d+-\d+\.json$/);
      const chapter = JSON.parse(readFileSync(new URL(edition.id + '/' + edition.revision + '/' + part.file, root), 'utf8'));
      assert.match(chapter.audio, /^https:\/\/archive\.org\/download\//);
      assert.ok(chapter.metrics.coverage >= .91 && chapter.metrics.longestGap <= 50);
      assert.ok(chapter.sections[0].start < chapter.speechEnd && chapter.speechEnd <= chapter.duration);
    }
  }
});

test('both Neufeld tracks retain word coordinates in the canonical Apology', () => {
  const root = new URL('../../assets/reader/apology/v1/', import.meta.url);
  const base = JSON.parse(readFileSync(new URL('edition.json', root), 'utf8'));
  const {cues, tracks} = JSON.parse(readFileSync(new URL('bob-neufeld.json', root), 'utf8'));
  const paragraphs = base.sections.flatMap(section => section.paragraphs);
  assert.equal(tracks.length, 2);
  assert.equal(cues.length, paragraphs.length);
  let matched = 0;
  let total = 0;
  let previousTrack = 0;
  let previousEnd = 0;
  for (const [index, paragraph] of cues.entries()) {
    assert.equal(paragraph.length, paragraphs[index].length);
    total += paragraph.length;
    for (const cue of paragraph.filter(Boolean)) {
      const [track, start, end] = cue;
      if (track !== previousTrack) {
        assert.equal(track, previousTrack + 1);
        previousTrack = track;
        previousEnd = 0;
      }
      assert.ok(previousEnd <= start && start < end && end <= tracks[track].mediaDuration);
      previousEnd = end;
      matched++;
    }
  }
  assert.ok(matched / total >= .94);
  assert.match(tracks[1].audio, /apology_02_plato_64kb\.mp3$/);
});

test('passage links require a known edition shape and stable nonnegative coordinates', async () => {
  const {readerPassage, passageHref} = await import('../../assets/js/classics/reader-passages.js');
  assert.equal(readerPassage({part: 0, paragraph: 0, piece: 0}), null);
  assert.equal(passageHref({edition: 'apology', revision: 'v1', part: 0, paragraph: -1, piece: 0}), '');
  assert.equal(passageHref({edition: 'apology', revision: 'v1', part: 0, paragraph: 64, piece: 1}),
    '?reader=apology&revision=v1&part=0&paragraph=64&piece=1');
});
