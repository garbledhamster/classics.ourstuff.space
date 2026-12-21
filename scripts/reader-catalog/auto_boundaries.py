"""Find conservative cuts between consecutive human-read tracks."""
import re
import unicodedata

WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


def prefix_edit_cost(text, spoken):
    """Compare text with the spoken words next to a known identical phrase."""
    previous = list(range(len(spoken) + 1))
    for index, word in enumerate(text, 1):
        current = [index]
        for column, heard in enumerate(spoken, 1):
            current.append(min(previous[column] + 1, current[column - 1] + 1,
                               previous[column - 1] + int(word != heard)))
        previous = current
    return min(previous)


def spoken_join(gap, left, right):
    words = list(WORD.finditer(gap))
    normalized = [
        "".join(c for c in unicodedata.normalize("NFKD", word.group()) if not unicodedata.combining(c))
        .casefold().replace("'", "").replace("’", "")
        for word in words
    ]
    candidates = []
    for index in range(3, len(words) - 2):
        before = prefix_edit_cost(normalized[:index], left)
        after = prefix_edit_cost(normalized[index:][::-1], right[::-1])
        candidates.append((before + after, index, before, after))
    if not candidates:
        return None
    candidates.sort()
    cost, cut, before, after = candidates[0]
    if len(candidates) > 1 and cost == candidates[1][0]:
        return None
    if before > min(3, (cut - 1) // 2) or after > min(3, (len(words) - cut - 1) // 2):
        return None
    return words[cut].start()


def evidence_edge(body, entry):
    start, phrase = entry["sourceOffset"], entry["sourcePhrase"]
    if start < 0 or not phrase or not body.startswith(phrase, start):
        raise ValueError("The boundary evidence does not match the source text")
    return start, start + len(phrase)


def infer_join(body, last, first):
    _, previous_end = evidence_edge(body, last)
    next_start, _ = evidence_edge(body, first)
    if previous_end > next_start:
        return None
    gap = body[previous_end:next_start]
    if len(gap) > 180 or len(re.findall(r"\w+", gap)) > 24:
        return None
    if not re.search(r"\w", gap):
        # Keep the original punctuation in the preceding track.
        return next_start
    if last.get("tailTokens") and first.get("headTokens"):
        offset = spoken_join(gap, last["tailTokens"], first["headTokens"])
        if offset is not None:
            return previous_end + offset
    paragraph_starts = [previous_end + marker.end()
                        for marker in re.finditer(r"\n[^\S\n]*\n\s*(?=\S|$)", gap)]
    return paragraph_starts[0] if len(paragraph_starts) == 1 else None


def unique_anchor(body, offset):
    for end in re.finditer(r"\S+(?:\s+|$)", body[offset:offset + 180]):
        phrase = body[offset:offset + end.end()].rstrip()
        if len(phrase) >= 24 and body.count(phrase) == 1:
            return phrase
    return None


def verified_prefix(body, rows, fixed, scope_end):
    """Return only the consecutive prefix with evidence on both sides of each cut."""
    if not fixed or len(fixed) > len(rows):
        return fixed
    anchors = list(fixed)
    for index in range(len(anchors) - 1, len(rows) - 1):
        left, right = rows[index].get("last"), rows[index + 1].get("first")
        if not left or not right:
            return anchors
        offset = infer_join(body, left, right)
        if offset is None or offset <= body.index(anchors[-1]):
            return anchors
        phrase = unique_anchor(body, offset)
        if not phrase:
            return anchors
        anchors.append(phrase)
    if rows[-1].get("last"):
        _, spoken_end = evidence_edge(body, rows[-1]["last"])
        end = len(body.rstrip()) if scope_end is None else body.index(scope_end)
        # Avoid treating a recording that quits early as a complete edition.
        if 0 <= end - spoken_end <= 190 and len(re.findall(r"\w+", body[spoken_end:end])) <= 25:
            anchors.append(scope_end)
    return anchors
