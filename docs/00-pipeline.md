# 00 - The pipeline

Five stages. Each one has a tool or a documented manual path; each one has a failure mode that
tells you which stage you are actually in.

```
  packaged game
       |
 (1) IDENTIFY      version, packaging, encryption, XR        tools/ueinfo.py
       |
 (2) EXTRACT       .pak -> repak | .utoc/.ucas -> retoc       tools/ueextract.py
       |
 (3) CONVERT       Zen -> legacy uasset/uexp, cooked -> JSON  retoc / FModel
       |
 (4) REBUILD       JSON/mesh/audio -> editor assets           Reflection / UAssetAPI
       |
 (5) LOGIC         blueprint bytecode -> kms -> C++           KismetKompiler
       |
  editable project (approximate, by construction)
```

Stages 1-3 are mechanical and can be automated end to end. Stage 4 is where the work is.
Stage 5 is where the *game* comes back, and it does not automate cleanly - see below.

---

## The two packaging worlds

Unreal has shipped content two different ways, and they need different tools. Getting this
wrong is the single most common reason people think a game is "impossible to extract."

### Legacy: `.pak`

Everything (metadata, bulk data, shaders) is inside one or more `.pak` files under
`<Game>/Content/Paks/`. Tools: **repak** (fast, handles every version), `UnrealPak.exe`
from an engine install, FModel.

You get `.uasset` + `.uexp` + `.ubulk` + `.uptnl` files that are directly readable by
UAssetAPI/UAssetGUI/KismetKompiler.

### IoStore: `.utoc` + `.ucas` (+ `.pak` for legacy bits)

UE4.25+ and every UE5 build by default. The `.pak` files present are usually small "container"
paks; the real payload is in `.utoc` (table of contents, chunk hashes, directory index) and
`.ucas` (the chunk bytes, concatenated, addressed by hash). Assets inside are in **Zen**
format, not legacy, and are *not* readable by UAssetGUI until converted.

Tools: **retoc** (`to-legacy`), ZenTools, FModel (reads them, but its exports are not
UAssetAPI-compatible).

```
retoc --aes-key 0xKEY to-legacy --version UE5_1 "<Game>/Content/Paks" "./legacy"
```

Pass the **whole Paks directory**, never a single `.utoc`: package metadata chunks live in the
sibling `global.utoc`, and a lone container converts nothing. `--filter <name substring>`
restricts the conversion; on a 40 GB game, converting everything is hours and hundreds of GB,
so filter first, widen later.

---

## Decision tree

```
Content/Paks contains .utoc/.ucas ?
├─ yes -> IoStore path
│         retoc info   (container version, encryption)
│         retoc to-legacy --version <detected>
│         .uasset/.uexp come out; proceed to stage 4
└─ no  -> legacy path
          repak info <pak>   (version, mount point, encrypted index?)
          repak unpack <pak> --output ./legacy
          .uasset/.uexp come out; proceed to stage 4
```

Both paths converge the moment you hold `.uasset` + `.uexp` pairs on disk.

---

## What "translate into a UE project" actually means

A cooked asset is a **shipping** asset. It has been stripped of everything the editor needs:
no node graphs, no material expressions, no thumbnail, no import settings, no editable
properties. `Working with Cooked Content` in Epic's own docs says it plainly: cooked assets
are read-only and cannot be opened in their editors.

So the translation is a **reconstruction**, and the plan is:

1. **Skeleton** - a `.uproject` at the detected engine version, correct plugins (XR for VR
   titles), correct module names. `tools/ueproject.py` writes this.
2. **Bulk import** - import meshes (glTF/PSK), textures (PNG/TGA), audio (WAV), fonts, and
   data (JSON/CSV), preserving the original folder paths so references resolve.
3. **Data reconstruction** - data tables, data assets, curve tables, string tables come back
   from JSON with property names and values intact. This is the highest-fidelity part of the
   whole operation and usually the part that matters most for gameplay.
4. **Materials** - rebuilt from the JSON parameter dump (parent, scalar/vector params,
   texture bindings) plus a stock master material. Visual differences are normal; matching
   the shipped look is a shading job, not an extraction job.
5. **Levels** - the `.umap` gives you actor instances, transforms, component hierarchy and
   per-actor properties. You get a blockout, not a level. Meshes are re-linked by path, so
   keeping paths identical is not cosmetic - it is the whole mechanism.
6. **Logic** - blueprint bytecode decompiled to `.kms` pseudocode, read by a human, rebuilt
   as C++ or as fresh graphs. Automating this end to end is a research project; pretending
   otherwise wastes your week.

Order matters: **paths first, assets second, references third**. An import that moves a mesh
from `/Game/Props/SM_Crate` to `/Game/Imported/SM_Crate` breaks every reference that pointed
at it, and there is no fix-up pass that recovers from that cheaply.

---

## Reference points

- Epic, *Working with Cooked Content*: cooked assets are read-only, cannot be moved or
  renamed, `.uexp`/`.ubulk` must travel with the `.uasset`.
- `repak` README: version table, `--aes-key`, mount point handling, path-traversal guard.
- `retoc` README: `to-legacy` / `to-zen`, `--filter`, `--version UE5_4`, `--aes-key`.
- Modding.wiki, *Extracting And Repacking Cooked Assets* and *ExtractingIoStore*: the
  canonical command lines these docs mirror.
