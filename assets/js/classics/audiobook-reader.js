const editions = new Map([
  ['plato|apology', {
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
  title.append(element('p', '', 'Translated by ' + edition.translator));
  const status = element('p', 'classicReaderStatus', 'Loading the book…');
  status.setAttribute('role', 'status');
  print.append(title, status);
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
  let pendingTime;
  let highlighted = null;
  let frame;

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
    const previous = lastPosition.get(opener);
    setTime(pendingTime ?? (previous?.account === account ? previous.time : 0));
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
  audio.addEventListener('ended', () => sync());
  audio.addEventListener('seeked', () => sync());
  function reportAudioError(message) {
    audioError.textContent = message;
    audioError.hidden = false;
  }
  audio.addEventListener('error', () => {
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
      lastPosition.set(opener, {account, time: audio.currentTime});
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

  async function loadBook() {
    try {
      const url = new URL(edition.id + '/' + edition.revision + '/edition.json', mediaRoot);
      const response = await fetch(url, {signal: request.signal});
      if (!response.ok) throw new Error('Book request failed');
      const data = await response.json();
      if (!dialog.open) return;
      const fragment = document.createDocumentFragment();
      for (const section of data.sections) {
        const heading = element('h3', '', section.title);
        contents.append(new Option(section.title, String(sections.length)));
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
      sources.append(credit('Jowett translation', edition.textSource), ' · ', credit('Read by ' + edition.narrator + ' for LibriVox', edition.audioSource));
      fragment.append(sources);
      status.replaceWith(fragment);
      contents.disabled = false;
      audio.src = new URL(data.audio, url).href;
      play.disabled = false;
    } catch (error) {
      if (error.name !== 'AbortError' && dialog.open) {
        status.replaceChildren('The reader could not load. ', credit('Open the text at Project Gutenberg', edition.textSource), ' or ', credit('listen on LibriVox', edition.audioSource), '.');
      }
    }
  }

  activeReader = dialog;
  document.body.append(dialog);
  dialog.showModal();
  void loadBook();
}

export function mountReaderButtons() {
  for (const actions of document.querySelectorAll('.workActions, .libActions, tr.workRow .td-work')) {
    const owner = actions.closest('.workRow, .libCard');
    if (!owner || actions.querySelector('.classicReaderLaunch')) continue;
    const title = owner.dataset.book ?? owner.dataset.title;
    const edition = editions.get((owner.dataset.author + '|' + title).toLowerCase());
    if (!edition) continue;
    const launch = button('Open reader', 'btn classicReaderLaunch');
    launch.setAttribute('aria-haspopup', 'dialog');
    launch.addEventListener('click', () => openReader(edition, launch));
    if (actions.matches('.td-work')) actions.append(launch);
    else actions.prepend(launch);
  }
}

export function openLinkedReader() {
  const id = new URLSearchParams(location.search).get('reader');
  const edition = [...editions.values()].find(entry => entry.id === id);
  if (edition) openReader(edition);
}
