import unittest

from inventory import normalize_title
from sources import matches_gutenberg


class GutenbergIdentityTest(unittest.TestCase):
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
