#!/usr/bin/env python3
"""
uescripts.py - find, dedupe and index the Luau script layer of a packaged UE game.

    python tools/uescripts.py plan D:/Work/SomeGame/loose
    python tools/uescripts.py run  D:/Work/SomeGame/loose --out D:/Work/SomeGame/luau
    python tools/uescripts.py run  D:/Work/SomeGame/loose --out D:/Work/SomeGame/luau \
                                  --assets D:/Work/SomeGame/legacy

Some shipped games put their gameplay in a scripting layer instead of (or alongside) Blueprints.
Where that layer is Luau, the scripts are stored **as plain text** inside the containers, and
`retoc unpack` recovers them as ordinary files - no mappings, no decompilation, no keys.

Two things this tool does:

  1. **Scripts.** Finds `.luau`/`.lua` files, dedupes them by content hash (each level usually
     keeps its own copy of the same script), and copies one readable file per unique script.
  2. **Prefabs.** Finds `.uasset` packages whose name map mentions `ObjectPrefab` or
     `LuauScript` - the assets that blueprints tools refuse with `No ClassExport` because they
     have no class export and no bytecode - reads their Luau type stub out of the `.uexp`, and
     builds a prefab -> script table.

The link table only asserts **filename matches**. Name overlap between a prefab's stub and the
`Invoke_*` declarations in a shared script is reported as a hint, never as a link: one big
`gamemode.luau` declaring 87 event names "matches" half the prefabs by accident.

`plan` writes nothing. `run` writes the copies, `luau-links.json` and `LUAU.md` under `--out`.
Standard library only, no network.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from collections import Counter
from pathlib import Path

SCRIPT_SUFFIXES = {".luau", ".lua"}
PREFAB_MARKERS = (b"ObjectPrefab", b"LuauScript")
STUB_RE = re.compile(r"local\s+([A-Za-z_]\w*)\s*:")
INVOKE_RE = r"Invoke_{}"


def find_scripts(root: Path) -> list[Path]:
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in SCRIPT_SUFFIXES
    )


def dedupe(scripts: list[Path]) -> dict[str, list[Path]]:
    """sha256 -> every copy of that script, biggest-count first is applied by the caller."""
    by_hash: dict[str, list[Path]] = {}
    for p in scripts:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        by_hash.setdefault(digest, []).append(p)
    return by_hash


def resolve_canonical(paths: list[Path], root: Path) -> Path:
    """Prefer a shared `Content/Scripts/` copy over a per-level duplicate."""
    def score(p: Path) -> tuple[int, int, str]:
        rel = p.relative_to(root).as_posix().lower()
        shared = 0 if "/levels/" in rel or "leveldefinitions" in rel else 1
        live = 1 if "livescripts" in rel else 0
        return (-shared, live, rel)
    return sorted(paths, key=score)[0]


def find_prefabs(assets_root: Path) -> list[Path]:
    prefabs = []
    for p in assets_root.rglob("*.uasset"):
        try:
            data = p.read_bytes()
        except OSError:
            continue
        if any(m in data for m in PREFAB_MARKERS):
            prefabs.append(p)
    return sorted(prefabs)


def read_stub(asset: Path) -> list[str]:
    """The `local Name: (args) -> (ret)` declarations stored in the .uexp."""
    blob = asset.read_bytes()
    uexp = asset.with_suffix(".uexp")
    if uexp.exists():
        blob += uexp.read_bytes()
    text = blob.decode("latin-1", "replace")
    seen, out = set(), []
    for name in STUB_RE.findall(text):
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def normalise(name: str) -> str:
    """`PrimitiveCubePurple` and `Primitive_Cube_Purple` are the same prefab."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def find_leveldefs(root: Path, explicit: Path | None) -> list[Path]:
    if explicit:
        return sorted(explicit.rglob("*.json")) if explicit.is_dir() else []
    out: list[Path] = []
    for d in root.rglob("*"):
        if d.is_dir() and d.name.lower() == "leveldefinitions":
            out.extend(sorted(d.rglob("*.json")))
    return out


