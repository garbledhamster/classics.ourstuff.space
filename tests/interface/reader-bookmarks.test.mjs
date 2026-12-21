import assert from 'node:assert/strict';
import test from 'node:test';
import { readerPassage, passageHref } from '../../assets/js/classics/reader-passages.js';

const passage = {edition: 'apology', revision: 'v1', part: 0, paragraph: 2, piece: 3, section: 'The defense', quote: 'A passage'};

test('bookmarks retain audio location through normalization and deep links', () => {
  const result = readerPassage({...passage, time: 72.25, voice: 'alternate', track: 1});
  assert.equal(result.time, 72.25);
  assert.equal(result.voice, 'alternate');
  assert.equal(result.track, 1);
  const query = new URLSearchParams(passageHref(result).slice(1));
  assert.equal(query.get('time'), '72.25');
  assert.equal(query.get('voice'), 'alternate');
  assert.equal(query.get('track'), '1');
});

test('zero is a valid audio location and malformed optional fields are discarded', () => {
  const zero = readerPassage({...passage, time: 0, voice: 'primary', track: 0});
  const query = new URLSearchParams(passageHref(zero).slice(1));
  assert.equal(query.get('time'), '0');
  assert.equal(query.get('track'), '0');
  const invalid = readerPassage({...passage, time: -1, voice: 'other', track: 1.5});
  assert.equal('time' in invalid, false);
  assert.equal('voice' in invalid, false);
  assert.equal('track' in invalid, false);
});

test('bookmarks and saved progress locate the same recording after older chapters are added', async () => {
  const {readerPartIndex, savedReaderPart} = await import('../../assets/js/classics/audiobook-reader.js');
  const edition = {id:'rabelais-books-1-2', revision:'v1', parts:['1-00','1-01','1-02','1-03','1-07','1-08','2-00','2-02'].map(id=>({id}))};
  const old = {...passage, edition:edition.id, part:5};
  assert.equal(readerPartIndex(edition,old), 6);
  const current = readerPassage({...old,part:savedReaderPart(edition,7)});
  const query = new URLSearchParams(passageHref(current).slice(1));
  const restored = {...current,part:Number(query.get('part'))};
  const expanded = {...edition,parts:[{id:'1-10'},...edition.parts]};
  assert.equal(readerPartIndex(expanded,restored), 8);
  assert.equal(readerPartIndex({...edition,parts:edition.parts.slice(0,-1)},restored), -1);
});

test('bookmark immediately persists a blank note and opens its body for editing', async () => {
  const storage = new Map();
  globalThis.localStorage = {getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value)};
  const elements = new Map();
  globalThis.document = {
    readyState: 'loading', addEventListener() {}, querySelectorAll: () => [], getElementById(id) { return this.querySelector('#' + id); },
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, {
        value: '', textContent: '', style: {}, classList: {add() {}, remove() {}, toggle() {}}, querySelectorAll: () => [], addEventListener() {}, setAttribute() {},
        focus() { document.activeElement = this; }
      });
      return elements.get(selector);
    }
  };
  globalThis.window = {location: {hostname: 'localhost'}};
  const {state} = await import('../../assets/js/classics/foundation.js');
  const writing = await import('../../assets/js/classics/writing-desks.js');
  state.tagsUniverse = ['Apology'];
  writing.startBookmarkNote({book_tag: 'Apology', author: 'Plato', year: 1,
    readerPassage: {...passage, time: 72.25, voice: 'alternate', track: 1}});
  const notes = JSON.parse(storage.get('greatworks.reading.notes.v1'));
  assert.equal(notes.length, 1);
  assert.equal(notes[0].body, '');
  assert.match(notes[0].title, /Apology/);
  assert.match(notes[0].selection, /The defense/);
  assert.match(notes[0].selection, /1:12/);
  assert.equal(notes[0].readerPassage.time, 72.25);
  assert.equal(state.notesUI.editingId, notes[0].id);
  assert.equal(document.activeElement, elements.get('#editBody'));
});
