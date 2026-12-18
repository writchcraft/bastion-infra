"""Rehearse a trusted pg_dump archive on an ephemeral loopback cluster."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import time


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
    rows = "".join(
        f"<tr><td>{escape(row['table'])}</td><td>{row['expected']:,}</td>"
        f"<td>{row['actual']:,}</td><td>{'Match' if row['passed'] else 'Mismatch'}</td></tr>"
        for row in report["checks"]
    )
    colour = "#65e4c4" if report["passed"] else "#ff988e"
    html = f"""<!doctype html><meta charset="utf-8"><title>ServerKit recovery</title>
    <style>body{{background:#0c1521;color:#edf4ff;font:20px system-ui;margin:6% 9%}}
    header,strong{{color:{colour}}}header{{letter-spacing:3px;font-size:16px}}
    h1{{font-size:44px;margin:16px 0}}p,th{{color:#a4b8cc;font-weight:400}}
    table{{width:100%;border-collapse:collapse;margin-top:34px;text-align:right}}
    td,th{{padding:17px;border-bottom:1px solid #284055}}td:first-child,th:first-child{{text-align:left}}
    td:first-child{{font-family:monospace}}td:last-child{{color:{colour}}}</style>
    <header>SERVERKIT / POSTGRESQL &nbsp; · &nbsp; {report["source"]}</header>
    <h1>Recovery test <strong>{"passed" if report["passed"] else "failed"}</strong></h1>
    <p>{report["utc"]} &nbsp; · &nbsp; {report.get("bytes", 0):,} bytes &nbsp; · &nbsp;
    Restore time {report.get("restore_ms", "—")} ms</p>
    <table><tr><th>Table</th><th>Expected rows</th><th>Restored rows</th><th>Check</th></tr>{rows}</table>
    <p>{escape(report.get("error", "Verified table counts in a disposable PostgreSQL cluster."))}</p>"""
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
        source="CUSTOM ARCHIVE" if args.archive else "SAMPLE DATA",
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
