"""Compare Ansible stat results against an explicitly approved, per-host baseline."""

import argparse
import json
import os
from pathlib import Path
import re
import sys

from report_page import page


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
    report = folder / (host + ".html")
    report.write_text(
        page(
            title=host,
            summary="Configuration compared with the baseline approved for this host.",
            result=f"{count} of {len(results)} paths changed" if count else "No changes",
            passed=not count,
            columns=["Managed path", "Difference"],
            rows=[
                ((path, status[0].upper() + status[1:]), status == "Unchanged")
                for path, status in results.items()
            ],
            note="This check only reads the server. No settings were changed.",
        ),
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
