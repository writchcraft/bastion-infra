"""Run with Python and the PostgreSQL server/client binaries on PATH."""

from pathlib import Path
import subprocess
import tempfile
import unittest

from recovery import cluster, rehearse, verify


class RecoveryTests(unittest.TestCase):
    def test_manifest_validation(self):
        for invalid in [{}, {"public.a": -1}, {"public.a": True}, {"public.a;drop": 0}]:
            with self.assertRaises(ValueError):
                verify(None, invalid)

    def test_wrong_count_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "backup.dump"
            with cluster() as (_, _, run):
                run(
                    "psql",
                    "-X",
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-c",
                    "CREATE TABLE sample AS SELECT 42 AS value",
                )
                run("pg_dump", "-Fc", "-f", archive, "postgres")
            report = {}
            with self.assertRaisesRegex(ValueError, "row counts"):
                rehearse(archive, {"public.sample": 2}, report)
            self.assertEqual(report["checks"][0]["actual"], 1)
            self.assertFalse(report["checks"][0]["passed"])
            archive.write_bytes(b"invalid backup")
            with self.assertRaises(subprocess.CalledProcessError):
                rehearse(archive, {"public.sample": 1}, {})


if __name__ == "__main__":
    unittest.main()
