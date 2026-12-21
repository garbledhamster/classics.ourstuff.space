import test from 'node:test';
import assert from 'node:assert/strict';
import { createAudiobookProgress } from '../../assets/js/classics/audiobook-progress.js';

const edition = { id: 'one', revision: 'v1' };
const position = (time) => ({ part: 0, time, voice: 'primary', track: 0, paragraph: 1, piece: 2 });
function browser(uid = null, shared = new Map()) {
  const data = new Map();
  const localStorage = { getItem: key => shared.get(key) ?? null, setItem: (key, value) => shared.set(key, value) };
  const b = { localStorage, firebaseAuth: { currentUser: uid ? { uid } : null }, firebaseDB: {}, firestoreDoc: (_db, _collection, id) => id,
    firestoreGetDoc: async id => ({ data: () => data.get(id) || {} }),
    firestoreRunTransaction: async (_db, callback) => callback({ get: async id => ({ data: () => data.get(id) || {} }), set: (id, value) => {
      const old = data.get(id) || {}; data.set(id, { ...old, audiobookProgress: { ...old.audiobookProgress, ...value.audiobookProgress } });
    } }), setTimeout, clearTimeout };
  return { b, data, shared };
}

test('saves locally synchronously and isolates guests and accounts', async () => {
  const { b } = browser();
  const guest = createAudiobookProgress(edition, b);
  guest.save(position(12));
  assert.deepEqual(await createAudiobookProgress(edition, b).restore(), position(12));
  b.firebaseAuth.currentUser = { uid: 'alice' };
  assert.equal(await createAudiobookProgress(edition, b).restore(), null);
  b.firebaseAuth.currentUser = null;
  assert.deepEqual(await createAudiobookProgress(edition, b).restore(), position(12));
});

test('writes the latest position without changing unrelated data or editions', async () => {
  const { b, data } = browser('alice');
  data.set('alice', { notes: ['keep'], audiobookProgress: { other: { updatedAt: 1, position: position(2) } } });
  const store = createAudiobookProgress(edition, b);
  store.save(position(4)); store.save(position(8));
  await store.flush();
  const saved = data.get('alice');
  assert.deepEqual(saved.notes, ['keep']);
  assert.equal(saved.audiobookProgress.other.position.time, 2);
  assert.equal(saved.audiobookProgress[JSON.stringify(['one', 'v1'])].position.time, 8);
});

test('restores newer cloud progress and does not overwrite it with stale local data', async () => {
  const { b, data } = browser('alice');
  const store = createAudiobookProgress(edition, b);
  store.save(position(5));
  data.set('alice', { audiobookProgress: { [JSON.stringify(['one', 'v1'])]: { updatedAt: Date.now() + 10000, position: position(20) } } });
  await store.flush();
  assert.equal(data.get('alice').audiobookProgress[JSON.stringify(['one', 'v1'])].position.time, 20);
  assert.deepEqual(await store.restore(), position(20));
});

test('a pending save cannot follow a switched account', async () => {
  const { b, data } = browser('alice');
  const store = createAudiobookProgress(edition, b);
  store.save(position(9));
  b.firebaseAuth.currentUser = { uid: 'bob' };
  await store.flush();
  assert.equal(data.size, 0);
  assert.equal(await store.restore(), null);
});

test('cloud failure falls back to account local data and retries on flush', async () => {
  const { b, data } = browser('alice');
  const run = b.firestoreRunTransaction;
  b.firestoreRunTransaction = async () => { throw new Error('offline'); };
  const store = createAudiobookProgress(edition, b);
  store.save(position(11));
  await store.flush();
  b.firestoreGetDoc = async () => { throw new Error('offline'); };
  assert.deepEqual(await store.restore(), position(11));
  b.firestoreRunTransaction = run;
  await store.flush();
  assert.equal(data.get('alice').audiobookProgress[JSON.stringify(['one', 'v1'])].position.time, 11);
});

test('a save during a pending restore stays selected over an older cloud response', async () => {
  const { b } = browser('alice');
  let finish;
  b.firestoreGetDoc = () => new Promise(resolve => { finish = resolve; });
  const store = createAudiobookProgress(edition, b);
  const restoring = store.restore();
  store.save(position(42));
  finish({ data: () => ({ audiobookProgress: { [JSON.stringify(['one', 'v1'])]: { updatedAt: Date.now() + 10000, position: position(10) } } }) });
  assert.deepEqual(await restoring, position(42));
  await store.flush();
});

test('slow cloud reads do not block initial restore beyond the timeout', async () => {
  const { b } = browser('alice');
  b.firestoreGetDoc = () => new Promise(() => {});
  const store = createAudiobookProgress(edition, b);
  store.save(position(13));
  const start = Date.now();
  assert.deepEqual(await store.restore(), position(13));
  assert.ok(Date.now() - start < 1800);
  await store.flush();
});

test('profile reset clears its local positions and cancels an older session write', async () => {
  const { resetAudiobookProgress } = await import('../../assets/js/classics/audiobook-progress.js');
  const { b, data, shared } = browser('alice');
  b.localStorage.removeItem = key => shared.delete(key);
  b.localStorage.key = index => [...shared.keys()][index] ?? null;
  Object.defineProperty(b.localStorage, 'length', {get: () => shared.size});
  const active = createAudiobookProgress(edition, b);
  active.save(position(42));
  await resetAudiobookProgress(b);
  await active.flush();
  assert.equal(data.size, 0);
  assert.equal(await createAudiobookProgress(edition, b).restore(), null);
});
