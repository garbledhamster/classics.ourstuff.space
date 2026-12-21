import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from inventory import normalize_title
import sources
from sources import matches_gutenberg, tracks


class GutenbergIdentityTest(unittest.TestCase):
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
