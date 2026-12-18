"""Compare Ansible stat results against an explicitly approved, per-host baseline."""

import argparse
from html import escape
import json
import os
from pathlib import Path
import re
import sys


def snapshot(records):
    if not records:
        raise ValueError("No files selected")
    files = {}
    for path, stat in records.items():
        if not stat["exists"]:
            files[path] = {"kind": "absent"}
        elif not stat.get("isreg"):
            files[path] = {"kind": "link" if stat.get("islnk") else "other"}
        else:
            files[path] = dict(
                kind="file",
                content=stat["checksum"],
                mode=stat["mode"],
                owner=stat["uid"],
                group=stat["gid"],
            )
    return files


def compare(before, after):
    changes = {}
    for path in sorted(before.keys() | after.keys()):
        if path not in before or path not in after:
            changes[path] = "Scope changed"
        elif before[path]["kind"] != after[path]["kind"]:
            changes[path] = before[path]["kind"] + " to " + after[path]["kind"]
        else:
            changes[path] = (
                ", ".join(
                    k
                    for k in ("content", "mode", "owner", "group")
                    if before[path].get(k) != after[path].get(k)
                )
                or "Unchanged"
            )
    return changes


def review(action, host, records, folder=Path("reports/drift")):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", host):
        raise ValueError("Use a simple inventory hostname")
    current = snapshot(records)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    baseline = folder / (host + ".baseline.json")
    if action == "baseline":
        kinds = {v["kind"] for v in current.values()}
        if "file" not in kinds or kinds - {"file", "absent"}:
            raise ValueError("Baseline requires regular files and no links")
        with baseline.open("x", encoding="utf8") as out:
            json.dump(current, out, indent=2)
        print("Created", baseline)
        return 0
    if not baseline.exists():
        raise ValueError(
            "Missing approved baseline. Review the host and run make drift-baseline"
        )
    results = compare(json.loads(baseline.read_text(encoding="utf8")), current)
    count = sum(status != "Unchanged" for status in results.values())
    rows = "".join(
        f'<tr><td>{escape(path)}</td><td class="{("ok" if status == "Unchanged" else "warn")}">{escape(status)}</td></tr>'
        for path, status in results.items()
    )
    report = folder / (host + ".html")
    report.write_text(
        f"""<!doctype html><meta charset="utf-8"><title>Configuration drift</title>
    <style>body{{background:#0d1824;color:#eef4fa;font:19px system-ui;margin:5% 7%}}
    header,.ok{{color:#77dec8}}header{{letter-spacing:3px;font-size:16px}}
    h1{{font-size:40px;margin:15px 0}}p,th{{color:#aec1d5;font-weight:400}}
    table{{width:100%;border-collapse:collapse;margin-top:26px;text-align:left}}
    td,th{{padding:15px;border-bottom:1px solid #2c4054}}td:first-child{{font:18px monospace}}
    .warn{{color:#ffcb83}}td:last-child,th:last-child{{text-align:right}}</style>
    <header>SERVERKIT / CONFIGURATION DRIFT</header><h1>{host}</h1>
    <p>{count} changed · {len(results)} paths compared with the approved baseline</p>
    <table><tr><th>Managed path</th><th>Difference</th></tr>{rows}</table>
    <p>Read-only check · No server settings were changed.</p>""",
        encoding="utf8",
    )
    print(f"{count} changed. Report: {report}")
    for path, status in results.items():
        if status != "Unchanged":
            print(path, status)
    return 2 if count else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["baseline", "check"])
    parser.add_argument("host")
    args = parser.parse_args()
    if os.name == "posix":
        os.umask(0o077)
    sys.exit(review(args.action, args.host, json.load(sys.stdin)))
