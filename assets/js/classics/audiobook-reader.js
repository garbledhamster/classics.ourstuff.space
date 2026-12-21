import {readerPassage} from './reader-passages.js';
import {createAudiobookProgress} from './audiobook-progress.js';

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
  catalogRequest ??= fetch(new URL('catalog.json?v=56834d0d7b9f534c', mediaRoot), {cache: 'no-cache'})
    .then(response => response.ok ? response.json() : [])
    .then(catalog => {
      for (const edition of catalog) editions.set(edition.id, edition);
    })
    .catch(() => {});
  return catalogRequest;
}
let activeReader;

// Older links stored the visible index. Keep those first public track orders
// so filling a gap does not move a reader's saved note or listening position.
const legacyTrackOrder = new Map([
  ['rabelais-books-1-2', ['1-00','1-01','1-02','1-07','1-08','2-00','2-02','2-03','2-04']],
  ['rabelais-books-3-4', ['3-00','3-01','3-02','3-03','3-04','3-05','3-06','3-07','3-08','3-09','3-11','3-14',
    '3-16','3-17','3-18','3-19','3-20','3-21','3-23','3-24','3-27','3-29','3-30','3-31','3-32','3-33','3-34',
    '3-35','3-37','3-43','3-44','3-48','3-49','3-52']]
]);
const STABLE_TRACK_START = 1000000;
const TRACKS_PER_BOOK = 10000;

export function savedReaderPart(edition, index) {
  const id = edition.parts?.[index]?.id;
  if (!id) return index;
  const [book, track] = id.split('-').map(Number);
  return STABLE_TRACK_START + book * TRACKS_PER_BOOK + track;
}

export function readerPartIndex(edition, target) {
  const part = target?.part ?? 0;
  if (!edition.parts) return part === 0 ? 0 : -1;
  if (part >= STABLE_TRACK_START) {
    return edition.parts.findIndex((_, index) => savedReaderPart(edition,index) === part);
  }
  const legacyId = edition.revision === 'v1' && legacyTrackOrder.get(edition.id)?.[part];
  return legacyId ? edition.parts.findIndex(track => track.id === legacyId) : part;
}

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

function transportIcon(shape) {
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  icon.setAttribute('viewBox', '0 0 24 24');
  icon.setAttribute('aria-hidden', 'true');
  icon.setAttribute('focusable', 'false');
  const path = document.createElementNS(icon.namespaceURI, 'path');
  path.setAttribute('d', shape);
  icon.append(path);
  return icon;
}

