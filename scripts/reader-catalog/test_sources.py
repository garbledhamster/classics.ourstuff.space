import json
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from inventory import normalize_title
import sources
from sources import matches_gutenberg, tracks


class GutenbergIdentityTest(unittest.TestCase):
    def test_year_one_priority_uses_the_exact_assignment_selection(self):
        self.assertIsNotNone(find_spec("priority"), "Year 1 queue ordering is unavailable")
        from priority import prioritize
        first = {"key": "rabelais|gargantua and pantagruel", "selection": "Book I-II"}
        later = {**first, "selection": "Book III-IV"}
        clouds = {"key": "aristophanes|clouds", "selection": ""}
        inventory = [
            {"author": "Rabelais", "title": "Gargantua and Pantagruel", "assignments": [
                {"year": 1, "order": 11, "selection": "Book I-II"},
                {"year": 7, "order": 9, "selection": "Book III-IV"}]},
            {"author": "Aristophanes", "title": "Clouds", "assignments": [
                {"year": 1, "order": 2, "selection": ""}]},
        ]
        queue = [later, first, {"key": "plato|phaedo", "selection": ""}, clouds]
        self.assertEqual(prioritize(queue, inventory, lambda item: item), [clouds, first, later, queue[2]])

    def test_unspoken_editorial_note_does_not_break_the_spoken_timing_gate(self):
        from worker import align
        passage = ["The speaker finishes this thought.", "(Compare another author:--",
                   "This editorial quotation is entirely omitted from this reading.)", "The dialogue immediately continues."]
        spoken = ["The", "speaker", "finishes", "this", "thought.", "The", "dialogue", "immediately", "continues."]
        transcript = {"words": [[word, i*.2, (i+1)*.2] for i, word in enumerate(spoken)]}
        rendered, coverage, gap = align(passage, transcript)
        self.assertEqual(gap, 0)
        self.assertLess(coverage, 1)
        self.assertTrue(all(len(piece) == 1 for paragraph in rendered[1:3] for piece in paragraph))
        unmarked = [passage[0], "The text continues in an ordinary passage:", passage[2], passage[3]]
        self.assertGreater(align(unmarked, transcript)[2], 8)
        transcript["words"][5:] = [[word, start+3, end+3] for word, start, end in transcript["words"][5:]]
        self.assertGreater(align(passage, transcript)[2], 8)

    def test_discovery_rejects_partial_assignments_and_unattributed_editions(self):
        self.assertIsNotNone(find_spec("discover"), "Catalog discovery is unavailable")
        from discover import body_section, eligible_recordings
        item = {"author": "Plato", "title": "Crito", "gutenberg_link": "1657",
                "assignments": [{"selection": ""}], "librivox_candidates": [
                    {"id": "1", "title": "Crito", "language": "English", "url_text_source": "https://www.gutenberg.org/ebooks/1657",
                     "authors": [{"first_name": "", "last_name": "Plato (Πλάτων)"}]},
                    {"id": "2", "title": "Crito", "language": "English", "url_text_source": "https://www.gutenberg.org/ebooks/51220",
                     "authors": [{"first_name": "", "last_name": "Plato"}]},
                    {"id": "3", "title": "Crito, Extracts", "language": "English", "url_text_source": "https://www.gutenberg.org/ebooks/1657",
                     "authors": [{"first_name": "", "last_name": "Plato"}]},
                ]}
        self.assertEqual([row["id"] for row in eligible_recordings(item)], ["1"])
        unlinked = {**item, "gutenberg_link": None, "librivox_candidates": [item["librivox_candidates"][0]]}
        self.assertEqual([row["id"] for row in eligible_recordings(unlinked)], ["1"])
        self.assertEqual(eligible_recordings({**item, "assignments": [{"selection": "Section I"}]}), [])
        self.assertTrue(body_section("3 - Part 1 of the Dialogs of Meno", "Meno"))
        self.assertFalse(body_section("2 - On the Ideas of Plato", "Meno"))

    def test_infers_a_unique_join_and_holds_an_ambiguous_one(self):
        self.assertIsNotNone(find_spec("auto_boundaries"), "Automatic joins are unavailable")
        from auto_boundaries import infer_join
        earlier = "A short speech ends with these final words"
        later = "A fresh answer opens the next track"
        exact = earlier + ".\n\n" + later + " and continues."
        last = {"sourceOffset": 0, "sourcePhrase": earlier}
        first = {"sourceOffset": exact.index(later), "sourcePhrase": later}
        self.assertEqual(infer_join(exact, last, first), first["sourceOffset"])
        ambiguous = earlier + ".\n\nThere was a brief pause.\n\n" + later + " and continues."
        self.assertIsNone(infer_join(ambiguous, last, {**first, "sourceOffset": ambiguous.index(later)}))
        self.assertIsNone(infer_join(exact, last, {"sourceOffset": 2, "sourcePhrase": "short speech"}))
        with self.assertRaises(ValueError):
            infer_join(exact, last, {**first, "sourceOffset": 12})

    def test_resolves_midparagraph_join_with_minor_transcript_errors(self):
        from auto_boundaries import infer_join
        early = "then I will tell you my difficulty, and"
        late = "that you have the same feeling"
        body = early + " Cebes will tell you his. I feel myself, (and I daresay " + late
        last = {"sourceOffset": 0, "sourcePhrase": early,
                "tailTokens": ["sabis", "will", "tell", "you", "his", "end", "of", "part", "four"]}
        first = {"sourceOffset": body.index(late), "sourcePhrase": late,
                 "headTokens": ["part", "five", "i", "feel", "myself", "and", "i", "dare", "say"]}
        self.assertEqual(infer_join(body, last, first), body.index("I feel myself"))

    def test_grows_only_the_contiguous_prefix_and_keeps_checked_anchors(self):
        self.assertIsNotNone(find_spec("auto_boundaries"), "Automatic prefix processing is unavailable")
        from auto_boundaries import verified_prefix
        body = "First passage is already live.\n\nSecond passage has its own closing.\n\nThird passage begins the final segment."
        start, second, third = "First passage", "Second passage", "Third passage"
        evidence = [
            {},
            {"last": {"sourceOffset": body.index(second), "sourcePhrase": "Second passage has its own closing"}},
            {"first": {"sourceOffset": body.index(third), "sourcePhrase": "Third passage begins"},
             "last": {"sourceOffset": body.index(third), "sourcePhrase": "Third passage begins the final segment"}},
        ]
        actual = verified_prefix(body, evidence, [start, second], None)
        self.assertEqual(actual[:2], [start, second])
        self.assertEqual([body.index(anchor) if anchor else None for anchor in actual], [0, body.index(second), body.index(third), None])
        self.assertEqual(verified_prefix(body, evidence[:2] + [{}], [start, second], None), [start, second])

    def test_collection_requires_the_ebook_on_the_recording_row(self):
        recording_sections = getattr(sources, "recording_sections", None)
        self.assertTrue(callable(recording_sections), "The source verifier must support official collection rows")
        audio = "https://www.archive.org/download/test/part3.mp3"
        recording = {"id": "5910", "url_text_source": "", "url_librivox": "https://librivox.org/test/",
                     "sections": [{"title": "Crito", "listen_url": audio, "section_number": "3"}]}
        book = {"gutenberg": 1657, "recordedTitle": "Crito", "collection": True}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source_dir = root / "sources"
            source_dir.mkdir()
            page = source_dir / "librivox-5910.html"
            other = '<tr><td><a href="https://archive.org/download/test/part2.mp3">Play</a></td>'
            other += '<td><a href="https://www.gutenberg.org/ebooks/1657">Etext</a></td></tr>'
            chosen = f'<tr><td><a href="{audio}">Play</a></td><td><a href="http://www.gutenberg.org/ebooks/{{}}\n">Etext</a></td></tr>'
            page.write_text(other + chosen.format(1657), encoding="utf-8")
            self.assertEqual(recording_sections(recording, book, root), recording["sections"])
            page.write_text(other + chosen.format(1656), encoding="utf-8")
            with self.assertRaises(ValueError):
                recording_sections(recording, book, root)

    def test_catalog_matching_accepts_title_articles_and_known_gutenberg_paths(self):
        from inventory import ebook_id
        self.assertEqual(normalize_title("The Clouds"), normalize_title("Clouds"))
        self.assertEqual(ebook_id("https://www.gutenberg.org/cache/epub/8169/pg8169-images.html"), "8169")
        self.assertIsNone(ebook_id("https://fakegutenberg.org/ebooks/8169"))

    def test_explicit_tracks_split_at_checked_boundaries_without_dropped_words(self):
        from sources import split_recording_text
        text = "Introduction\n\nPersons of the dialogue\n\nOne begins. Two continues.\n\nThree concludes.\n\nPublisher notes"
        points = ["Persons of the dialogue", "Two continues.", "Three concludes.", "Publisher notes"]
        sections = split_recording_text(text, points, 3)
        self.assertEqual(sections, [["Persons of the dialogue", "One begins."], ["Two continues."], ["Three concludes."]])
        with self.assertRaises(ValueError):
            split_recording_text(text + " Two continues.", points, 3)
        with self.assertRaises(ValueError):
            split_recording_text(text, [points[0], points[2], points[1], points[3]], 3)

    def test_exact_gutenberg_links_accept_current_and_older_formats(self):
        for url in (
            "https://www.gutenberg.org/ebooks/1658",
            "http://gutenberg.org/etext/1658",
            "https://www.gutenberg.org/files/1658/1658-h/1658-h.htm",
            "https://www.gutenberg.org/cache/epub/1658/pg1658-images.html",
        ):
            with self.subTest(url=url):
                self.assertTrue(matches_gutenberg(url, 1658))

    def test_publishes_a_checked_prefix_without_changing_existing_track_ids(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            sources = root / "sources"
            sources.mkdir()
            (sources / "pg1658.txt").write_text(
                "*** START OF THE PROJECT GUTENBERG EBOOK TEST ***\n"
                "First passage.\n\nSecond passage.\n\nThird passage.\n"
                "*** END OF THE PROJECT GUTENBERG EBOOK TEST ***\n",
                encoding="utf-8",
            )
            (sources / "librivox-4421.json").write_text(json.dumps({"books": [{
                "id": "4421", "language": "English",
                "url_text_source": "https://www.gutenberg.org/ebooks/1658",
                "url_librivox": "https://librivox.org/test/",
                "sections": [{
                    "section_number": str(number), "title": f"Part {number}",
                    "listen_url": f"https://archive.org/download/test/part{number}.mp3",
                    "readers": [{"display_name": "Test reader"}],
                } for number in (1, 2, 3)],
            }]}), encoding="utf-8")
            source = {"number": 1, "label": "Test", "gutenberg": 1658, "librivox": 4421, "firstTrack": 1}
            prefix = {**source, "pendingTracks": 1,
                      "trackBoundaries": ["First passage.", "Second passage.", "Third passage."]}
            full = {**source, "trackBoundaries": [*prefix["trackBoundaries"], None]}
            try:
                checked = list(tracks(prefix, root))
            except ValueError as error:
                self.fail(f"The verified prefix was refused: {error}")
            self.assertEqual([track["id"] for track in checked], ["1-00", "1-01"])
            self.assertEqual([track["paragraphs"] for track in checked], [["First passage."], ["Second passage."]])
            self.assertEqual(checked, list(tracks(full, root))[:2])
            with self.assertRaises(ValueError):
                list(tracks({**prefix, "trackBoundaries": ["First passage.", "Second passage.", None]}, root))
            with self.assertRaises(ValueError):
                list(tracks({**prefix, "pendingTracks": 2}, root))

    def test_rejects_other_editions_and_non_gutenberg_origins(self):
        for url in (
            "https://example.test/ebooks/1658",
            "https://gutenberg.org.example.test/files/1658",
            "https://www.gutenberg.org/files/16581/1658-h.htm",
            "https://example.test/?next=https://www.gutenberg.org/ebooks/1658",
            "https://www.gutenberg.org/files/1658/../16581/other.txt",
        ):
            with self.subTest(url=url):
                self.assertFalse(matches_gutenberg(url, 1658))


if __name__ == "__main__":
    unittest.main()
