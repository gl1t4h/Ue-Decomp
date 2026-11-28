#!/usr/bin/env python3
"""
uemanifest.py - inventory an extracted asset tree so a rebuild can be scoped.

    python tools/uemanifest.py scan D:/Work/SomeGame/legacy
    python tools/uemanifest.py scan D:/Work/SomeGame/legacy --csv inventory.csv
    python tools/uemanifest.py scan D:/Work/SomeGame/legacy --json inventory.json --top 40

Reports file counts and bytes by kind, the top-level content roots (mirror these in the
project before importing), the extension mix, and integrity problems that predict trouble
later: .uasset without .uexp, .umap without .uexp, zero-byte packages.

Read-only. Standard library only. Bounded: refuses to walk trees above MAX_FILES.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

MAX_FILES = 2_000_000

KINDS = {
    ".uasset": "package",
    ".umap": "level",
    ".uexp": "export-payload",
    ".ubulk": "bulk",
    ".uptnl": "optional-bulk",
    ".pak": "container",
    ".utoc": "iostore-toc",
    ".ucas": "iostore-data",
    ".sig": "signature",
    ".usmap": "mappings",
    ".locres": "localisation",
    ".locmeta": "localisation-meta",
    ".uplugin": "plugin-descriptor",
    ".ini": "config",
    ".wem": "audio",
    ".bnk": "audio-bank",
    ".bank": "audio-bank",
    ".bk2": "video",
    ".mp4": "video",
    ".ufont": "font",
    ".ttf": "font",
    ".otf": "font",
    ".png": "image",
    ".tga": "image",
    ".jpg": "image",
    ".json": "data",
    ".csv": "data",
    ".kms": "decompiled-logic",
}


def human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"


def scan(root: Path) -> dict:
    by_kind: Counter = Counter()
    by_kind_bytes: Counter = Counter()
    by_ext: Counter = Counter()
    by_root: Counter = Counter()
    roots_bytes: Counter = Counter()
    empty: list[str] = []
    packages: set[str] = set()
    payloads: set[str] = set()
    files = 0
    total = 0

    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = Path(dirpath) / name
            try:
                size = path.stat().st_size
            except OSError:
                continue
            files += 1
            if files > MAX_FILES:
                raise SystemExit(f"refusing to walk more than {MAX_FILES} files "
                                 f"under {root}; point --root at a subtree")
            total += size
            ext = path.suffix.lower()
            kind = KINDS.get(ext, ext.lstrip(".") or "no-extension")
            by_kind[kind] += 1
            by_kind_bytes[kind] += size
            by_ext[ext or "(none)"] += 1

            rel = path.relative_to(root)
            parts = rel.parts
            top = parts[0] if len(parts) > 1 else "(root)"
            by_root[top] += 1
            roots_bytes[top] += size

            if size == 0:
                empty.append(str(rel))
            if ext in (".uasset", ".umap"):
                packages.add(str(path.with_suffix("")))
            elif ext == ".uexp":
                payloads.add(str(path.with_suffix("")))

    missing_payload = sorted(packages - payloads)
    orphan_payload = sorted(payloads - packages)

    return {
        "root": str(root),
        "files": files,
        "bytes": total,
        "kinds": {k: {"files": by_kind[k], "bytes": by_kind_bytes[k]}
                  for k in sorted(by_kind)},
        "extensions": dict(by_ext.most_common()),
        "content_roots": {k: {"files": by_root[k], "bytes": roots_bytes[k]}
                          for k in sorted(by_root, key=lambda r: -roots_bytes[r])},
        "integrity": {
            "packages": len(packages),
            "payloads": len(payloads),
            "package_without_payload": len(missing_payload),
            "payload_without_package": len(orphan_payload),
            "empty_files": len(empty),
            "examples_missing_payload": missing_payload[:10],
            "examples_orphan_payload": orphan_payload[:10],
            "examples_empty": empty[:10],
        },
    }


def print_report(data: dict, top: int) -> None:
    print(f"root      {data['root']}")
    print(f"files     {data['files']:,}")
    print(f"size      {human(data['bytes'])}")
    print()
    print(f"{'kind':<16}{'files':>10}{'size':>14}")
    print("-" * 40)
    for kind, entry in sorted(data["kinds"].items(),
                              key=lambda kv: -kv[1]["bytes"]):
        print(f"{kind:<16}{entry['files']:>10,}{human(entry['bytes']):>14}")

    print()
    print(f"top content roots (mirror these before importing) - {top} of "
          f"{len(data['content_roots'])}")
    for name, entry in list(data["content_roots"].items())[:top]:
        print(f"  {name:<40}{entry['files']:>9,} files  {human(entry['bytes'])}")

    integrity = data["integrity"]
    print()
    print("integrity")
    print(f"  packages            {integrity['packages']:,}")
    print(f"  export payloads     {integrity['payloads']:,}")
    problems = 0
    if integrity["package_without_payload"]:
        problems += 1
        print(f"  package without .uexp  {integrity['package_without_payload']:,}  "
              f"(wrong engine version, or a filtered extraction)")
        for example in integrity["examples_missing_payload"][:5]:
            print(f"      {example}")
    if integrity["payload_without_package"]:
        problems += 1
        print(f"  .uexp without package  {integrity['payload_without_package']:,}")
        for example in integrity["examples_orphan_payload"][:5]:
            print(f"      {example}")
    if integrity["empty_files"]:
        problems += 1
        print(f"  zero-byte files        {integrity['empty_files']:,}")
        for example in integrity["examples_empty"][:5]:
            print(f"      {example}")
    if not problems:
        print("  clean")
    print()
    print(f"next: python tools/ueproject.py new <dest> --name <Game> --ue <version>")


def write_csv(data: dict, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["group", "name", "files", "bytes"])
        for kind, entry in data["kinds"].items():
            writer.writerow(["kind", kind, entry["files"], entry["bytes"]])
        for name, entry in data["content_roots"].items():
            writer.writerow(["content_root", name, entry["files"], entry["bytes"]])
        for ext, count in data["extensions"].items():
            writer.writerow(["extension", ext, count, ""])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inventory an extracted asset tree.")
    sub = ap.add_subparsers(dest="mode", required=True)
    scan_p = sub.add_parser("scan", help="walk a tree and report")
    scan_p.add_argument("root", help="extracted asset directory")
    scan_p.add_argument("--json", help="write the full report as JSON")
    scan_p.add_argument("--csv", help="write a flattened report as CSV")
    scan_p.add_argument("--top", type=int, default=20,
                        help="content roots to list (default 20)")
    args = ap.parse_args(argv)

    root = Path(args.root).expanduser()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2

    data = scan(root)
    print_report(data, args.top)

    if args.json:
        Path(args.json).write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"\nwrote {args.json}")
    if args.csv:
        write_csv(data, Path(args.csv))
        print(f"wrote {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
