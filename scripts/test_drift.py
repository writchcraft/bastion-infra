from pathlib import Path
import tempfile
import unittest

from drift import review
from report_page import page


class DriftTest(unittest.TestCase):
    def test_baseline_and_changes(self):
        row = dict(exists=True, isreg=True, checksum="first", mode="0644", uid=0, gid=0)
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)

            def run(action, value):
                return review(action, "demo", {"config": value}, folder)

            with self.assertRaises(ValueError):
                run("check", row)
            self.assertEqual(run("baseline", row), 0)
            with self.assertRaises(FileExistsError):
                run("baseline", row)
            self.assertEqual(run("check", row), 0)
            for delta in [
                dict(checksum="second"),
                dict(mode="0600"),
                dict(uid=1),
                dict(gid=1),
                dict(exists=False),
                dict(isreg=False, islnk=True),
            ]:
                self.assertEqual(run("check", row | delta), 2)
            self.assertEqual(run("check", row), 0)
            self.assertIn("No changes", (folder / "demo.html").read_text("utf8"))

    def test_report_escapes_values(self):
        html = page("<b>", "s", "r", False, ["A", "B", "C"], [(("<i>", 1234, "&"), False)], "n")
        self.assertNotIn("<b>", html)
        self.assertNotIn("<i>", html)
        self.assertIn('<td class="number">1,234</td><td>&amp;</td>', html)


if __name__ == "__main__":
    unittest.main()
