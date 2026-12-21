import {readerPassage} from './reader-passages.js';

const editions = new Map([
  ['apology', {
    key: 'plato|apology',
    id: 'apology',
    revision: 'v1',
    title: 'Apology',
    author: 'Plato',
    translator: 'Benjamin Jowett',
    narrator: 'Phil Chenevert',
    alternate: {name: 'Bob Neufeld', file: 'bob-neufeld.json?v=b6b472c45a013f13', source: 'https://librivox.org/apology-by-plato/'},
    textSource: 'https://www.gutenberg.org/ebooks/1656',
    audioSource: 'https://librivox.org/apology-version-2-by-plato/',
  }],
]);

const mediaRoot = new URL('../../reader/', import.meta.url);
let catalogRequest;
let linkedReaderOpened = false;

export function loadReaderCatalog() {
  catalogRequest ??= fetch(new URL('catalog.json?v=9e94ff8ef4099853', mediaRoot), {cache: 'no-cache'})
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

function openReader(edition, opener, requestedPassage) {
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
  const headerActions = element('div', 'classicReaderHeaderActions');
  const panelButton = button('Book panel', 'classicReaderPanelToggle');
  panelButton.setAttribute('aria-controls', 'classicReaderPanel');
  panelButton.setAttribute('aria-expanded', 'false');
  const openNotes = button('Notes');
  openNotes.setAttribute('aria-haspopup', 'dialog');
  headerActions.append(panelButton, openNotes);
  header.append(close, heading, headerActions);
  const panel = element('aside', 'classicReaderPanel');
  panel.id = 'classicReaderPanel';
  panel.setAttribute('aria-label', 'Book information');
  const picker = element('select', 'classicReaderPanelPicker');
  picker.setAttribute('aria-label', 'Book panel view');
  picker.append(new Option('Overview', 'overview'), new Option('Contents', 'contents'));
  const overview = element('div', 'classicReaderOverview');
  const chapterList = element('nav', 'classicReaderChapterList');
  chapterList.setAttribute('aria-label', 'Contents');
  chapterList.hidden = true;
  panel.append(picker, overview, chapterList);
  const workKey = opener?.closest('.workRow')?.dataset.workkey;
  const work = element('div', 'classicReaderWork');
  function closePhonePanel() {
    if (!panel.classList.contains('classicReaderPanelOpen')) return;
    panel.classList.remove('classicReaderPanelOpen');
    panelButton.setAttribute('aria-expanded', 'false');
    panelButton.focus();
  }
  panelButton.addEventListener('click', () => {
    if (panel.classList.contains('classicReaderPanelOpen')) { closePhonePanel(); return; }
    panel.classList.add('classicReaderPanelOpen');
    panelButton.setAttribute('aria-expanded', 'true');
    picker.focus();
  });
  picker.addEventListener('change', () => {
    overview.hidden = picker.value !== 'overview';
    chapterList.hidden = picker.value !== 'contents';
  });
  let siteContext;
  const siteReady = import('./reader-site-context.js').then(module => {
    if (!dialog.open) return;
    siteContext = module;
    let attempts = 0;
    const show = () => {
      if (!dialog.open) return;
      module.showReaderOverview(overview, edition, workKey, () => dialog.close());
      if (!module.readerWork(edition, workKey) && attempts++ < 30) setTimeout(show, 150);
    };
    show();
  });

  const book = element('div', 'classicReaderPage');
  book.tabIndex = 0;
  book.setAttribute('role', 'region');
  book.setAttribute('aria-label', 'Book text');
  const print = element('article', 'classicReaderPrint');
  const title = element('div', 'classicReaderBookTitle');
  title.append(element('p', 'classicReaderAuthor', [edition.author, edition.translator && 'Translated by ' + edition.translator].filter(Boolean).join(' · ')));
  if (edition.parts) {
    title.append(element('p', '', edition.parts.length + ' of ' + edition.expectedParts + ' recording tracks available'));
  }
  const status = element('p', 'classicReaderStatus', 'Loading the book…');
  status.setAttribute('role', 'status');
  const reading = element('div', 'classicReaderText');
  reading.append(status);
  print.append(title, reading);
  book.append(print);
  work.append(panel, book);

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
  const newNote = button('New note', 'classicReaderNewNote');
  newNote.setAttribute('aria-haspopup', 'dialog');
  controls.append(back, play, forward, newNote);
  const options = element('details', 'classicReaderOptions');
  options.append(element('summary', '', 'Audio options'), followLabel);
  const extras = element('div', 'classicReaderExtras');
  const voice = element('select', 'classicReaderNarrator');
  voice.setAttribute('aria-label', 'Narrator');
  voice.hidden = true;
  if (edition.alternate) voice.append(new Option(edition.narrator, 'primary'), new Option(edition.alternate.name, 'alternate'));
  extras.append(voice, options);
  const audioError = element('p', 'classicReaderStatus');
  audioError.setAttribute('role', 'status');
  audioError.hidden = true;
  const dock = element('div', 'classicReaderDock');
  dock.append(controls, timeline, extras);
  transport.append(dock, audioError);
  const audio = element('audio');
  audio.preload = 'metadata';
  dialog.append(header, work, transport, audio);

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
  let closeNotes;
  const paragraphs = [];
  let alternate;
  let alternativeTrack = 0;
  let alternateActive = false;
  let primaryURL;
  let resumePlayback = false;
  let speechEnd = Infinity;

  function playLoaded() {
    audio.play().catch(() => reportAudioError('Choose Play to continue listening.'));
  }
  function applyVoice(track, time, playing) {
    alternativeTrack = track;
    const source = alternateActive ? alternate.tracks[track] : null;
    const url = source?.audio ?? primaryURL;
    speechEnd = source?.speechEnd ?? Infinity;
    cues.length = 0;
    for (const paragraph of paragraphs) {
      for (const [index, word] of paragraph.words.entries()) {
        const timing = alternateActive ? alternate.cues[paragraph.index][index]
          : word.start == null ? null : [0, word.start, word.end];
        if (timing?.[0] === track) cues.push([timing[1], timing[2], word.node]);
      }
    }
    highlighted?.classList.remove('classicReaderSpoken');
    highlighted = null;
    if (audio.src === url && Number.isFinite(audio.duration)) {
      setTime(time);
      if (playing && audio.paused) playLoaded();
    } else {
      audio.pause();
      playable(false);
      audioError.hidden = true;
      pendingTime = time;
      resumePlayback = playing;
      audio.src = url;
      play.disabled = false;
    }
  }
  function alignToPassage(target, playing, scroll = true) {
    const entry = paragraphs[target.paragraph];
    if (!entry) return false;
    const piece = Math.min(target.piece, entry.words.length - 1);
    let match = null;
    for (let distance = 0; distance < entry.words.length && !match; distance++) {
      for (const i of [piece - distance, piece + distance]) {
        const word = entry.words[i];
        if (!word) continue;
        match = alternateActive ? alternate.cues[entry.index][i]
          : word.start == null ? null : [0, word.start];
        if (match) break;
      }
    }
    const [track, time] = match ?? [0, alternateActive ? alternate.tracks[0].speechStart : 0];
    applyVoice(track, time, playing);
    if (scroll) book.scrollTop += (entry.words[piece]?.node ?? entry.node).getBoundingClientRect().top - book.getBoundingClientRect().top - 38;
    return true;
  }
  function advanceVoice() {
    const next = alternate.tracks[alternativeTrack + 1];
    if (next) applyVoice(alternativeTrack + 1, next.speechStart, true);
    else audio.pause();
  }
  voice.addEventListener('change', () => {
    if (!alternate) return;
    const ambient = highlighted?.isConnected ? {
      paragraph: Number(highlighted.closest('p').dataset.paragraph), piece: Number(highlighted.dataset.piece)
    } : currentPassage();
    const playing = !audio.paused || resumePlayback;
    alternateActive = voice.value === 'alternate';
    if (ambient) alignToPassage(ambient, playing, false);
  });

  function currentPassage() {
    const selection = window.getSelection();
    const selected = selection?.toString().trim();
    const anchor = selection?.rangeCount ? selection.getRangeAt(0).startContainer : null;
    const selectedNode = anchor?.nodeType === Node.ELEMENT_NODE ? anchor : anchor?.parentElement;
    const selectedParagraph = selectedNode?.closest('p[data-paragraph]');
    const useSelection = selected && selectedParagraph && reading.contains(selectedParagraph);
    const word = useSelection ? selectedNode : follow.checked ? highlighted : null;
    const pointer = word?.closest('p[data-paragraph]');
    const visibleTop = book.getBoundingClientRect().top + 24;
    const entry = pointer ? paragraphs[Number(pointer.dataset.paragraph)]
      : paragraphs.find(item => item.node.getBoundingClientRect().bottom > visibleTop) ?? paragraphs[0];
    if (!entry) return null;
    return readerPassage({
      edition: edition.id, revision: edition.revision, part: activePart, paragraph: entry.index,
      piece: Number(word?.dataset.piece ?? 0), section: entry.title,
      quote: useSelection ? selected : entry.node.textContent.trim()
    });
  }
  function noteContext() {
    const assigned = siteContext?.readerWork(edition, workKey);
    return {
      book_tag: assigned?.work.title ?? edition.title, author: assigned?.author ?? edition.author,
      year: assigned?.year, selection: assigned?.work.selection || edition.selection,
      readerPassage: currentPassage()
    };
  }
  for (const [trigger, draft] of [[openNotes, false], [newNote, true]]) {
    trigger.addEventListener('click', async () => {
      const snapshot = currentPassage();
      await siteReady;
      if (!dialog.open || !siteContext) return;
      closeNotes = siteContext.showReaderNotes(() => ({...noteContext(), readerPassage: snapshot}), trigger, draft);
    });
  }
  dialog.addEventListener('cancel', event => {
    if (!panel.classList.contains('classicReaderPanelOpen')) return;
    event.preventDefault();
    closePhonePanel();
  });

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
    if (alternateActive && audio.currentTime >= speechEnd) { advanceVoice(); return; }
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
    if (resumePlayback) {
      resumePlayback = false;
      playLoaded();
    }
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
    if (alternateActive) { advanceVoice(); return; }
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
  function showChapters(titles) {
    chapterList.replaceChildren(...titles.map((title, index) => {
      const chapter = button(title);
      chapter.addEventListener('click', () => {
        closePhonePanel();
        activeChapter(index);
        if (edition.parts) {
          void loadBook(index);
          return;
        }
        const section = sections[index];
        if (!section) return;
        if (alternateActive) alignToPassage({paragraph: section.paragraph, piece: 0}, !audio.paused, false);
        else setTime(section.start);
        book.scrollTop += section.heading.getBoundingClientRect().top - book.getBoundingClientRect().top - 18;
      });
      return chapter;
    }));
  }
  function activeChapter(index) {
    for (const [i, chapter] of [...chapterList.children].entries()) {
      chapter.setAttribute('aria-current', String(i === index));
    }
  }
  dialog.addEventListener('close', () => {
    request.abort();
    closeNotes?.();
    audio.pause();
    if (opener?.isConnected && audio.readyState > 0) {
      lastPosition.set(opener, {account, time: audio.currentTime, activePart, alternateActive, passage: currentPassage()});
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

  async function loadBook(partIndex = 0, resumeTime, continuePlaying = false, target) {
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
    resumePlayback = false;
    highlighted = null;
    cues.length = 0;
    sections.length = 0;
    paragraphs.length = 0;
    status.textContent = 'Loading the text…';
    reading.replaceChildren(status);
    book.scrollTop = 0;
    try {
      const url = new URL(edition.id + '/' + edition.revision + '/' + (part?.file ?? 'edition.json'), mediaRoot);
      if (part?.version) url.searchParams.set('v', part.version);
      const response = await fetch(url, {signal: request.signal});
      if (!response.ok) throw new Error('Book request failed');
      const data = await response.json();
      if (edition.alternate) {
        try {
          const response = await fetch(new URL(edition.alternate.file, url), {signal: request.signal});
          if (response.ok) {
            const candidate = await response.json();
            const text = data.sections.flatMap(section => section.paragraphs);
            if (candidate.tracks?.length && candidate.cues?.length === text.length &&
                text.every((words, index) => words.length === candidate.cues[index]?.length)) alternate = candidate;
          }
        } catch (error) {
          if (error.name === 'AbortError') return;
        }
      }
      if (!dialog.open || sequence !== loadSequence) return;
      const fragment = document.createDocumentFragment();
      for (const section of data.sections) {
        const heading = element('h3', '', section.title);
        sections.push({heading, start: section.start, paragraph: paragraphs.length});
        fragment.append(heading);
        for (const words of section.paragraphs) {
          const paragraph = element('p');
          const index = paragraphs.length;
          paragraph.dataset.paragraph = String(index);
          const rendered = words.map(([text, start, end], piece) => {
            const word = element('span', '', text);
            word.dataset.piece = String(piece);
            paragraph.append(word);
            return {node: word, start, end};
          });
          paragraphs.push({node: paragraph, index, words: rendered, title: section.title});
          fragment.append(paragraph);
        }
      }
      const sources = element('p', 'classicReaderSources');
      const narrator = part?.reader ?? edition.narrator;
      sources.append(credit('Text at Project Gutenberg', part?.textSource ?? edition.textSource), ' · ',
        credit('Read by ' + narrator + ' for LibriVox', part?.source ?? edition.audioSource));
      if (alternate) sources.append(' · ', credit('Read by ' + edition.alternate.name + ' for LibriVox', edition.alternate.source));
      fragment.append(sources);
      reading.replaceChildren(fragment);
      if (!edition.parts) showChapters(data.sections.map(section => section.title));
      activeChapter(partIndex);
      primaryURL = new URL(data.audio, url).href;
      alternateActive = Boolean(alternate && (previous?.alternateActive ?? true));
      voice.hidden = !alternate;
      voice.value = alternateActive ? 'alternate' : 'primary';
      const start = alternateActive ? alternate.tracks[0].speechStart : part ? data.sections[0].start : 0;
      if (!(target && alignToPassage(target, continuePlaying))) applyVoice(0, resumeTime ?? start, continuePlaying);
    } catch (error) {
      if (error.name !== 'AbortError' && dialog.open && sequence === loadSequence) {
        status.replaceChildren('The reader could not load. ', credit('Open the text at Project Gutenberg', part?.textSource ?? edition.textSource), ' or ', credit('listen on LibriVox', part?.source ?? edition.audioSource), '.');
      }
    }
  }

  activeReader = dialog;
  document.body.append(dialog);
  dialog.showModal();
  if (edition.parts) showChapters(edition.parts.map(part => part.group + ' · ' + part.title));
  const target = requestedPassage ?? (edition.alternate ? previous?.passage : null);
  const partIndex = target?.part ?? previous?.activePart ?? 0;
  void loadBook(partIndex < (edition.parts?.length ?? 1) ? partIndex : 0, previous?.time, false, target);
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
    const params = new URLSearchParams(location.search);
    const target = params.has('paragraph') && params.get('revision') === edition.revision
      ? readerPassage({
        edition: id, revision: params.get('revision'), part: Number(params.get('part')),
        paragraph: Number(params.get('paragraph')), piece: Number(params.get('piece'))
      }) : null;
    openReader(edition, undefined, target);
  }
}
