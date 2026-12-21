const editions = new Map([
  ['apology', {
    key: 'plato|apology',
    id: 'apology',
    revision: 'v1',
    title: 'Apology',
    author: 'Plato',
    translator: 'Benjamin Jowett',
    narrator: 'Phil Chenevert',
    textSource: 'https://www.gutenberg.org/ebooks/1656',
    audioSource: 'https://librivox.org/apology-version-2-by-plato/',
  }],
]);

const mediaRoot = new URL('../../reader/', import.meta.url);
let catalogRequest;
let linkedReaderOpened = false;

export function loadReaderCatalog() {
  catalogRequest ??= fetch(new URL('catalog.json?v=233d92ce88d48e6f', mediaRoot), {cache: 'no-cache'})
    .then(response => response.ok ? response.json() : [])
    .then(catalog => {
      for (const edition of catalog) editions.set(edition.id, edition);
    })
    .catch(() => {});
  return catalogRequest;
}
// Temporary playback belongs to this rendered work control. A fresh work
// view or a profile reset starts a new session without touching saved progress.
const lastPosition = new WeakMap();
let activeReader;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function button(label, className = '') {
  const node = element('button', className, label);
  node.type = 'button';
  return node;
}

function clock(seconds) {
  const whole = Math.floor(seconds || 0);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

// Find the most recent cue. Silence, omissions and front matter have no cue.
export function cueAt(cues, time) {
  let left = 0;
  let right = cues.length;
  while (left < right) {
    const mid = (left + right) >>> 1;
    if (cues[mid][0] <= time) left = mid + 1;
    else right = mid;
  }
  const cue = cues[left - 1];
  return cue && time < cue[1] ? cue[2] : null;
}

function openReader(edition, opener) {
  if (activeReader?.open) return;
  const request = new AbortController();
  const dialog = element('dialog', 'classicReader');
  const header = element('header', 'classicReaderHeader');
  const heading = element('h1', '', edition.title);
  heading.title = edition.title;
  heading.id = 'classicReaderTitle';
  dialog.setAttribute('aria-labelledby', heading.id);

  const close = button('Back to Classics', 'classicReaderBack');
  close.autofocus = true;
  close.addEventListener('click', () => dialog.close());
  const contents = element('select', 'classicReaderContents');
  contents.setAttribute('aria-label', 'Contents');
  contents.append(new Option('Contents', '', true, true));
  contents.options[0].disabled = true;
  contents.disabled = true;
  header.append(close, heading, contents);

  const book = element('div', 'classicReaderPage');
  book.tabIndex = 0;
  book.setAttribute('role', 'region');
  book.setAttribute('aria-label', 'Book text');
  const print = element('article', 'classicReaderPrint');
  const title = element('div', 'classicReaderBookTitle');
  title.append(element('p', 'classicReaderAuthor', edition.author));
  title.append(element('h2', '', edition.title));
  if (edition.translator) title.append(element('p', '', 'Translated by ' + edition.translator));
  if (edition.parts) {
    title.append(element('p', '', edition.parts.length + ' of ' + edition.expectedParts + ' recording tracks available'));
  }
  const status = element('p', 'classicReaderStatus', 'Loading the book…');
  status.setAttribute('role', 'status');
  const reading = element('div', 'classicReaderText');
  reading.append(status);
  print.append(title, reading);
  book.append(print);

  const transport = element('footer', 'classicReaderTransport');
  const back = button('−5 s');
  back.setAttribute('aria-label', 'Back 5 seconds');
  const play = button('Play', 'classicReaderPlay');
  const forward = button('+5 s');
  forward.setAttribute('aria-label', 'Forward 5 seconds');
  const elapsed = element('span', 'classicReaderTime', '0:00');
  const duration = element('span', 'classicReaderTime', '0:00');
  const seek = element('input', 'classicReaderSeek');
  seek.type = 'range';
  seek.min = '0';
  seek.max = '0';
  seek.step = '0.1';
  seek.value = '0';
  seek.setAttribute('aria-label', 'Playback position');
  const controls = element('div', 'classicReaderControls');
  const timeline = element('div', 'classicReaderTimeline');
  timeline.append(elapsed, seek, duration);
  const followLabel = element('label', 'classicReaderFollow');
  const follow = element('input');
  follow.type = 'checkbox';
  follow.checked = true;
  followLabel.append(follow, ' Follow audio');
  controls.append(back, play, forward, followLabel);
  const audioError = element('p', 'classicReaderStatus');
  audioError.setAttribute('role', 'status');
  audioError.hidden = true;
  transport.append(timeline, controls, audioError);
  const audio = element('audio');
  audio.preload = 'metadata';
  dialog.append(header, book, transport, audio);

  const cues = [];
  const sections = [];
  const account = window.firebaseAuth?.currentUser?.uid ?? 'guest';
  const stored = lastPosition.get(opener);
  const previous = stored?.account === account ? stored : null;
  let pendingTime;
  let highlighted = null;
  let frame;
  let activePart = 0;
  let loadSequence = 0;

  function sync(allowScroll = false) {
    const time = audio.currentTime;
    const tenthSecond = Math.round(time * 10) / 10;
    if (seek.valueAsNumber !== tenthSecond) seek.value = String(tenthSecond);
    const displayTime = clock(time);
    const accessibleTime = displayTime + ' of ' + clock(audio.duration);
    if (seek.getAttribute('aria-valuetext') !== accessibleTime) {
      seek.setAttribute('aria-valuetext', accessibleTime);
      elapsed.textContent = displayTime;
    }
    const current = cueAt(cues, time);
    if (current === highlighted) return;
    highlighted?.classList.remove('classicReaderSpoken');
    highlighted = current;
    current?.classList.add('classicReaderSpoken');

    if (current && follow.checked && allowScroll) {
      const bounds = book.getBoundingClientRect();
      const word = current.getBoundingClientRect();
      if (word.top < bounds.top + 36 || word.bottom > bounds.bottom - 70) {
        book.scrollTop += word.top - bounds.top - book.clientHeight * 0.32;
      }
    }
  }

  function tick() {
    sync(true);
    frame = requestAnimationFrame(tick);
  }

  function setTime(time) {
    if (!Number.isFinite(audio.duration)) {
      pendingTime = time;
      return;
    }
    audio.currentTime = Math.max(0, Math.min(audio.duration, time));
    highlighted?.classList.remove('classicReaderSpoken');
    highlighted = null;
    sync(true);
  }

  function playable(enabled) {
    for (const control of [play, back, forward, seek]) control.disabled = !enabled;
  }
  playable(false);
  audio.addEventListener('loadedmetadata', () => {
    if (!Number.isFinite(audio.duration)) return;
    seek.max = String(audio.duration);
    duration.textContent = clock(audio.duration);
    setTime(pendingTime ?? 0);
    pendingTime = undefined;
    playable(true);
  });
  audio.addEventListener('play', () => {
    audioError.hidden = true;
    play.textContent = 'Pause';
    cancelAnimationFrame(frame);
    tick();
  });
  audio.addEventListener('pause', () => {
    play.textContent = 'Play';
    cancelAnimationFrame(frame);
    sync();
  });
  audio.addEventListener('ended', () => {
    sync();
    const next = edition.parts?.[activePart + 1];
    if (next && next.position === edition.parts[activePart].position + 1) {
      void loadBook(activePart + 1, undefined, true);
    }
  });
  audio.addEventListener('seeked', () => sync());
  function reportAudioError(message) {
    audioError.textContent = message;
    audioError.hidden = false;
  }
  audio.addEventListener('error', () => {
    if (!audio.getAttribute('src')) return;
    playable(false);
    reportAudioError('The audio could not load. You can keep reading or reopen the reader to retry.');
  });
  play.addEventListener('click', async () => {
    if (!audio.paused) {
      audio.pause();
      return;
    }
    try {
      await audio.play();
    } catch {
      if (dialog.open) reportAudioError('Playback did not start. Try Play again.');
    }
  });
  back.addEventListener('click', () => setTime(audio.currentTime - 5));
  forward.addEventListener('click', () => setTime(audio.currentTime + 5));
  seek.addEventListener('input', () => setTime(seek.valueAsNumber));
  follow.addEventListener('change', () => {
    if (follow.checked && highlighted) book.scrollTop += highlighted.getBoundingClientRect().top - book.getBoundingClientRect().top - 60;
  });
  contents.addEventListener('change', () => {
    if (edition.parts) {
      const nextPart = Number(contents.value);
      contents.selectedIndex = 0;
      void loadBook(nextPart);
      return;
    }
    const section = sections[Number(contents.value)];
    if (!section) return;
    setTime(section.start);
    book.scrollTop += section.heading.getBoundingClientRect().top - book.getBoundingClientRect().top - 18;
    contents.selectedIndex = 0;
  });
  dialog.addEventListener('close', () => {
    request.abort();
    audio.pause();
    if (opener?.isConnected && audio.readyState > 0) {
      lastPosition.set(opener, {account, time: audio.currentTime, activePart});
    }
    cancelAnimationFrame(frame);
    dialog.remove();
    activeReader = null;
    if (opener?.isConnected) opener.focus({preventScroll: true});
    else document.querySelector('.subhead .tabOn')?.focus({preventScroll: true});
  }, {once: true});

  function credit(label, url) {
    const link = element('a', '', label);
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener';
    return link;
  }

  async function loadBook(partIndex = 0, resumeTime, continuePlaying = false) {
    const sequence = ++loadSequence;
    const part = edition.parts?.[partIndex];
    activePart = partIndex;
    audio.pause();
    audio.removeAttribute('src');
    audio.load();
    audioError.hidden = true;
    playable(false);
    seek.max = '0';
    duration.textContent = '0:00';
    pendingTime = resumeTime;
    highlighted = null;
    cues.length = 0;
    sections.length = 0;
    status.textContent = 'Loading the text…';
    reading.replaceChildren(status);
    book.scrollTop = 0;
    try {
      const url = new URL(edition.id + '/' + edition.revision + '/' + (part?.file ?? 'edition.json'), mediaRoot);
      if (part?.version) url.searchParams.set('v', part.version);
      const response = await fetch(url, {signal: request.signal});
      if (!response.ok) throw new Error('Book request failed');
      const data = await response.json();
      if (!dialog.open || sequence !== loadSequence) return;
      const fragment = document.createDocumentFragment();
      for (const section of data.sections) {
        const heading = element('h3', '', section.title);
        if (!edition.parts) contents.append(new Option(section.title, String(sections.length)));
        sections.push({heading, start: section.start});
        fragment.append(heading);
        for (const words of section.paragraphs) {
          const paragraph = element('p');
          for (const [text, start, end] of words) {
            if (start == null) {
              paragraph.append(text);
            } else {
              const word = element('span', '', text);
              paragraph.append(word);
              cues.push([start, end, word]);
            }
          }
          fragment.append(paragraph);
        }
      }
      const sources = element('p', 'classicReaderSources');
      const narrator = part?.reader ?? edition.narrator;
      sources.append(credit('Text at Project Gutenberg', part?.textSource ?? edition.textSource), ' · ',
        credit('Read by ' + narrator + ' for LibriVox', part?.source ?? edition.audioSource));
      fragment.append(sources);
      reading.replaceChildren(fragment);
      contents.disabled = false;
      pendingTime ??= part ? data.sections[0].start : 0;
      audio.src = new URL(data.audio, url).href;
      play.disabled = false;
      if (continuePlaying) {
        try {
          await audio.play();
        } catch {
          if (dialog.open && sequence === loadSequence) reportAudioError('Choose Play to start this chapter.');
        }
      }
    } catch (error) {
      if (error.name !== 'AbortError' && dialog.open && sequence === loadSequence) {
        status.replaceChildren('The reader could not load. ', credit('Open the text at Project Gutenberg', part?.textSource ?? edition.textSource), ' or ', credit('listen on LibriVox', part?.source ?? edition.audioSource), '.');
      }
    }
  }

  activeReader = dialog;
  document.body.append(dialog);
  dialog.showModal();
  if (edition.parts) {
    edition.parts.forEach((part, index) => contents.append(new Option(part.group + ' · ' + part.title, String(index))));
    contents.disabled = false;
  }
  void loadBook(previous?.activePart ?? 0, previous?.time);
}

export function mountReaderButtons() {
  for (const actions of document.querySelectorAll('.workActions, .libActions, tr.workRow .td-work')) {
    const owner = actions.closest('.workRow, .libCard');
    if (!owner || actions.querySelector('.classicReaderLaunch')) continue;
    const title = owner.dataset.book ?? owner.dataset.title;
    const selection = owner.matches('.workRow') ? owner.dataset.selection ?? '' : null;
    const matches = availableEditions(editions.values(), owner.dataset.author, title, selection);
    const launches = matches.map(edition => {
      const label = matches.length > 1 && edition.selection ? 'Open ' + edition.selection : 'Open reader';
      const launch = button(label, 'btn classicReaderLaunch');
      launch.setAttribute('aria-haspopup', 'dialog');
      launch.addEventListener('click', () => openReader(edition, launch));
      return launch;
    });
    if (actions.matches('.td-work')) actions.append(...launches);
    else if (launches.length) actions.prepend(...launches);
  }
}

export function availableEditions(catalog, author, title, selection) {
  const key = (author + '|' + title).toLowerCase();
  return [...catalog].filter(edition => edition.key === key && (
    selection === null || !edition.selection || edition.selection === selection
  ));
}

export function openLinkedReader() {
  if (linkedReaderOpened) return;
  const id = new URLSearchParams(location.search).get('reader');
  const edition = editions.get(id);
  if (edition) {
    linkedReaderOpened = true;
    openReader(edition);
  }
}