function skipControls(dialog, controls, back, forward, seekBy) {
  const presets = [5, 10, 15, 20, 30];
  const storageKey = 'classics.reader.skipSeconds';
  const valid = seconds => Number.isInteger(seconds) && seconds >= 1 && seconds <= 999;
  let seconds = 5;
  try {
    const saved = Number(localStorage.getItem(storageKey));
    if (valid(saved)) seconds = saved;
  } catch { /* A restricted browser can still change the interval in this reader. */ }

  const popup = element('div', 'classicReaderSkipPopup');
  popup.id = 'classicReaderSkipPopup';
  popup.setAttribute('role', 'dialog');
  popup.setAttribute('aria-label', 'Skip interval');
  popup.hidden = true;
  const close = button('Close skip interval', 'classicReaderSkipClose');
  close.setAttribute('aria-label', 'Close skip interval');
  close.replaceChildren(transportIcon('M6 6l12 12M18 6L6 18'));
  const heading = element('div', 'classicReaderSkipHeading');
  heading.append(element('span', '', 'Skip interval'), close);
  const choices = element('div', 'classicReaderSkipChoices');
  const options = presets.map(value => {
    const option = button(value + ' seconds');
    option.addEventListener('click', () => save(value));
    return option;
  });
  const custom = button('Custom');
  choices.append(...options, custom);
  const form = element('form', 'classicReaderSkipForm');
  const field = element('input');
  field.id = 'classicReaderCustomSeconds';
  field.type = 'number';
  field.min = '1';
  field.max = '999';
  field.required = true;
  const label = element('label', '', 'Seconds');
  label.htmlFor = field.id;
  const apply = button('Apply');
  apply.type = 'submit';
  form.append(label, field, apply);
  popup.append(heading, choices, form);
  let opener;
  let pressTimer;
  let pressStart;
  let heldButton;

  const skips = [
    {control: back, direction: -1, label: 'Back', shape: 'M8 4 4 8l4 4M4 8h10a6 6 0 1 1-5.2 9'},
    {control: forward, direction: 1, label: 'Forward', shape: 'm16 4 4 4-4 4m4-4H10a6 6 0 1 0 5.2 9'},
  ];
  function updateLabels() {
    for (const skip of skips) {
      skip.amount.textContent = (skip.direction < 0 ? '−' : '+') + seconds + 's';
      skip.control.setAttribute('aria-label', skip.label + ' ' + seconds + (seconds === 1 ? ' second' : ' seconds'));
    }
    presets.forEach((value, index) => options[index].setAttribute('aria-pressed', String(value === seconds)));
    custom.setAttribute('aria-pressed', String(!presets.includes(seconds)));
  }
  function cancelPress() {
    clearTimeout(pressTimer);
    pressStart = undefined;
  }
  function dismiss(restoreFocus = true) {
    cancelPress();
    if (!opener) return false;
    const previous = opener;
    opener = undefined;
    popup.hidden = true;
    previous.setAttribute('aria-expanded', 'false');
    if (restoreFocus) previous.focus({preventScroll:true});
    return true;
  }
  function open(control) {
    if (control.disabled || opener === control) return;
    dismiss(false);
    opener = control;
    control.parentElement.append(popup);
    control.setAttribute('aria-expanded', 'true');
    form.hidden = true;
    popup.hidden = false;
    (options[presets.indexOf(seconds)] ?? custom).focus({preventScroll:true});
  }
  function save(value) {
    seconds = value;
    try { localStorage.setItem(storageKey, String(value)); } catch { /* Keep the session setting. */ }
    updateLabels();
    dismiss();
  }

  close.addEventListener('click', () => dismiss());
  custom.addEventListener('click', () => {
    field.value = seconds;
    form.hidden = false;
    field.focus();
    field.select();
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (valid(field.valueAsNumber)) save(field.valueAsNumber);
  });
  dialog.addEventListener('pointerdown', event => {
    if (opener && !(opener.contains(event.target) || popup.contains(event.target))) dismiss(false);
  }, {capture:true});
  dialog.addEventListener('focusin', event => {
    if (opener && !(opener.contains(event.target) || popup.contains(event.target))) dismiss(false);
  });
  for (const skip of skips) {
    const {control, direction, shape} = skip;
    const anchor = element('div', 'classicReaderSkipAnchor');
    skip.amount = element('span');
    control.append(transportIcon(shape), skip.amount);
    control.title = 'Hold for skip interval · Alt+↓';
    control.setAttribute('aria-keyshortcuts', 'Alt+ArrowDown');
    control.setAttribute('aria-haspopup', 'dialog');
    control.setAttribute('aria-controls', popup.id);
    control.setAttribute('aria-expanded', 'false');
    control.replaceWith(anchor);
    anchor.append(control);
    control.addEventListener('pointerdown', event => {
      if (!event.isPrimary || event.button !== 0) return;
      cancelPress();
      heldButton = undefined;
      pressStart = {x:event.clientX, y:event.clientY};
      pressTimer = setTimeout(() => {
        heldButton = control;
        open(control);
      }, 500);
    });
    control.addEventListener('pointermove', event => {
      if (pressStart && Math.hypot(event.clientX - pressStart.x, event.clientY - pressStart.y) > 10) cancelPress();
    });
    for (const name of ['pointerup', 'pointercancel', 'pointerleave']) control.addEventListener(name, cancelPress);
    control.addEventListener('contextmenu', event => {
      event.preventDefault();
      if (event.pointerType !== 'touch') open(control);
    });
    control.addEventListener('keydown', event => {
      if (!event.altKey || event.key !== 'ArrowDown') return;
      event.preventDefault();
      open(control);
    });
    control.addEventListener('click', event => {
      if (event.detail && heldButton === control) {
        heldButton = undefined;
        return;
      }
      dismiss(false);
      seekBy(direction * seconds);
    });
  }
  controls.append(popup);
  updateLabels();
  return dismiss;
}

