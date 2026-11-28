# 03 - Cooked assets to editor assets

You now hold `.uasset`/`.uexp` pairs. They are shipping packages: no graphs, no import
settings, and Epic's own docs are blunt that cooked assets are read-only and cannot be opened
in their editors. This stage turns them into things an editor can ingest.

Three routes, in ascending order of automation. Use all three on different asset classes.

| Route | What it handles | Fidelity |
|---|---|---|
| A. FModel export | meshes, textures, audio, raw data, bulk | High for geometry/textures, medium for materials |
| B. Reflection / JsonAsAsset | materials, data assets, data tables, physics assets | High for data, medium for materials |
| C. CAS / UEAssetToolkit | bulk JSON -> real editor assets | High for data, low for graphs |
| D. UAssetAPI / UAssetGUI | property-level read/write, bytecode | Exact, but manual |

---

## Route A - FModel

Point FModel at the game folder, let it detect the archives, set the engine version and the
`.usmap` mappings if the game ships unversioned properties.

Export settings that matter:

- **Texture format**: PNG (lossless, imports cleanly). Keep the original resolution; do not
  let FModel downscale.
- **Mesh format**: glTF for static and skeletal meshes; PSK/PSA if you are going straight into
  UE5 with UnrealPskPSA and want the skeleton plus animations in one shot.
- **Material export**: JSON, plus texture references. FModel's material JSON is parameter
  data, not a graph.
- **Audio**: WAV. `.wem`/`.bnk` need vgmstream or Wwise tooling; FModel will decode what it
  can.
- **Folder structure**: enable "keep directory structure" and set the output root so that
  `/Game/Props/SM_Crate` becomes `<out>/Game/Props/SM_Crate.*`. This is the difference between
  a rebuild that takes a weekend and one that takes a month.

FModel is also the right tool for **exploration**: find which assets matter, then extract only
those. You will not reconstruct a 200 GB game; you will reconstruct the 2 GB that carry the
gameplay.

`CUE4Parse` is the library under FModel. If you need bulk export without a GUI, drive
CUE4Parse directly (C#), or use `BlueprintToCpp`'s bulk mode.

---

## Route B - Reflection (JsonAsAsset)

An editor plugin that reads FModel JSON and creates the real asset in your project: materials
and material instances with their parameters, data tables, data assets, physics assets,
skeletal meshes, and more.

Workflow:

1. FModel exports a folder of JSON + textures + meshes.
2. Reflection is installed in the target project (`Plugins/Reflection`), plugin enabled.
3. Point it at the export folder; it maps `AssetType` to a builder (Material, DataTable,
   DataAsset, PhysicalMaterial, StringTable, ...).
4. Assets land at the same `/Game/...` path the JSON describes - which is exactly why you kept
   the paths in stage 3.

Where it stops: material *graphs*. Reflection reconstructs parameters and texture bindings
against a master material, not the original node network. Plan to author a small set of
master materials and let instances ride on them.

Supported range: 4.26 - 4.27.2 and all of UE5 (project's own compatibility table is
authoritative; check before you commit to a version).

---

## Route C - CAS (Cooked Asset Serializer) + UEAssetToolkit

`UEAssetToolkitGenerator` (`cas`) converts cooked packages to a JSON dialect that
`UEAssetToolkit`, an editor plugin, turns back into assets inside the engine. Confirmed
4.25 - 4.27. Best for bulk data-heavy content: data tables, curve tables, blueprint *default*
values, struct defaults.

```bash
# generator: cooked tree -> JSON
cas "D:/Work/SomeGame/legacy" "D:/Work/SomeGame/json"

# in the editor: UEAssetToolkit reads json/ and builds assets
```

Use it when you have thousands of data-only assets and FModel's JSON is not enough.

---

## Route D - UAssetAPI / UAssetGUI

Low-level, exact. Read/write from ~4.13 to 5.7, 100+ property types, JSON round-trip that
preserves binary equality, and raw Kismet bytecode access.

```bash
# inspect
UAssetGUI.exe tojson SM_Crate.uasset crate.json 5.3
# edit the JSON, write it back
UAssetGUI.exe fromjson crate.json SM_Crate.uasset
```

Use it to: verify a package parses, patch a single property, read a data table's rows,
diff two versions of an asset, or hand-carve an asset the plugins cannot build. Do not use it
to bulk-convert a whole game - that is FModel's job and it will be faster.

Mappings: if the game is unversioned (common in UE5), you need a `.usmap` for both UAssetGUI
and KismetKompiler, or property names come out as `None`/garbage. See
[05-blueprints.md](05-blueprints.md).

---

## Asset classes and the right route

| Class | Route | Notes |
|---|---|---|
| Static mesh | A (glTF) | LODs come across; collision is often rebuilt from simple collision exports |
| Skeletal mesh + skeleton | A (glTF or PSK) | Keep the skeleton asset; animations reference it by path |
| Animation sequence / montage | A | glTF anim or PSA; montage sections need manual rebuild |
| Texture2D | A (PNG) | Compression settings and sampler are lost - re-set on import |
| Material / MaterialInstance | B | Parameters yes, graph no |
| DataTable | B or C (JSON/CSV) | Row struct must exist first; highest fidelity class |
| DataAsset / PrimaryDataAsset | B | Properties survive as JSON values |
| Blueprint | D + stage 5 | Bytecode only; see 05 |
| Widget blueprint (UMG) | D + manual | No designer tree in cooked data; rebuild layouts |
| Level (.umap) | A + manual | Actor instances and transforms; no editor-only data |
| Sound wave / cue | A | `.wem` decode; attenuation/concurrency are assets of their own |
| Font | A | `.ufont` needs conversion to TTF/OTF or re-import |
| String table / locres | B or locres editor | `UnrealLocres` for `.locres` |
| Video (`.bk2`, `.mp4`) | manual | Re-encode to a supported codec for the editor |

---

## Geometry: the practical setting

For a rebuild aimed at "playable again," export **static meshes as glTF with materials
inlined as texture references**, import with "Generate Lightmap UVs" off if the source had
them, and "Auto Generate Collision" on for props. For anything the player walks on, keep the
exported simple collision (FModel exposes convex hulls) rather than auto-generating - auto
collision on a game mesh is how you get players falling through floors.

Skeletal meshes: import the skeleton first if you have it, then the mesh, then animations
against that skeleton. Path names must match the references inside the animation assets, which
is again the path-preservation rule.
