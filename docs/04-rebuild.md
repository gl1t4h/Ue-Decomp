# 04 - Rebuild the project

Goal: an editor project at the detected engine version, with the reconstructed content living
at the same `/Game/...` paths the shipped game used, opening without errors.

---

## 1. Generate the skeleton

```bash
python tools/ueproject.py new D:/Work/SomeGameProject --name SomeGame --ue 5.3
python tools/ueproject.py new D:/Work/SomeGameVR   --name SomeGameVR --ue 5.3 --vr --steamvr
python tools/ueproject.py new D:/Work/OldTitle     --name OldTitle  --ue 4.27
```

It writes:

```
SomeGame.uproject
Config/DefaultEngine.ini      maps, renderer, VR stereo settings
Config/DefaultGame.ini        project name/version, packaging basics
Config/DefaultInput.ini       (VR: motion controller defaults)
Source/SomeGame.Target.cs
Source/SomeGameEditor.Target.cs
Source/SomeGame/SomeGame.Build.cs
Source/SomeGame/SomeGame.h
Source/SomeGame/SomeGame.cpp
Content/.gitkeep
```

Version-specific bits it gets right so you do not have to: `BuildSettingsVersion` and
`EngineIncludeOrderVersion` per engine version, `EnhancedInput` only on 5.1+, `XRBase` only on
5.3+, `OpenXR`/`OpenXRHandTracking` plugin entries only where they exist.

Then open it once, let it compile the empty module, and confirm the editor starts clean.
Do this **before** importing anything: a compile failure with zero assets is trivial to
diagnose, and the same failure after a 40 GB import is not.

If you have the exact engine build installed, set `EngineAssociation` in the `.uproject` to the
GUID/build your launcher shows, or just the version string. A version mismatch between project
and engine produces asset-version warnings on every package and a cook that fails late.

---

## 2. Import order

Import in dependency order. Renderer will not resolve a reference to a package that does not
exist yet, and re-importing later does not retroactively fix what was skipped.

```
1. folder structure      create /Game/<same roots> as the original, empty
2. textures              base colour, normal, ORM/MRA, masks
3. materials             master materials you author, then instances from JSON
4. static meshes         path-preserving import
5. skeletal meshes       skeleton first, then mesh
6. animations            against the created skeleton
7. physics assets        from FModel JSON or auto-generate
8. audio                 WAV import, then attenuation/concurrency stubs
9. data tables           row struct must exist before the table
10. data assets          JSON -> asset via Reflection
11. blueprints           rebuilt as C++ (see 05), not imported
12. levels               .umap -> blockout, then actor fixups
```

Between each step, save. Unreal's reference fix-up on a partially imported project is not
something you want to repeat.

---

## 3. Preserve paths, absolutely

A cooked package records its own object path. Everything referencing it used the same string at
cook time. If `SM_Crate` lived at `/Game/Props/Crates/SM_Crate`, then:

- import it to `/Game/Props/Crates/SM_Crate`, not `/Game/Imported/SM_Crate`
- do not rename it
- do not move it after import

When an asset lands elsewhere, every reference to it resolves to nothing, and you get a level
full of placeholders. There is no global "remap all references" that recovers the intent
cheaply. `tools/uemanifest.py` prints the top-level folders so you can mirror them before
importing a single file.

---

## 4. Materials

You have: parent material path, scalar parameters, vector parameters, texture parameter
bindings, blend mode, two-sided flag, shading model. You do not have: the graph.

Practical approach that gets you 80% of the look in a day:

1. Author 4-6 master materials covering the shipped blend/shading modes actually used:
   opaque lit, masked lit, translucent lit, unlit, two-sided decal-ish, and a "vertex colour
   multiply" variant for environment kits.
2. For each exported material instance, create a `MaterialInstanceConstant` with the recorded
   parent, then set the scalar/vector/texture parameters from JSON.
3. For each *base* material, rebuild roughly: base colour texture x tint, normal map, and an
   ORM/MRA packed texture split into roughness/metallic/AO. Most shipped games use exactly
   this shape.
4. Accept the delta. Skyscrapers, hair, skin, and anything with a custom shading model will not
   match without real shading work.

Reflection can do steps 2 and 3 in bulk from FModel JSON. The master materials are yours to
write.

---

## 5. Levels

A cooked `.umap` gives you:

- actor instances with transforms, tags, folder paths and per-actor property values
- component hierarchy and, for meshes, the mesh reference path
- the level's world settings values that survived cooking
- baked lighting data (useless without the original lightmaps and settings)

It does **not** give you: BSP brushes as editable geometry, landscape layer weights as
editable layers (you get the landscape component data, which is closer), sequencer tracks,
editor-only actors, or any of the level's construction scripts.

Practically: the level comes back as a correctly-transformed set of actors with the right
meshes. If the blueprints that drove gameplay are missing, actors that were spawned at runtime
were never in the map at all - they will be absent, and that absence is a *logic* problem, not
a level problem. Expect to place gameplay actors by hand from the blueprint reconstruction.

---

## 6. Plugins and engine content

If the game used engine or plugin content, the paths are `/Engine/...` and
`/Game/Plugins/<Plugin>/...`. Two options:

- recreate those packages in the project under the same virtual paths (you can mount a
  `/Engine`-like root with a content-only plugin, or import into `/Game/Engine/...` and accept
  redirected paths), or
- rebuild the handful of engine assets actually referenced (default materials, fonts, curve
  assets) and repoint references.

For a plugin the marketplace does not carry, the practical route is: extract its cooked
content, recreate a content-only plugin of the same name, and place the assets at the same
paths so plugin-name references resolve.

---

## 7. Verify

Work through this list; each item catches a distinct class of failure.

- Editor opens with zero asset errors in the log (filter `LogLinker`, `LogUObjectGlobals`).
- `Window > Developer Tools > Asset Audit` runs clean; no "failed to load" packages.
- Open one level: actors present, transforms sane, no checkerboard meshes.
- Play in editor: the player starts, the first interactive object responds.
- `File > Project Settings > Packaging > Maps` lists your maps; a Development cook completes.
- Save/reload the project: no dangling references introduced by the editor's own fix-ups.

---

## 8. What still will not work

Be honest with yourself before sinking weeks:

- Blueprint graphs are gone. Logic lives in `.kms` text and in C++ you write.
- UMG widget trees are gone; layouts are hand-built from the exported textures and the
  widget names in the class defaults.
- Niagara and material graphs are gone.
- Anything driven by C++ game code has no source; you have reflection dumps (`jmap`,
  headers) that describe classes, properties and function signatures - enough to reimplement,
  not enough to paste back.
- Baked lighting and post-process stacks do not survive meaningfully.

The reconstruction is a faithful *skeleton* of the shipped game: correct assets, correct
paths, correct data, correct geometry, and gameplay reimplemented against decompiled logic.
