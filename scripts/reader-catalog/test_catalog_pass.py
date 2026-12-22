import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).with_name("catalog_pass.py")


def work(title, *appearances):
    return {"author": "Author", "title": title, "assignments": [
        {"year": year, "order": order, "selection": selection}
        for year, order, selection in appearances
    ]}


class CatalogPassTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.inventory = [work("Later", (3, 1, "")), work("First", (1, 1, ""), (2, 7, "")),
                          work("Second", (1, 2, "Book I"), (7, 2, "Book II"))]
        (self.root / "inventory.json").write_text(json.dumps(self.inventory), encoding="utf-8")

    def test_status_includes_every_assignment_in_reading_order(self):
        result = subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), "--status"],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["planAppearances"], 5)
        self.assertEqual([(row["title"], row["selection"]) for row in report["assignments"]],
                         [("First", ""), ("Second", "Book I"), ("Later", ""), ("Second", "Book II")])

    def test_first_pass_holds_do_not_block_remaining_books(self):
        from catalog_pass import plan, run_pass, report

        attempted = []

        def processor(row, phase, past):
            attempted.append((row["title"], row["selection"], phase))
            if row["title"] == "First" and phase == "first":
                return {"state": "review", "reason": "Ambiguous edition"}
            return {"state": "ready", "tracks": 1, "expected": 1}

        rows = plan(self.inventory)
        run_pass(self.root, rows, processor, steps=2)
        self.assertEqual(attempted, [("First", "", "first"), ("Second", "Book I", "first")])
        run_pass(self.root, rows, processor, steps=12)
        self.assertEqual(attempted[2:], [("Later", "", "first"), ("Second", "Book II", "first"),
                                         ("First", "", "retry")])
        first = report(self.root, rows)["assignments"][0]
        self.assertEqual(first["attempts"]["first"]["reason"], "Ambiguous edition")
        self.assertEqual(first["attempts"]["retry"]["state"], "ready")

    def test_resumes_working_assignment_before_trying_another(self):
        from catalog_pass import plan, run_pass

        rows = plan(self.inventory)
        run_pass(self.root, rows, lambda row, phase, past: {"state": "working", "tracks": 1}, steps=10)
        observed = []

        def finish(row, phase, past):
            observed.append((row["title"], phase, past.get("tracks")))
            return {"state": "ready", "tracks": 2, "expected": 2}

        run_pass(self.root, rows, finish, steps=1)
        self.assertEqual(observed, [("First", "first", 1)])

    def test_active_book_is_visible_before_a_long_transcription_finishes(self):
        from catalog_pass import plan, report, run_pass

        rows = plan(self.inventory)

        def transcribe(row, phase, past):
            self.assertEqual(report(self.root, rows)["assignments"][0]["state"], "working")
            return {"state": "ready"}

        run_pass(self.root, rows, transcribe, steps=1)

    def test_retry_drops_tried_recordings_and_can_find_a_collection(self):
        from catalog_pass import retry_source
        from unittest.mock import patch

        item = {"id": "47", "title": "First", "url_text_source": "https://www.gutenberg.org/ebooks/100"}
        alternative = {**item, "id": "55"}
        with patch("catalog_pass.candidate", side_effect=ValueError("Second recording also ambiguous")) as direct, \
             patch("catalog_pass.collection_candidate", return_value={"librivox": 71}) as collection:
            method, entry = retry_source(self.root, work("First", (1, 1, "")), "first",
                                         [item, alternative], [{"librivox": 47}])
        self.assertEqual((method, entry), ("collection attribution", {"librivox": 71}))
        self.assertEqual([r["id"] for r in direct.call_args.args[2]], ["55"])
        collection.assert_called_once()

    def test_numbered_book_selection_uses_only_its_contiguous_tracks(self):
        from discover import book_tracks

        def section(number, title):
            return {"section_number": str(number), "title": title, "language": "English",
                    "readers": [{"display_name": "Narrator"}]}

        playlist = [section(1, "Introduction"), section(2, "Book 1 - Part 1"),
                    section(3, "Book 1 - Part 2"), section(4, "Book 2"), section(5, "Book 3")]
        selected = book_tracks(playlist, 1, 2)
        self.assertEqual([item["section_number"] for item in selected], ["2", "3", "4"])
        playlist[2]["title"] = "Book 1 - Part 3"
        with self.assertRaises(ValueError):
            book_tracks(playlist, 1, 2)


if __name__ == "__main__":
    unittest.main()
