# 02 - Extract the containers

Two commands in the happy path. Everything else here is the exception handling you will need
on a real title.

```bash
python tools/ueextract.py plan "D:/Games/SomeGame" --out D:/Work/SomeGame
python tools/ueextract.py run  "D:/Games/SomeGame" --out D:/Work/SomeGame
```

`plan` prints the exact command lines and writes nothing. `run` executes them in order and
reports per-file results. Both accept `--aes-key`, `--filter`, `--no-shaders`, `--bin`.

---

## Legacy: `.pak` with repak

```bash
# what is in it, and can we read it
repak info  "Content/Paks/SomeGame-WindowsNoEditor.pak"
repak list  "Content/Paks/SomeGame-WindowsNoEditor.pak" | head -40

# extract one
repak unpack "Content/Paks/SomeGame-WindowsNoEditor.pak" --output "./legacy"

# encrypted
repak --aes-key 0x0123...cdef unpack "game.pak" --output "./legacy"

# everything at once (reads better in PowerShell than in bash)
#   pwsh> repak unpack (gci *.pak) --output "F:/Work/Game/legacy"
```

`repak` writes the mount point stripped, so `../../../SomeGame/Content/Foo/Bar.uasset` lands
as `SomeGame/Content/Foo/Bar.uasset` under `--output`. `repak list --strip-prefix <p>` changes
what that prefix strip looks like.

Notes that matter:

- **Chunked paks**: `pakchunk0`, `pakchunk1`, `_P` patch chunks. Later chunks override earlier
  ones. If you extract them all into one folder, a patch's newer asset silently replaces the
  base one - which is what the game does, so that is usually correct. If you are diffing,
  extract per-pak instead.
- **Path traversal guard**: `repak` refuses paks that try to write outside the output dir.
  That is a feature; corrupted or malicious paks show up as refused entries.
- `UnrealPak.exe <pak> -extract <dir>` works as a fallback if you have an engine install, but
  it is far slower and needs the exact engine version.

---

## IoStore: `.utoc` + `.ucas` with retoc

```bash
# container facts
retoc info "Content/Paks/global.utoc"

# directory index (what asset paths live in this container)
retoc list "Content/Paks/global.utoc" | head -40

# convert everything in the Paks folder to legacy uasset/uexp
retoc --aes-key 0x0123...cdef to-legacy --version UE5_1 \
      "D:/Games/SomeGame/Content/Paks" \
      "D:/Work/SomeGame/legacy"

# narrow it: assets only, no shader conversion, one asset name substring
retoc to-legacy --no-shaders --version UE5_1 \
      --filter "Character" \
      "D:/Games/SomeGame/Content/Paks" \
      "D:/Work/SomeGame/legacy"
```

`INPUT` and `OUTPUT` are **positional** in retoc 0.1.x. `--input`/`--output` are not flags and
will be rejected by the argument parser.

Pass the **Paks directory**, not one `.utoc`. Every package needs chunks that live in
`global.utoc` (loader metadata, script objects); pointed at a single container, retoc reports
`0 extracted (N failed)` for every asset.

`--version` is required and must match the real engine version (`UE4_27`, `UE5_0` ... `UE5_7`).
The wrong one fails the same way - `0 extracted (N failed)` - and prints no error detail, so
if you see it, walk the version list (5.1, 5.2, 5.3, 5.4...) until one lands. `ueinfo.py`
prints a starting token from the build string or the container `TocVersion`.

`--filter` matches the asset file name, not a game path: `--filter "Prime"` keeps every asset
whose path contains `Prime`, while `--filter "/Game/Maps"` matches nothing. Always filter first
on a big game: a full `to-legacy` of a 40 GB title is tens of hours and hundreds of gigabytes.

`to-zen` is the inverse and is only needed if you are shipping a mod back into the game, not
for project reconstruction.

### What comes out

| File | Meaning |
|---|---|
| `.uasset` | package header + exports table |
| `.uexp` | export payloads (properties, bytecode) - **must stay next to the `.uasset`** |
| `.ubulk` | bulk data (mesh vertex/index buffers, texture mips) |
| `.uptnl` | optional bulk (streaming, derived data) |
| `.umap` | a level package (same pair rule as `.uasset`) |

If you see `.uexp` without `.uasset`, or a `.uasset` that fails to parse, your engine version
is wrong. Go back to stage 1.

---

## Shaders

Shader archives are the bulk of a modern game's size and are of no use for project
reconstruction - they are compiled GPU code for the shipped engine build. Use `--no-shaders`
on `retoc`, and ignore `ShaderArchive-*` / `.ushaderbytecode` in the pak. This alone cuts the
extraction from hundreds of GB to tens.

---

## Output layout that does not punish you later

```
D:/Work/SomeGame/
  legacy/            # .uasset/.uexp tree, preserved /Game/ paths
  loose/             # configs, ini, locres, videos lifted from .pak
  json/              # FModel/CAS JSON exports (stage 3)
  rebuild/           # editor project (stage 4)
```

Keep `legacy/` pristine. Treat it as the read-only source of truth; do every destructive or
experimental step in a copy. You will re-extract a subsystem at least once, and having the
original tree intact makes that a copy job instead of a full re-run.

---

## Disk space

Extraction is the greedy stage. Plan for it, or it eats the machine.

- **Budget roughly 3x the game's size** for a full run: the original install, the converted
  legacy tree, and whatever the editor imports. A 1.6 GB game with a 4.3 GB content tree is
  normal, not a bug — packaged assets are compressed and split across container chunks.
- **One copy, one location.** `retoc to-legacy` and `repak unpack` both produce a full tree.
  Running both, or running the same command twice into different folders, doubles it for no
  reason. Pick the format you need and delete the other.
- **Delete intermediates as you go.** Shader libraries, `.ubulk` payloads and whole subtrees
  you will not reconstruct are dead weight; a filtered re-extract is cheaper than carrying them.
- **Keep the small stuff, drop the bulk.** Digests, inventories, JSON dumps and per-asset logs
  are kilobytes. If you need to stop and come back later, keep those and delete the trees —
  the game files on disk are the source of truth, and a rerun rebuilds the trees byte-identical.

```bash
# what is actually big
cd /path/to/Work && du -sh * | sort -h | tail -10

# drop a converted tree once the assets you wanted are in the project
rm -rf Work/SomeGame/legacy Work/SomeGame/ue5
```

If a disk fills mid-extraction you get truncated `.uasset` files and confusing parse errors
later, not a clean failure. Check free space before you start, not after.

---

## Sanity checks before you call extraction done

```bash
# count and size by extension
python tools/uemanifest.py scan D:/Work/SomeGame/legacy --csv inventory.csv

# spot-check a package parses
UAssetGUI.exe tojson legacy/SomeGame/Content/Props/SM_Crate.uasset /tmp/crate.json 5.3
```

- Asset count in the thousands for a real game; a few hundred means your filter ate the tree.
- No zero-byte `.uasset`.
- `.uasset`/`.uexp` pairs match 1:1 (bulk-bearing assets may also have `.ubulk`).
- A known-good asset (a default material, a small texture) opens in UAssetGUI without
  warnings. If it does not, the version token is wrong.
