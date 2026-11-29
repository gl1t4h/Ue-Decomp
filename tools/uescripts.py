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


def build_links(prefabs: list[Path], assets_root: Path,
                scripts: dict[str, Path]) -> list[dict]:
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
            "hint_script": None,
            "hint_coverage": 0.0,
        }
        if stem in stems:
            row["script"], row["linked_by"] = stems[stem], "filename"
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
        rows.append(row)
    return rows


def write_markdown(out: Path, rows: list[dict], index: list[dict],
                   counts: Counter) -> None:
    linked = [r for r in rows if r["linked_by"] == "filename"]
    lines = [
        "# Luau script layer",
        "",
        f"Scripts found: {counts['files']} files, {counts['unique']} unique contents.",
        f"Prefab packages found: {counts['prefabs']}.",
        f"Prefabs linked by filename: {len(linked)} of {len(rows)}.",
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
              "Only filename matches are asserted here.", "",
              "| Prefab | Script | Linked by | Hint |", "|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["prefab"]):
        hint = (f"{r['hint_coverage']:.2f} {r['hint_script']}.luau"
                if r["hint_coverage"] else "")
        lines.append(f"| `{r['prefab']}` | "
                     + (f"`{r['script']}`" if r["script"] else "not established")
                     + f" | {r['linked_by'] or '-'} | {hint} |")
    lines += ["", "## Reading the hint column", "",
              "A high hint with no filename match means the prefab's stub names overlap a script's",
              "`Invoke_*` declarations. Shared definition blocks make this noisy, so it is never",
              "treated as a link. Use it to know where to look, not to conclude.", ""]
    (out / "LUAU.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")


def run(root: Path, out: Path | None, assets: Path | None, apply: bool) -> int:
    if not root.is_dir():
        raise SystemExit(f"not a directory: {root}")
    assets_root = assets or root

    scripts = find_scripts(root)
    by_hash = dedupe(scripts)
    canonical = {h: resolve_canonical(paths, root) for h, paths in by_hash.items()}
    prefabs = find_prefabs(assets_root)
    links = build_links(prefabs, assets_root, {h: p for h, p in canonical.items()})

    counts = Counter(
        files=len(scripts),
        unique=len(by_hash),
        prefabs=len(prefabs),
        linked=sum(1 for r in links if r["linked_by"] == "filename"),
    )

    print(f"root    : {root}")
    print(f"assets  : {assets_root}")
    print(f"scripts : {counts['files']} file(s), {counts['unique']} unique, "
          f"{sum(p.stat().st_size for p in scripts):,} bytes")
    print(f"prefabs : {counts['prefabs']} package(s) with ObjectPrefab/LuauScript markers")
    print(f"links   : {counts['linked']} by filename, "
          f"{counts['prefabs'] - counts['linked']} not established")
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
    args = ap.parse_args(argv)
    return run(
        Path(args.root).expanduser().resolve(),
        Path(args.out).expanduser().resolve() if args.out else None,
        Path(args.assets).expanduser().resolve() if args.assets else None,
        apply=args.mode == "run",
    )


if __name__ == "__main__":
    raise SystemExit(main())