def level_object_map(jsons: list[Path]) -> dict[str, dict]:
    """prefabType -> scripts and placement count, read from placed ObjectPrefab instances.

    A level definition stores each placed object as {type: ObjectPrefab, value: {...}} with a
    `prefabType` tag and a `components` map whose entries name the script the object runs. That
    is the authoritative wiring - better evidence than either filename or stub-name overlap.
    A generic prefab (e.g. `Cube`) is used as a carrier for several scripts, so the value here
    can be a set.
    """
    merged: dict[str, dict] = {}
    for f in jsons:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                value = node.get("value")
                if node.get("type") == "ObjectPrefab" and isinstance(value, dict):
                    tag = value.get("prefabType")
                    comps = value.get("components") or {}
                    if isinstance(tag, str) and isinstance(comps, dict):
                        scripts = {
                            c["script"] for c in comps.values()
                            if isinstance(c, dict) and isinstance(c.get("script"), str)
                        }
                        entry = merged.setdefault(
                            normalise(tag),
                            {"prefab_type": tag, "scripts": set(), "levels": set(),
                             "placements": 0})
                        entry["placements"] += 1
                        if scripts:
                            entry["scripts"].update(scripts)
                            entry["levels"].add(f.stem)
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
    return {
        key: {"prefab_type": v["prefab_type"],
              "scripts": sorted(v["scripts"]),
              "levels": sorted(v["levels"]),
              "placements": v["placements"]}
        for key, v in merged.items()
    }


def build_links(prefabs: list[Path], assets_root: Path,
                scripts: dict[str, Path],
                level_map: dict[str, dict] | None = None) -> list[dict]:
    # key everything by lower-case stem: that is what both the filename match and the
    # hint score compare against, and mixing hash keys in here silently breaks the lookup
    stems = {p.stem.lower(): p.stem for p in scripts.values()}
    texts = {p.stem.lower(): p.read_text(encoding="utf-8", errors="replace")
             for p in scripts.values()}
    rows = []
    for asset in prefabs:
        stubs = read_stub(asset)
        stem = asset.stem.lower()
        row = {
            "prefab": asset.relative_to(assets_root).with_suffix("").as_posix(),
            "stub_functions": stubs,
            "script": None,
            "linked_by": "",
            "level_scripts": [],
            "level_prefab_type": None,
            "level_placements": 0,
            "hint_script": None,
            "hint_coverage": 0.0,
        }
        from_levels = (level_map or {}).get(normalise(asset.stem))
        if from_levels:
            row["level_scripts"] = from_levels["scripts"]
            row["level_prefab_type"] = from_levels["prefab_type"]
            row["level_placements"] = from_levels["placements"]
        if stem in stems:
            row["script"], row["linked_by"] = stems[stem], "filename"
        elif from_levels and len(from_levels["scripts"]) == 1:
            row["script"] = Path(from_levels["scripts"][0]).stem
            row["linked_by"] = "level definitions"
        elif from_levels and from_levels["scripts"]:
            # generic carrier prefab (e.g. Cube) that runs a different script per instance
            row["linked_by"] = "level definitions (multi-script prefab)"
        elif stubs:
            best, coverage = None, 0.0
            for key, text in texts.items():
                hit = sum(1 for s in stubs if INVOKE_RE.format(s) in text)
                cov = hit / len(stubs)
                if cov > coverage:
                    best, coverage = key, cov
            if best and coverage >= 0.5:
                # recorded as a hint only - a shared definition block inflates this
                row["hint_coverage"] = round(coverage, 2)
                row["hint_script"] = stems[best]
        # A prefab placed in level data with no script component is not "unknown": it has no
        # Luau at all and its behaviour is native. Only never-placed ones stay unknown.
        row["status"] = ("linked" if row["linked_by"]
                         else "native-only" if row["level_placements"]
                         else "unknown")
        rows.append(row)
    return rows


