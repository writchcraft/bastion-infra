"""Rehearse a trusted pg_dump archive on an ephemeral loopback cluster."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import time

from report_page import page


@contextmanager
def cluster():
    # Never inherit an operator's service, target database or authentication options.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    with tempfile.TemporaryDirectory(prefix="serverkit-") as directory:
        root = Path(directory)
        data = root / "cluster"
        pw = root / "password"
        secret = secrets.token_hex(24)
        pw.write_text(secret + "\n")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        env.update(
            PGUSER="recovery_admin",
            PGDATABASE="postgres",
            PGHOST="127.0.0.1",
            PGPORT=port,
            PGPASSWORD=secret,
            PGCONNECT_TIMEOUT="5",
        )

        def run(*args):
            return (
                subprocess.run(
                    args,
                    env=env,
                    check=True,
                    stdout=subprocess.DEVNULL
                    if args[0] == "pg_ctl"
                    else subprocess.PIPE,
                    text=True,
                ).stdout
                or ""
            )

        run(
            "initdb",
            "-D",
            data,
            "-U",
            env["PGUSER"],
            "-A",
            "scram-sha-256",
            "--pwfile",
            pw,
            "--no-locale",
            "-E",
            "UTF8",
        )
        pw.unlink()
        with (data / "postgresql.conf").open("a") as config:
            config.write(
                f"\nlisten_addresses = '127.0.0.1'\nport = {port}\nunix_socket_directories = ''\n"
            )
        try:
            run("pg_ctl", "-D", data, "-l", root / "server.log", "-w", "start")
        except subprocess.CalledProcessError:
            print((root / "server.log").read_text(errors="replace"))
            raise
        try:
            yield root, env, run
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


def verify(run, expected):
    if not isinstance(expected, dict) or not expected:
        raise ValueError("Supply at least one table and expected row count")
    checks = []
    for table, count in expected.items():
        if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", table):
            raise ValueError("Use lowercase schema.table names")
        if type(count) is not int or count < 0:
            raise ValueError("Expected a nonnegative integer")
        schema, name = table.split(".")
        actual = int(
            run(
                "psql",
                "-XAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-d",
                "restored",
                "-c",
                f'SELECT count(*) FROM "{schema}"."{name}"',
            )
        )
        checks.append(
            dict(table=table, expected=count, actual=actual, passed=count == actual)
        )
    return checks


def rehearse(archive, expected, report):
    with cluster() as (root, env, run):
        if archive is None:
            archive = root / "sample.dump"
            run(
                "psql",
                "-X",
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                """
                CREATE TABLE accounts(id int PRIMARY KEY);
                INSERT INTO accounts SELECT generate_series(1,100);
                CREATE TABLE orders(id int PRIMARY KEY, buyer int REFERENCES accounts);
                INSERT INTO orders SELECT i, 1+i%100 FROM generate_series(1,2500) i;
                CREATE TABLE items(id int PRIMARY KEY, sale int REFERENCES orders);
                INSERT INTO items SELECT i, 1+i%2500 FROM generate_series(1,7500) i;
            """,
            )
            run("pg_dump", "-Fc", "-f", archive, "postgres")
            expected = {
                "public.accounts": 100,
                "public.orders": 2500,
                "public.items": 7500,
            }
        report["bytes"] = archive.stat().st_size
        run("createdb", "restored")
        start = time.monotonic()
        run(
            "pg_restore",
            "--exit-on-error",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            "-d",
            "restored",
            "--",
            archive.resolve(),
        )
        report["restore_ms"] = round((time.monotonic() - start) * 1000)
        report["checks"] = verify(run, expected)
        if not all(row["passed"] for row in report["checks"]):
            raise ValueError("Restored row counts differ from the manifest")


def publish(report):
    out = Path("reports")
    out.mkdir(exist_ok=True)
    (out / "recovery.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    html = page(
        title="PostgreSQL recovery test",
        summary=f"{report['source']}, {report['utc']}. {report.get('bytes', 0):,} bytes "
        f"restored in {report.get('restore_ms', '—')} ms.",
        result="Recovery passed" if report["passed"] else "Recovery failed",
        passed=report["passed"],
        columns=["Table", "Expected rows", "Restored rows", "Check"],
        rows=[
            (
                (
                    row["table"],
                    row["expected"],
                    row["actual"],
                    "Match" if row["passed"] else "Mismatch",
                ),
                row["passed"],
            )
            for row in report["checks"]
        ],
        note=report.get(
            "error", "Row counts were checked in a temporary PostgreSQL cluster."
        ),
    )
    (out / "recovery.html").write_text(html, encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    if bool(args.archive) != bool(args.manifest):
        parser.error("--archive and --manifest must be used together")
    report = dict(
        utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        source="Custom archive" if args.archive else "Sample data",
        passed=False,
        checks=[],
    )
    try:
        expected = json.loads(args.manifest.read_text()) if args.manifest else None
        rehearse(args.archive, expected, report)
        report["passed"] = True
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        report["error"] = (
            str(exc)
            if isinstance(exc, ValueError)
            else "Check the console for database or file errors."
        )
        raise
    finally:
        publish(report)
    print("Recovery passed. See reports/recovery.html and reports/recovery.json")


if __name__ == "__main__":
    main()
