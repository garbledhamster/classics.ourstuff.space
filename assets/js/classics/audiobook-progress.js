// Progress is scoped to both the authenticated account and the exact edition.
// Guests never inherit an account's position, or vice versa.
const READ_TIMEOUT_MS = 1000;
const SAVE_DELAY_MS = 20000;
const LOCAL_PREFIX = 'classics.audiobook.progress:';
const profiles = new WeakMap();

function accountScope(browser, uid) {
  if (!profiles.has(browser)) profiles.set(browser, new Map());
  const accounts = profiles.get(browser);
  if (!accounts.has(uid)) accounts.set(uid, {generation:0, writes:new Set()});
  return accounts.get(uid);
}

export async function resetAudiobookProgress(browser = window) {
  const uid = browser.firebaseAuth?.currentUser?.uid || null;
  const scope = accountScope(browser, uid);
  scope.generation++;
  try {
    const prefix = LOCAL_PREFIX + '[' + JSON.stringify(uid) + ',';
    const storage = browser.localStorage;
    for (let i = storage.length - 1; i >= 0; i--) {
      const key = storage.key(i);
      if (key?.startsWith(prefix)) storage.removeItem(key);
    }
  } catch { /* Storage can be unavailable. */ }
  await Promise.allSettled(scope.writes);
}

export function createAudiobookProgress(edition, browser = window) {
  const uid = browser.firebaseAuth?.currentUser?.uid || null;
  const scope = accountScope(browser, uid);
  const generation = scope.generation;
  const editionKey = JSON.stringify([edition.id, edition.revision]);
  const storageKey = LOCAL_PREFIX + JSON.stringify([uid, edition.id, edition.revision]);
  let timer = null;
  let running = null;
  let clock = 0;
  let memory = null;
  let saves = 0;
  const sameAccount = () => scope.generation === generation && (browser.firebaseAuth?.currentUser?.uid || null) === uid;
  const validPosition = position => position && Number.isFinite(position.time) && position.time >= 0 &&
    ['primary', 'alternate'].includes(position.voice) &&
    [position.part, position.track, position.paragraph, position.piece].every(value => Number.isSafeInteger(value) && value >= 0);
  const valid = entry => entry && Number.isFinite(entry.updatedAt) && validPosition(entry.position);
  function readLocal() {
    try {
      const entry = JSON.parse(browser.localStorage.getItem(storageKey));
      if (valid(entry)) return entry;
    } catch { /* Storage can be unavailable or contain obsolete data. */ }
    return memory;
  }
  function writeLocal(entry) {
    memory = entry;
    try { browser.localStorage.setItem(storageKey, JSON.stringify(entry)); } catch { /* Keep this session usable. */ }
  }
  const cloudAvailable = () => Boolean(uid && browser.firebaseDB && browser.firestoreDoc && browser.firestoreGetDoc && browser.firestoreRunTransaction);
  const ref = () => browser.firestoreDoc(browser.firebaseDB, 'userPrivate', uid);
  const newest = (local, remote) => valid(remote) && (!valid(local) || remote.updatedAt >= local.updatedAt) ? remote : local;
  function schedule() {
    if (timer !== null) return;
    timer = browser.setTimeout(() => { timer = null; void flush(); }, SAVE_DELAY_MS);
  }
  async function restore() {
    if (!sameAccount()) return null;
    let local = readLocal();
    if (cloudAvailable()) {
      let timeout;
      const savesAtStart = saves;
      try {
        const result = await Promise.race([
          browser.firestoreGetDoc(ref()).then(snapshot => snapshot.data()?.audiobookProgress?.[editionKey]),
          new Promise(resolve => { timeout = browser.setTimeout(() => resolve(null), READ_TIMEOUT_MS); }),
        ]);
        if (!sameAccount()) return null;
        local = readLocal(); // A save made while the network was pending wins when newer.
        if (valid(result)) clock = Math.max(clock, result.updatedAt);
        // A deliberate action taken during this request is newer than the
        // response, even when the other device's wall clock runs ahead.
        if (saves !== savesAtStart && valid(local) && valid(result) && local.updatedAt <= result.updatedAt) {
          local = { ...local, updatedAt: ++clock, dirty: true };
          writeLocal(local);
        }
        const selected = newest(local, result);
        if (selected !== local && valid(selected)) writeLocal({ ...selected, dirty: false });
        local = selected;
      } catch { /* Local progress remains available offline. */ }
      finally { if (timeout !== undefined) browser.clearTimeout(timeout); }
    }
    if (!sameAccount()) return null;
    if (valid(local)) clock = Math.max(clock, local.updatedAt);
    if (local?.dirty && cloudAvailable()) schedule();
    return valid(local) ? { ...local.position } : null;
  }
  function save(position, { immediate = false } = {}) {
    if (!sameAccount() || !validPosition(position)) return;
    const previous = readLocal();
    saves++;
    clock = Math.max(Date.now(), clock + 1, (previous?.updatedAt || 0) + 1);
    writeLocal({ position: { ...position }, updatedAt: clock, dirty: Boolean(uid) });
    if (uid && cloudAvailable()) {
      if (immediate) void flush(); else schedule();
    }
  }
  async function flush() {
    if (timer !== null) { browser.clearTimeout(timer); timer = null; }
    if (!sameAccount() || !cloudAvailable()) return;
    if (running) { await running; if (sameAccount() && readLocal()?.dirty) return flush(); return; }
    const entry = readLocal();
    if (!valid(entry) || !entry.dirty) return;
    running = (async () => {
      try {
        let remote;
        await browser.firestoreRunTransaction(browser.firebaseDB, async transaction => {
          if (!sameAccount()) throw new Error('Account changed');
          const snapshot = await transaction.get(ref());
          if (!sameAccount()) throw new Error('Account changed');
          remote = snapshot.data()?.audiobookProgress?.[editionKey];
          if (valid(remote) && remote.updatedAt >= entry.updatedAt) return;
          transaction.set(ref(), { audiobookProgress: { [editionKey]: { position: entry.position, updatedAt: entry.updatedAt } } }, { merge: true });
        });
        if (!sameAccount()) return;
        const current = readLocal();
        if (valid(remote)) clock = Math.max(clock, remote.updatedAt);
        if (current?.updatedAt === entry.updatedAt) {
          const selected = newest(entry, remote);
          writeLocal({ ...selected, dirty: false });
        }
      } catch { /* Retain dirty local data for the next flush or restore. */ }
    })();
    const write = running;
    scope.writes.add(write);
    await write;
    scope.writes.delete(write);
    running = null;
  }
  return { restore, save, flush };
}
