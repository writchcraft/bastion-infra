from pathlib import Path
import tempfile
import unittest

from drift import review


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


if __name__ == "__main__":
    unittest.main()
