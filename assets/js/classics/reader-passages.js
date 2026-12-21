export function readerPassage(value) {
  if (!value || typeof value.edition !== 'string' || typeof value.revision !== 'string' ||
      !/^[a-z0-9-]+$/.test(value.edition) ||
      !/^[a-zA-Z0-9.-]+$/.test(value.revision) ||
      ![value.part, value.paragraph, value.piece].every(n => Number.isSafeInteger(n) && n >= 0)) return null;
  return {
    edition: value.edition,
    revision: value.revision,
    part: value.part,
    paragraph: value.paragraph,
    piece: value.piece,
    section: typeof value.section === 'string' ? value.section.slice(0, 240) : '',
    quote: typeof value.quote === 'string' ? value.quote.slice(0, 320) : ''
  };
}

export function passageHref(value) {
  const valid = readerPassage(value);
  if (!valid) return '';
  const query = new URLSearchParams({
    reader: valid.edition, revision: valid.revision, part: valid.part,
    paragraph: valid.paragraph, piece: valid.piece
  });
  return '?' + query.toString();
}
