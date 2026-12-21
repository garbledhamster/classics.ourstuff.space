import { rerenderApp, state } from './foundation.js';
import {
  getCardPillData, handleReadingStageCheckboxChangeEvent, renderReadingStageChecklist
} from './reader-progress.js';
import { closeDrawer, openDrawer, openHomePlanReading } from './reader-routes.js';
import { startBookmarkNote, startNewNote } from './writing-desks.js';

export function readerWork(edition, key) {
  const sameWork = item => (item.author + '|' + item.work.title).toLowerCase() === edition.key;
  const exact = state.flatWorks.find(item => item.key === key && sameWork(item));
  if (exact) return exact;
  const matches = state.flatWorks.filter(item => sameWork(item) &&
    (edition.selection ?? '') === (item.work.selection ?? ''));
  return matches[0];
}

export function showReaderOverview(container, edition, key, onBookclub) {
  const create = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  const work = readerWork(edition, key);
  const title = create('h2', edition.title);
  const author = create('p', edition.author);
  container.replaceChildren(title, author);
  if (!work) return;
  const progress = getCardPillData(work.author, work.work.title);
  const metadata = [
    'Year ' + work.year + ' · Reading ' + work.order,
    work.tier ? work.tier[0].toUpperCase() + work.tier.slice(1) : '',
    work.work.selection || work.work.selections?.join(', '),
    [progress.statusLabel, progress.taskOpt?.label].filter(Boolean).join(' · ')
  ].filter(Boolean);
  for (const value of metadata) container.append(create('p', value));
  function list(label, items) {
    if (!items?.length) return;
    const ul = create('ul', '');
    ul.append(...items.map(value => create('li', value)));
    container.append(create('h3', label), ul);
  }
  list('Great Ideas', work.greatIdeas);
  list('Topics', work.customTags);
  list('Black Box Thinking', work.blackBox?.outputs);
  const checklist = renderReadingStageChecklist(work);
  if (checklist) {
    const details = create('details', '');
    details.className = 'classicReaderChecklist';
    const body = create('div', '');
    body.innerHTML = checklist;
    body.addEventListener('change', event => {
      if (handleReadingStageCheckboxChangeEvent(event)) rerenderApp();
    });
    details.append(create('summary', 'Reading checklist'), body);
    container.append(details);
  }
  const row = create('button', 'Open Bookclub row');
  row.type = 'button';
  row.addEventListener('click', () => {
    onBookclub();
    openHomePlanReading(work.key);
  });
  container.append(row);
}

export function showReaderNotes(context, opener, draft) {
  const drawer = document.getElementById('notesDrawer');
  const panel = document.createElement('dialog');
  panel.className = 'classicReaderNotesHost';
  if (draft === 'bookmark') panel.classList.add('classicReaderBookmarkHost');
  panel.setAttribute('aria-label', 'Classics Notes');
  const mounted = ['overlay', 'notesDrawer', 'alertModal', 'confirmModal'].map(id => {
    const node = document.getElementById(id);
    const marker = document.createComment(id);
    node.before(marker);
    panel.append(node);
    return [marker, node];
  });
  const priorFilter = {tag: state.notesUI.tag, search: state.notesUI.search, noteTypeFilter: state.notesUI.noteTypeFilter};
  const book = context().book_tag;
  state.notesUI.search = '';
  state.notesUI.noteTypeFilter = [];
  drawer.querySelector('#noteSearch').value = '';
  state.notesUI.tag = state.tagsUniverse.includes(book) ? book : 'all';
  document.body.append(panel);
  panel.showModal();
  openDrawer('notes');
  const newNote = event => {
    event.stopImmediatePropagation();
    startNewNote(context());
  };
  drawer.querySelector('#newNoteBtn').addEventListener('click', newNote, true);
  const close = () => {
    observer.disconnect();
    drawer.querySelector('#newNoteBtn').removeEventListener('click', newNote, true);
    Object.assign(state.notesUI, priorFilter);
    drawer.querySelector('#noteSearch').value = priorFilter.search;
    panel.close();
    for (const [marker, node] of mounted) marker.replaceWith(node);
    panel.remove();
    if (opener.isConnected) opener.focus({preventScroll: true});
  };
  const observer = new MutationObserver(() => {
    if (!drawer.classList.contains('open')) close();
  });
  observer.observe(drawer, {attributes: true, attributeFilter: ['class']});
  panel.addEventListener('cancel', event => {
    event.preventDefault();
    closeDrawer();
  });
  panel.addEventListener('keydown', event => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    event.stopPropagation();
    const dialog = panel.querySelector('#confirmModal.open, #alertModal.open');
    if (dialog) {
      dialog.querySelector('#confirmModalCancelBtn, #alertModalOkBtn')?.click();
    } else {
      closeDrawer();
    }
  }, true);
  if (draft === 'bookmark') startBookmarkNote(context());
  else if (draft) startNewNote(context());
  else drawer.querySelector('#closeNotesBtn').focus();
  return () => { if (panel.open) closeDrawer(); };
}