def write_markdown(out: Path, rows: list[dict], index: list[dict],
                   counts: Counter) -> None:
    linked = [r for r in rows if r["linked_by"]]
    narrow = [r for r in rows if "content/prefabs/" in r["prefab"].lower()]
    narrow_status = {s: sum(1 for r in narrow if r["status"] == s)
                     for s in ("linked", "native-only", "unknown")}
    lines = [
        "# Luau script layer",
        "",
        f"Scripts found: {counts['files']} files, {counts['unique']} unique contents.",
        f"Prefab packages found: {counts['prefabs']} marker matches, "
        f"{counts['prefabs_narrow']} of them under `Content/Prefabs/`.",
        f"Prefabs linked: {len(linked)} of {len(rows)} "
        f"(filename {sum(1 for r in rows if r['linked_by'] == 'filename')}, "
        f"level data {sum(1 for r in rows if r['linked_by'].startswith('level'))}).",
        f"Prefabs with no Luau at all (placed, no script component): "
        f"{sum(1 for r in rows if r['status'] == 'native-only')}. "
        f"Never placed in shipped level data: {sum(1 for r in rows if r['status'] == 'unknown')}.",
        f"Under `Content/Prefabs/` ({len(narrow)} prefabs): {narrow_status['linked']} linked, "
        f"{narrow_status['native-only']} native-only, {narrow_status['unknown']} never placed.",
        "",
        "## Unique scripts",
        "",
        "| Bytes | Script | Also duplicated at |",
        "|---|---|---|",
    ]
    for item in sorted(index, key=lambda i: -i["bytes"]):
        dupes = ", ".join(f"`{d}`" for d in item["also_at"][:3])
        if len(item["also_at"]) > 3:
            dupes += f", +{len(item['also_at']) - 3}"
        lines.append(f"| {item['bytes']:,} | `{item['script']}` | {dupes} |")
    lines += ["", "## Prefab -> script", "",
              "Filename matches and level-definition wiring are asserted. The hint column is not.", "",
              "| Prefab | Script | Linked by | Level scripts | Placed | Hint |",
              "|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["prefab"]):
        hint = (f"{r['hint_coverage']:.2f} {r['hint_script']}.luau"
                if r["hint_coverage"] else "")
        level = ", ".join(f"`{s}`" for s in r["level_scripts"]) or ""
        shown = (f"`{r['script']}`" if r["script"]
                 else {"native-only": "no Luau (native)",
                       "unknown": "never placed"}.get(r["status"], "-"))
        lines.append(f"| `{r['prefab']}` | {shown} | {r['linked_by'] or '-'} | {level} "
                     f"| {r['level_placements'] or ''} | {hint} |")
    lines += ["", "## Reading the hint column", "",
              "A high hint with no filename match means the prefab's stub names overlap a script's",
              "`Invoke_*` declarations. Shared definition blocks make this noisy, so it is never",
              "treated as a link. Use it to know where to look, not to conclude.", ""]
    (out / "LUAU.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def run(root: Path, out: Path | None, assets: Path | None, apply: bool,
        leveldefs: Path | None = None) -> int:
    if not root.is_dir():
        raise SystemExit(f"not a directory: {root}")
    assets_root = assets or root

    scripts = find_scripts(root)
    by_hash = dedupe(scripts)
    canonical = {h: resolve_canonical(paths, root) for h, paths in by_hash.items()}
    prefabs = find_prefabs(assets_root)
    level_jsons = find_leveldefs(root, leveldefs)
    level_map = level_object_map(level_jsons)
    links = build_links(prefabs, assets_root, {h: p for h, p in canonical.items()},
                        level_map)

    # Two counts on purpose: the marker scan sees any package that mentions ObjectPrefab or
    # LuauScript (including assets that merely reference a prefab), while the narrow one is
    # what the docs quote - the prefabs that actually live under Content/Prefabs/.
    narrow = [p for p in prefabs
              if "content/prefabs/" in p.relative_to(assets_root).as_posix().lower()]
    counts = Counter(
        files=len(scripts),
        unique=len(by_hash),
        prefabs=len(prefabs),
        prefabs_narrow=len(narrow),
        linked=sum(1 for r in links if r["linked_by"]),
        by_filename=sum(1 for r in links if r["linked_by"] == "filename"),
        by_levels=sum(1 for r in links if r["linked_by"].startswith("level")),
        level_types=len(level_map),
        level_json=len(level_jsons),
        native_only=sum(1 for r in links if r["status"] == "native-only"),
        unknown=sum(1 for r in links if r["status"] == "unknown"),
    )

    print(f"root    : {root}")
    print(f"assets  : {assets_root}")
    print(f"scripts : {counts['files']} file(s), {counts['unique']} unique, "
          f"{sum(p.stat().st_size for p in scripts):,} bytes")
    print(f"prefabs : {counts['prefabs']} package(s) with ObjectPrefab/LuauScript markers "
          f"({counts['prefabs_narrow']} under Content/Prefabs/)")
    print(f"leveldata: {counts['level_json']} json file(s), {counts['level_types']} prefab type(s) wired")
    print(f"links   : {counts['by_filename']} by filename, {counts['by_levels']} from level data, "
          f"{counts['native_only']} native-only, {counts['unknown']} never placed "
          f"(all {counts['prefabs']} marker matches)")
    narrow_rows = [r for r in links if "content/prefabs/" in r["prefab"].lower()]
    if narrow_rows:
        # the scope docs/10-luau.md quotes - printed separately so the two never look like a
        # contradiction when read side by side
        print(f"narrow  : {len(narrow_rows)} under Content/Prefabs - "
              f"{sum(1 for r in narrow_rows if r['status'] == 'linked')} linked, "
              f"{sum(1 for r in narrow_rows if r['status'] == 'native-only')} native-only, "
              f"{sum(1 for r in narrow_rows if r['status'] == 'unknown')} never placed")
    for h, p in sorted(canonical.items(), key=lambda kv: -kv[1].stat().st_size)[:10]:
        print(f"   {p.stat().st_size:>7,} B  {p.relative_to(root).as_posix()}")
    if not apply:
        print("\ndry run - nothing written. use `run` to write.")
        return 0
    if out is None:
        raise SystemExit("run needs --out")

    out.mkdir(parents=True, exist_ok=True)
    index = []
    for h, src in canonical.items():
        rel = src.relative_to(root)
        dst = out / "scripts" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        index.append({
            "sha256": h,
            "bytes": src.stat().st_size,
            "script": rel.as_posix(),
            "also_at": [p.relative_to(root).as_posix()
                        for p in by_hash[h] if p != src],
        })
    (out / "luau-links.json").write_text(
        json.dumps({"prefabs": links, "scripts": index}, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    write_markdown(out, links, index, counts)
    print(f"\nwrote {counts['unique']} script(s) -> {out / 'scripts'}")
    print(f"wrote {out / 'luau-links.json'}")
    print(f"wrote {out / 'LUAU.md'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Find, dedupe and link a game's Luau script layer.")
    sub = ap.add_subparsers(dest="mode", required=True)
    for mode, help_text in (("plan", "report what is there, write nothing"),
                            ("run", "copy unique scripts and write the link table")):
        p = sub.add_parser(mode, help=help_text)
        p.add_argument("root", help="unpacked game tree (or legacy asset tree)")
        p.add_argument("--out", help="output directory (required for `run`)")
        p.add_argument("--assets", help="separate asset tree holding the .uasset prefabs")
        p.add_argument("--leveldefs",
                       help="level definition folder (default: look for LevelDefinitions/ under root)")
    args = ap.parse_args(argv)
    return run(
        Path(args.root).expanduser().resolve(),
        Path(args.out).expanduser().resolve() if args.out else None,
        Path(args.assets).expanduser().resolve() if args.assets else None,
        apply=args.mode == "run",
        leveldefs=Path(args.leveldefs).expanduser().resolve() if args.leveldefs else None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