function clock(seconds) {
  const whole = Math.floor(seconds || 0);
  return Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
}

// Find the most recent cue. Silence, omissions and front matter have no cue.
function cueIndex(cues, time) {
  let left = 0;
  let right = cues.length;
  while (left < right) {
    const mid = (left + right) >>> 1;
    if (cues[mid][0] <= time) left = mid + 1;
    else right = mid;
  }
  return left - 1;
}

export function cueAt(cues, time) {
  const cue = cues[cueIndex(cues, time)];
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
  const picker = element('div', 'classicReaderPanelTabs');
  picker.setAttribute('role', 'tablist');
  picker.setAttribute('aria-label', 'Book panel view');
  const overview = element('div', 'classicReaderOverview');
  const chapterList = element('div', 'classicReaderChapterList');
  const tabs = [
    ['Overview', overview, 'M3 5h18v14H3Zm5 0v14m4-10h5m-5 4h5'],
    ['Contents', chapterList, 'M9 6h12M9 12h12M9 18h12M3 6h1m-1 6h1m-1 6h1']
  ].map(([label, target, shape]) => {
    const tab = button(label);
    tab.prepend(transportIcon(shape));
    tab.id = 'classicReaderTab' + label;
    target.id = 'classicReaderPanel' + label;
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-controls', target.id);
    target.setAttribute('role', 'tabpanel');
    target.setAttribute('aria-labelledby', tab.id);
    target.tabIndex = 0;
    picker.append(tab);
    return {tab, target};
  });
  function selectTab(index, focus = false) {
    tabs.forEach(({tab, target}, position) => {
      const selected = index === position;
      tab.setAttribute('aria-selected', String(selected));
      tab.tabIndex = selected ? 0 : -1;
      target.hidden = !selected;
      if (selected && focus) tab.focus();
    });
  }
  tabs.forEach(({tab}, index) => {
    tab.addEventListener('click', () => selectTab(index));
    tab.addEventListener('keydown', event => {
      let next;
      if (event.key === 'Home') next = 0;
      else if (event.key === 'End') next = tabs.length - 1;
      else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') next = (index + 1) % tabs.length;
      else return;
      event.preventDefault();
      selectTab(next, true);
    });
  });
  selectTab(0);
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
    picker.querySelector('[aria-selected="true"]').focus();
  });
  let siteContext;
  const siteReady = import('./reader-site-context.js').then(module => {
    if (!dialog.open) return;
    siteContext = module;
    updateBookmark();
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
  const back = button('', 'classicReaderSkip');
  const play = button('', 'classicReaderPlay');
  const forward = button('', 'classicReaderSkip');
  const playIcon = transportIcon('m8 5 11 7-11 7Z');
  const pauseIcon = transportIcon('M8 5h3v14H8ZM14 5h3v14h-3Z');
  function showPlaybackButton(playing) {
    const label = playing ? 'Pause' : 'Play';
    play.replaceChildren(playing ? pauseIcon : playIcon);
    play.setAttribute('aria-label', label);
    play.title = label;
  }
  showPlaybackButton(false);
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
  const bookmark = button('Bookmark', 'classicReaderNewNote');
  bookmark.prepend(transportIcon('M6 4h12v16l-6-4-6 4Z'));
  bookmark.setAttribute('aria-haspopup', 'dialog');
  bookmark.disabled = true;
  controls.append(back, play, forward, bookmark);
  const dismissSkip = skipControls(dialog, controls, back, forward, offset => seekTo(audio.currentTime + offset));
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
  const players = [element('audio'), element('audio')];
  for (const player of players) player.preload = 'metadata';
  let audio = players[0];
  audio.dataset.current = '';
  dialog.append(header, work, transport, ...players);

  const cues = [];
  const sections = [];
  let progress;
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
  let positionChanged = false;
  let lastLocalSave = 0;
  let currentSection = -1;
  let switchingPassage;

  function playLoaded() {
    audio.play().catch(() => reportAudioError('Choose Play to continue listening.'));
  }
  function audioReady() {
    if (!Number.isFinite(audio.duration)) return;
    seek.max = String(audio.duration);
    duration.textContent = clock(audio.duration);
    setTime(pendingTime ?? audio.currentTime);
    pendingTime = undefined;
    switchingPassage = undefined;
    playable(true);
    audioError.hidden = true;
    if (resumePlayback) {
      resumePlayback = false;
      playLoaded();
    }
    warmOtherVoice();
    recordPosition();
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
    const previousAudio = audio;
    if (audio.src !== url) {
      audio = players.find(player => player.src === url) ??
        (previousAudio.hasAttribute('src') ? players.find(player => player !== previousAudio) : previousAudio);
      delete previousAudio.dataset.current;
      audio.dataset.current = '';
      if (previousAudio !== audio) previousAudio.pause();
      cancelAnimationFrame(frame);
      if (audio.src !== url) audio.src = url;
      else if (audio.error) audio.load();
    }
    pendingTime = time;
    resumePlayback = playing;
    if (audio.readyState >= 1) {
      audioReady();
      return;
    }
    playable(false);
    play.disabled = false;
    showPlaybackButton(playing);
    if (previousAudio !== audio) reportAudioError('Loading narrator…');
  }
  function matchPassage(entry, piece, asAlternate) {
    for (let distance = 0; distance < entry.words.length; distance++) {
      for (const i of distance ? [piece - distance, piece + distance] : [piece]) {
        const word = entry.words[i];
        if (!word) continue;
        const match = asAlternate ? alternate.cues[entry.index][i]
          : word.start == null ? null : [0, word.start];
        if (match) return match;
      }
    }
    return null;
  }
  function alignToPassage(target, playing, scroll = true) {
    const entry = paragraphs[target.paragraph];
    if (!entry) return false;
    const piece = Math.max(0, Math.min(target.piece, entry.words.length - 1));
    let match = matchPassage(entry, piece, alternateActive);
    for (let distance = 1; !match && distance < paragraphs.length; distance++) {
      const before = paragraphs[entry.index - distance];
      const after = paragraphs[entry.index + distance];
      if (before?.sectionIndex !== entry.sectionIndex && after?.sectionIndex !== entry.sectionIndex) break;
      if (before?.sectionIndex === entry.sectionIndex) match = matchPassage(before, before.words.length - 1, alternateActive);
      if (!match && after?.sectionIndex === entry.sectionIndex) match = matchPassage(after, 0, alternateActive);
    }
    const [track, time] = match ?? [0, alternateActive ? alternate.tracks[0].speechStart : sections[entry.sectionIndex].start];
    const sameRecording = target.voice === (alternateActive ? 'alternate' : 'primary') && Number.isFinite(target.time) &&
      (alternateActive ? !!alternate.tracks[target.track] : target.track === 0);
    applyVoice(sameRecording ? target.track : track, sameRecording ? target.time : time, playing);
    if (!edition.parts) activeChapter(entry.sectionIndex);
    if (scroll) book.scrollTop += (entry.words[piece]?.node ?? entry.node).getBoundingClientRect().top - book.getBoundingClientRect().top - 38;
    return true;
  }
  function timedPosition() {
    const word = cues[Math.max(0, cueIndex(cues, audio.currentTime))]?.[2];
    const paragraph = Number(word?.closest('p').dataset.paragraph ?? 0);
    return {part: savedReaderPart(edition, activePart), paragraph, piece: Number(word?.dataset.piece ?? 0),
      time: audio.currentTime, voice: alternateActive ? 'alternate' : 'primary', track: alternativeTrack};
  }
  function recordPosition(immediate = false) {
    if (!positionChanged || pendingTime !== undefined || audio.readyState < 1) return;
    const now = Date.now();
    if (!immediate && now - lastLocalSave < 2500) return;
    lastLocalSave = now;
    progress?.save(timedPosition(), {immediate});
  }
  function seekTo(time) {
    positionChanged = true;
    setTime(time);
    warmOtherVoice(true);
    lastLocalSave = 0;
    recordPosition();
  }
  function warmOtherVoice(refresh = false) {
    if (!alternate || navigator.connection?.saveData) return;
    const position = timedPosition();
    const entry = paragraphs[position.paragraph];
    if (!entry) return;
    const [track, time] = alternateActive ? matchPassage(entry, position.piece, false) ?? [0, 0]
      : matchPassage(entry, position.piece, true) ?? [0, alternate.tracks[0].speechStart];
    const url = alternateActive ? primaryURL : alternate.tracks[track].audio;
    const standby = players.find(player => player !== audio);
    if (standby.src !== url) standby.src = url;
    else if (refresh && standby.readyState >= 1 && Math.abs(standby.currentTime - time) > 30) standby.currentTime = time;
  }
  function advanceVoice() {
    const next = alternate.tracks[alternativeTrack + 1];
    if (next) applyVoice(alternativeTrack + 1, next.speechStart, true);
    else audio.pause();
  }
  voice.addEventListener('change', () => {
    if (!alternate) return;
    const ambient = pendingTime === undefined ? timedPosition() : switchingPassage;
    const playing = !audio.paused || resumePlayback;
    alternateActive = voice.value === 'alternate';
    if (ambient) {
      switchingPassage = ambient;
      positionChanged = true;
      alignToPassage({...ambient, voice: null}, playing);
    }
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
      edition: edition.id, revision: edition.revision, part: savedReaderPart(edition, activePart), paragraph: entry.index,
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
  function updateBookmark() {
    bookmark.disabled = !siteContext || !paragraphs.length || audio.readyState < 1 || pendingTime !== undefined;
  }
  openNotes.addEventListener('click', async () => {
    const snapshot = currentPassage();
    await siteReady;
    if (!dialog.open || !siteContext) return;
    closeNotes = siteContext.showReaderNotes(() => ({...noteContext(), readerPassage: snapshot}), openNotes, false);
  });
  bookmark.addEventListener('click', () => {
    const position = timedPosition();
    const entry = paragraphs[position.paragraph];
    if (!entry || !siteContext) return;
    const snapshot = readerPassage({...position, edition: edition.id, revision: edition.revision,
      section: entry.title, quote: entry.node.textContent.trim()});
    recordPosition(true);
    closeNotes = siteContext.showReaderNotes(() => ({...noteContext(), readerPassage: snapshot}), bookmark, 'bookmark');
  });
  dialog.addEventListener('cancel', event => {
    if (dismissSkip()) {
      event.preventDefault();
      return;
    }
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
    if (current && !edition.parts) activeChapter(paragraphs[Number(current.closest('p').dataset.paragraph)].sectionIndex);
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
    voice.disabled = !enabled && !switchingPassage;
    if (enabled) updateBookmark();
    else bookmark.disabled = true;
  }
  playable(false);
  function onAudio(name, handle) {
    for (const player of players) {
      player.addEventListener(name, () => { if (audio === player && dialog.open) handle(); });
    }
  }
  onAudio('loadedmetadata', audioReady);
  for (const player of players) player.addEventListener('loadedmetadata', () => {
    if (audio !== player && dialog.open) warmOtherVoice(true);
  });
  onAudio('play', () => {
    positionChanged = true;
    audioError.hidden = true;
    showPlaybackButton(true);
    cancelAnimationFrame(frame);
    tick();
  });
  onAudio('pause', () => {
    if (pendingTime !== undefined) return;
    showPlaybackButton(false);
    cancelAnimationFrame(frame);
    sync();
    recordPosition(true);
  });
  onAudio('ended', () => {
    sync();
    recordPosition(true);
    if (alternateActive) { advanceVoice(); return; }
    const next = edition.parts?.[activePart + 1];
    if (next && next.position === edition.parts[activePart].position + 1) {
      void loadBook(activePart + 1, undefined, true);
    }
  });
  onAudio('seeked', () => sync());
  onAudio('timeupdate', () => {
    if (audio.paused) return;
    recordPosition();
    warmOtherVoice();
  });
  function reportAudioError(message) {
    audioError.textContent = message;
    audioError.hidden = false;
  }
  onAudio('error', () => {
    if (!audio.getAttribute('src')) return;
    playable(false);
    reportAudioError('The audio could not load. You can keep reading or reopen the reader to retry.');
  });
  play.addEventListener('click', async () => {
    if (pendingTime !== undefined && audio.readyState < 1) {
      resumePlayback = !resumePlayback;
      showPlaybackButton(resumePlayback);
      return;
    }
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
  seek.addEventListener('input', () => seekTo(seek.valueAsNumber));
  seek.addEventListener('change', () => recordPosition(true));
  follow.addEventListener('change', () => {
    if (follow.checked && highlighted) book.scrollTop += highlighted.getBoundingClientRect().top - book.getBoundingClientRect().top - 60;
  });
  function showChapters(titles) {
    chapterList.replaceChildren(...titles.map((title, index) => {
      const chapter = button(title);
      chapter.addEventListener('click', () => {
        closePhonePanel();
        positionChanged = true;
        activeChapter(index);
        if (edition.parts) {
          void loadBook(index);
          return;
        }
        const section = sections[index];
        if (!section) return;
        if (alternateActive) alignToPassage({paragraph: section.paragraph, piece: 0}, !audio.paused, false);
        else seekTo(section.start);
        book.scrollTop += section.heading.getBoundingClientRect().top - book.getBoundingClientRect().top - 18;
      });
      return chapter;
    }));
  }
  function activeChapter(index) {
    if (currentSection === index) return;
    currentSection = index;
    for (const [i, chapter] of [...chapterList.children].entries()) {
      chapter.setAttribute('aria-current', String(i === index));
    }
  }
  dialog.addEventListener('close', () => {
    recordPosition(true);
    request.abort();
    dismissSkip(false);
    closeNotes?.();
    for (const player of players) {
      player.pause();
      player.removeAttribute('src');
      player.load();
    }
    cancelAnimationFrame(frame);
    dialog.remove();
    activeReader = null;
    if (opener?.isConnected) opener.focus({preventScroll: true});
    else document.querySelector('.subhead .tabOn')?.focus({preventScroll: true});
  }, {once: true});
  window.addEventListener('pagehide', () => recordPosition(true), {signal: request.signal});
  window.addEventListener('online', () => { void progress?.flush(); }, {signal: request.signal});
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) recordPosition(true);
  }, {signal:request.signal});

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
    pendingTime = resumeTime ?? 0;
    for (const player of players) {
      player.pause();
      player.removeAttribute('src');
      player.load();
    }
    cancelAnimationFrame(frame);
    showPlaybackButton(false);
    audioError.hidden = true;
    playable(false);
    seek.max = '0';
    duration.textContent = '0:00';
    resumePlayback = false;
    switchingPassage = undefined;
    currentSection = -1;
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
      if (edition.alternate && !alternate) {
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
      for (const [sectionIndex, section] of data.sections.entries()) {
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
          paragraphs.push({node: paragraph, index, words: rendered, title: section.title, sectionIndex});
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
      alternateActive = Boolean(alternate && target?.voice !== 'primary');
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
  async function restoreReader() {
    const auth = window.firebaseAuth;
    if (auth && !auth.currentUser && window.firebaseOnAuthStateChanged) {
      await new Promise(resolve => {
        let stop;
        const finish = () => { clearTimeout(timer); stop?.(); resolve(); };
        const timer = setTimeout(finish, 1000);
        stop = window.firebaseOnAuthStateChanged(auth, finish, finish);
      });
    }
    if (!dialog.open) return;
    progress = createAudiobookProgress(edition);
    const stored = requestedPassage ? null : await progress.restore();
    if (!dialog.open || loadSequence > 0) return;
    const target = requestedPassage ?? stored;
    const partIndex = readerPartIndex(edition, target);
    if (partIndex < 0 || partIndex >= (edition.parts?.length ?? 1)) void loadBook();
    else void loadBook(partIndex, undefined, false, target);
  }
  void restoreReader();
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
        paragraph: Number(params.get('paragraph')), piece: Number(params.get('piece')),
        time: params.has('time') ? Number(params.get('time')) : undefined,
        voice: params.get('voice'), track: params.has('track') ? Number(params.get('track')) : undefined
      }) : null;
    openReader(edition, undefined, target);
  }
}
