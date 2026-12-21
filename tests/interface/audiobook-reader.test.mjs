import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';
import test from 'node:test';
import { cueAt } from '../../assets/js/classics/audiobook-reader.js';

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
