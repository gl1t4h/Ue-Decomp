#!/usr/bin/env python3
"""
uelevels.py - dump a game's placed objects and event wiring from level definition JSON.

    python tools/uelevels.py plan D:/Work/SomeGame/loose
    python tools/uelevels.py run  D:/Work/SomeGame/loose --out D:/Work/SomeGame/levels
    python tools/uelevels.py run  D:/Work/SomeGame/loose --out D:/Work/SomeGame/levels --only shipped

Some games ship their levels as JSON definitions next to the packaged assets. Each placed
object records its prefab type, transform, prop overrides, which script it runs, and which
other objects its events are wired to. That is the placement data a rebuild needs - reading
it beats guessing transforms out of a cooked map.

Data shapes this handles, both of which occur in the same game:

    { "type": "ObjectPrefab", "value": { "prefabType": ..., "position": [x, y, z], ... } }

    components:       { "<script>.luau": { "Script": "...", "props": { "Team": { "Key": "team",
                                                                            "_value": 1 } } } }
    outgoingConnections:
                      { "<component>": { "<target idx>": { "<script>": { "<event>": "<handler>" } } } }
    references:       { "<idx>": { "Name": "primaryScoreboard", "_type": "score" } }

Keys are read case-insensitively: newer files write `Script`/`Key`, older ones `script`/`key`.

Writes to --out: one Markdown page per level (placement table + wiring table), an INDEX.md,
`placed-objects.csv` and `links.csv`. `plan` writes nothing. Standard library only.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
from pathlib import Path

LEVEL_DIR_NAMES = {"leveldefinitions", "levels", "leveldefs"}
EDITOR_DIRS = ("debug/", "demo/", "demo_practice/", "presets/", "history/", "unittests/")

PLACEMENT_COLUMNS = ["level", "category", "prefab", "name", "position", "rotation",
                     "scale", "scripts", "server_only", "overrides"]
LINK_COLUMNS = ["level", "source", "source_prefab", "component", "event",
                "script", "target", "target_prefab", "handler"]


def g(d, *names, default=None):
    """Case-insensitive key read - the data mixes `Script` and `script` in the same game."""
    if not isinstance(d, dict):
        return default
    lowered = {str(k).lower(): v for k, v in d.items()}
    for name in names:
        if name.lower() in lowered:
            return lowered[name.lower()]
    return default


def find_level_dir(root: Path, explicit: Path | None) -> Path:
    if explicit:
        return explicit
    if (root / "level.json").exists() or any(root.glob("*/level.json")):
        return root
    for d in sorted(root.rglob("*")):
        if d.is_dir() and d.name.lower() in LEVEL_DIR_NAMES:
            return d
    raise SystemExit(f"no LevelDefinitions/ folder under {root} - pass --leveldefs")


def category_of(rel: Path) -> str:
    posix = rel.as_posix()
    if posix.lower().startswith(EDITOR_DIRS):
        return "editor/test"
    if rel.name == "level.json" and "_a2level" in posix.lower():
        return "shipped level"
    return "legacy level"


def is_level_file(path: Path) -> bool:
    posix = path.as_posix().lower()
    return (path.suffix.lower() == ".json"
            and "/scripts/" not in posix
            and path.name.lower() != "settings.json")


def collect_objects(node) -> list[dict]:
    """Every placed object, wherever it sits in the document."""
    found, stack = [], [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            value = g(n, "value")
            if g(n, "type") == "ObjectPrefab" and isinstance(value, dict):
                found.append(value)
            stack.extend(n.values())
        elif isinstance(n, list):
            stack.extend(n)
    return found


def fmt_vec(value, digits=1) -> str:
    if not isinstance(value, list) or not value:
        return ""
    parts = []
    for item in value:
        try:
            parts.append(f"{float(item):.{digits}f}")
        except (TypeError, ValueError):
            parts.append(str(item))
    return "(" + ", ".join(parts) + ")"


def fmt_scale(value) -> str:
    if isinstance(value, list):
        return fmt_vec(value, 3)
    if isinstance(value, (int, float)):
        return f"{value:g}"
    return "" if value is None else str(value)


def scripts_of(obj: dict) -> str:
    comps = g(obj, "components") or {}
    if not isinstance(comps, dict):
        return ""
    names = set()
    for comp_name, comp in comps.items():
        script = g(comp, "script")
        if script:
            names.add(str(script))
        elif isinstance(comp_name, str) and comp_name.lower().endswith((".luau", ".lua")):
            names.add(comp_name)
    return ", ".join(sorted(names))


def overrides_of(obj: dict) -> str:
    """Designer prop overrides plus `default__*` server values, de-duplicated."""
    seen, parts = set(), []
    comps = g(obj, "components") or {}
    if isinstance(comps, dict):
        for comp in comps.values():
            props = g(comp, "props") or {}
            if not isinstance(props, dict):
                continue
            for prop_name, prop in props.items():
                value = g(prop, "_value")
                if value is None:
                    continue
                key = str(g(prop, "key") or prop_name)
                seen.add((key, repr(value)))
                parts.append(f"{key}={value!r}")
    server = g(obj, "serverData") or {}
    if isinstance(server, dict):
        for raw_key, value in server.items():
            raw_key = str(raw_key)
            if not raw_key.lower().startswith("default__"):
                continue
            key = raw_key[len("default__"):]
            if (key, repr(value)) in seen:
                continue
            seen.add((key, repr(value)))
            parts.append(f"{key}={value!r}")
    return "; ".join(parts)


def links_of(obj: dict, by_idx: dict[str, dict], refs: dict[str, dict]) -> list[dict]:
    """Flatten `component -> target -> script -> {event: handler}` into rows."""
    table = g(obj, "outgoingConnections") or {}
    if not isinstance(table, dict):
        return []
    rows = []
    for component, targets in table.items():
        if not isinstance(targets, dict):
            continue
        for target_idx, by_script in targets.items():
            if not isinstance(by_script, dict):
                continue
            target = by_idx.get(str(target_idx))
            ref = refs.get(str(target_idx)) or {}
            target_label = (g(target, "name") if target else None) or g(ref, "Name") \
                or str(target_idx)
            target_prefab = (g(target, "prefabType") if target else None) or g(ref, "_type") or ""
            for script, events in by_script.items():
                if not isinstance(events, dict):
                    continue
                for event, handler in events.items():
                    rows.append({
                        "component": str(component),
                        "event": str(event),
                        "script": str(script),
                        "target": str(target_label),
                        "target_prefab": str(target_prefab),
                        "handler": str(handler),
                    })
    return rows


def load_levels(level_dir: Path, only: str) -> list[dict]:
    levels = []
    for path in sorted(level_dir.rglob("*.json")):
        if not is_level_file(path):
            continue
        rel = path.relative_to(level_dir)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            levels.append({"rel": rel, "category": category_of(rel),
                           "error": str(exc), "objects": []})
            continue
        objects = collect_objects(data)
        cat = category_of(rel)
        if only == "shipped" and cat != "shipped level":
            continue
        levels.append({"rel": rel, "category": cat, "error": None, "objects": objects})
    return levels


def summarise(levels: list[dict]) -> tuple[list[dict], list[dict], collections.Counter]:
    placements, links = [], []
    counts = collections.Counter()
    for level in levels:
        name = level["rel"].as_posix().replace("/", "__").removesuffix(".json")
        objects = level["objects"]
        by_idx = {str(g(o, "idx")): o for o in objects if g(o, "idx")}
        refs = {}
        for o in objects:
            table = g(o, "references") or {}
            if isinstance(table, dict):
                refs.update({str(k): v for k, v in table.items() if isinstance(v, dict)})

        level["name"] = name
        level["rows"] = []
        level["links"] = []
        for obj in sorted(objects, key=lambda o: (str(g(o, "prefabType")),
                                                 str(g(o, "name") or g(o, "idx")))):
            row = [
                name, level["category"],
                g(obj, "prefabType", default=""),
                g(obj, "name") or g(obj, "idx", default=""),
                fmt_vec(g(obj, "position")),
                fmt_vec(g(obj, "rotation")),
                fmt_scale(g(obj, "scale")),
                scripts_of(obj),
                "yes" if g(obj, "serverOnly") else "",
                overrides_of(obj),
            ]
            level["rows"].append(row)
            placements.append(row)
            counts["objects"] += 1
            counts["with_scripts"] += 1 if row[7] else 0
            counts["with_overrides"] += 1 if row[9] else 0
            for link in links_of(obj, by_idx, refs):
                link_row = [name, row[3], row[2], link["component"], link["event"],
                            link["script"], link["target"], link["target_prefab"],
                            link["handler"]]
                level["links"].append(link_row)
                links.append(link_row)
                counts["links"] += 1
        counts["levels"] += 1
    return placements, links, counts


def write_level_page(out: Path, level: dict) -> None:
    counts = collections.Counter(g(o, "prefabType", default="?") for o in level["objects"])
    lines = [
        f"# {level['name']}",
        "",
        f"- source: `{level['rel'].as_posix()}`",
        f"- category: {level['category']}",
        f"- placed objects: {len(level['objects'])}",
        f"- event links: {len(level['links'])}",
        "",
        "Positions are Unreal units (cm), rotation in degrees, scale scalar or (x, y, z).",
        "Overrides merge component `props` with `default__*` server values (de-duplicated).",
        "",
    ]
    if level["error"]:
        lines += [f"**Parse error:** `{level['error']}`", ""]
    if counts:
        lines += ["| Prefab | Count |", "|---|---|"]
        lines += [f"| `{k}` | {v} |" for k, v in counts.most_common()]
        lines.append("")
    lines += ["## Placed objects", "",
              "| # | Prefab | Name | Position | Rotation | Scale | Script(s) | Server | Overrides |",
              "|---|---|---|---|---|---|---|---|---|"]
    for i, row in enumerate(level["rows"], 1):
        cells = [str(c).replace("|", "/") for c in row[2:]]
        lines.append(f"| {i} | " + " | ".join(cells) + " |")
    if level["links"]:
        lines += ["", "## Event wiring", "",
                  "`source --component.event--> target (script): handler`", "",
                  "| Source | Component | Event | Target | Target prefab | Script | Handler |",
                  "|---|---|---|---|---|---|---|"]
        for row in level["links"]:
            _, src, _, comp, event, script, target, tprefab, handler = row
            lines.append(f"| `{src}` | `{comp}` | `{event}` | `{target}` | `{tprefab}` "
                         f"| `{script}` | `{handler}` |")
    (out / f"{level['name']}.md").write_text("\n".join(lines) + "\n",
                                             encoding="utf-8", newline="\n")


def run(root: Path, out: Path | None, leveldefs: Path | None, only: str, apply: bool) -> int:
    if not root.is_dir():
        raise SystemExit(f"not a directory: {root}")
    level_dir = find_level_dir(root, leveldefs)
    levels = load_levels(level_dir, only)
    placements, links, counts = summarise(levels)
    by_cat = collections.Counter(level["category"] for level in levels)
    types = collections.Counter(row[2] for row in placements)

    print(f"level dir : {level_dir}")
    print(f"files     : {counts['levels']} level file(s) {dict(by_cat)}")
    print(f"objects   : {counts['objects']} placed, {counts['with_scripts']} with a script, "
          f"{counts['with_overrides']} with overrides")
    print(f"wiring    : {counts['links']} event link(s)")
    for name, count in types.most_common(8):
        print(f"   {count:>4}x {name}")
    if not apply:
        print("\ndry run - nothing written. use `run --out DIR` to write.")
        return 0
    if out is None:
        raise SystemExit("run needs --out")

    out.mkdir(parents=True, exist_ok=True)
    for level in levels:
        write_level_page(out, level)

    with open(out / "placed-objects.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(PLACEMENT_COLUMNS)
        writer.writerows(placements)
    with open(out / "links.csv", "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(LINK_COLUMNS)
        writer.writerows(links)

    index = ["# Level definitions - placed objects and wiring", "",
             f"{counts['objects']} placed objects and {counts['links']} event links across "
             f"{counts['levels']} level file(s).",
             "Positions are Unreal units (cm), rotation in degrees.",
             "`Overrides` merges per-component `props` with `default__*` server values.", "",
             "| Level | Category | Objects | Links | Top prefabs |", "|---|---|---|---|---|"]
    for level in levels:
        top = collections.Counter(g(o, "prefabType", default="?")
                                  for o in level["objects"]).most_common(4)
        index.append(f"| `{level['rel'].as_posix()}` | {level['category']} "
                     f"| {len(level['rows'])} | {len(level['links'])} "
                     f"| {', '.join(f'`{k}` x{v}' for k, v in top)} |")
    (out / "INDEX.md").write_text("\n".join(index) + "\n", encoding="utf-8", newline="\n")

    print(f"\nwrote {counts['levels']} level page(s) -> {out}")
    print(f"wrote {out / 'INDEX.md'}")
    print(f"wrote {out / 'placed-objects.csv'}")
    print(f"wrote {out / 'links.csv'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Dump placed objects and event wiring from level definition JSON.")
    sub = ap.add_subparsers(dest="mode", required=True)
    for mode, help_text in (("plan", "report what would be dumped, write nothing"),
                            ("run", "write the tables")):
        p = sub.add_parser(mode, help=help_text)
        p.add_argument("root", help="unpacked game tree, or a LevelDefinitions folder")
        p.add_argument("--out", help="output directory (required for `run`)")
        p.add_argument("--leveldefs", help="level definition folder if auto-detect is wrong")
        p.add_argument("--only", choices=("all", "shipped"), default="all",
                       help="limit to shipped *_a2level levels (default: all)")
    args = ap.parse_args(argv)
    return run(
        Path(args.root).expanduser().resolve(),
        Path(args.out).expanduser().resolve() if args.out else None,
        Path(args.leveldefs).expanduser().resolve() if args.leveldefs else None,
        args.only,
        apply=args.mode == "run",
    )


if __name__ == "__main__":
    raise SystemExit(main())
