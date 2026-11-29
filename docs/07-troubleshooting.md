# 07 - Troubleshooting

Symptom -> cause -> fix. Sorted by the stage you are actually stuck in.

---

## Identification

| Symptom | Cause | Fix |
|---|---|---|
| `ueinfo.py` finds no build string | Exe is packed/obfuscated, or it is a launcher stub | It falls back to a UTF-16 `Unreal Engine x.y` banner, then the IoStore `TocVersion`; confirm with a retoc version sweep |
| Pak version 11 but the game is not 5.4 | Pak versions mark container features, not engine releases; 4.27 through 5.x all write 11 | Ignore it as a version; use the `TocVersion` line or the build string |
| `setup_tools.ps1` fails with `Split-Path : ... empty string` | Old script evaluated `$PSScriptRoot` in the param default | Pull the current script; it resolves the path in the body |
| `repak info` says encrypted, no key | AES-encrypted index | Get the key; `--aes-key 0x...` |
| `retoc info` fails with a header error | Not an IoStore container, or encrypted | Check for `.utoc` siblings; try the key |

---

## Extraction

| Symptom | Cause | Fix |
|---|---|---|
| `error: unexpected argument '--input' found` | retoc 0.1.x takes `<INPUT> <OUTPUT>` positionally | Drop the flags: `retoc to-legacy --version UE5_1 "<Paks>" "<out>"` |
| `Extracted 0 (N failed)` on every asset | Wrong `--version`, or a single `.utoc` instead of the Paks directory | Pass the directory; sweep `--version` from 5.0 to 5.7 until one converts |
| Conversion works but the project opens with broken properties | `--version` was close enough to parse, wrong enough to mistag | Re-run with the engine version the editor actually is; compare a converted `.uasset` against FModel's export |
| `retoc to-legacy` ends with `does not contain FIoChunkId ... ScriptObjects` | The script-object container was not in the input set | Pass the whole Paks folder, or drop `--no-script-objects` if you added it |
|---|---|---|
| `repak: command not found` | Not on PATH, not in `tools/bin` | `scripts/setup_tools.ps1`, or `--bin <dir>` |
| Unpacked tiny files, assets missing | Split across pakchunks | Unpack every `.pak`, later chunks override |
| `repak` refuses entries as traversal | Pak writes `../` | Expected guard; those entries are not legitimate |
| Output is `SomeGame/Content/...` not `Content/...` | Mount point not stripped | `--strip-prefix`, or just work with the tree as-is |
| `to-legacy` produces assets that fail to parse | Wrong `--version` | Re-run with the version from `ueinfo.py` |
| `to-legacy` runs for hours | No `--filter` | Filter to `/Game` subtrees; skip shaders |
| `.uexp` files with no `.uasset` | Version mismatch during conversion | Re-convert that subtree with the correct version |
| Disk fills | Shaders + bulk | `--no-shaders`, filter, and expect 3-10x the pak size |

---

## Reading assets

| Symptom | Cause | Fix |
|---|---|---|
| UAssetGUI shows `None` for every property | Unversioned package, no mappings | Load a matching `.usmap` |
| `Failed to load package` in UAssetGUI | Wrong engine version, or Zen format | Convert with `retoc to-legacy` first |
| Texture exports black | Virtual texture or BC7 with alpha the exporter mishandled | Try TGA export; check the source mip |
| Mesh exports with no materials | Material path broken by folder strip | Export with path preservation on |
| `.wem` will not play | Wwise audio | vgmstream / Wwise tooling, then WAV |
| `.bk2` video | Bink | Re-encode with RAD tools or transcode to MP4 for the editor |

---

## Editor / import

| Symptom | Cause | Fix |
|---|---|---|
| Imported mesh has no collision, player falls through | Cooked simple collision not exported | Export convex hulls; or build collision manually for walkable surfaces |
| Every reference is broken after import | Paths not preserved | Re-import at the exact original paths; there is no cheap fix-up |
| Materials render pink | Missing parent material | Create the parent first, then instances |
| Skeletal mesh imports but animations refuse | Skeleton asset missing or mismatched | Import the skeleton, then the mesh, then animations |
| Editor warns about asset version on load | Project engine version != asset version | Use the exact engine version; do not upgrade the project mid-rebuild |
| Level opens empty | Filtered extraction missed the `.umap` | Extract `/Game/Maps` (or wherever the level lives) |
| Widget blueprints are blank | UMG designer tree is editor-only | Rebuild from widget names in class defaults + exported textures |
| Blueprint class missing from level | It was spawned at runtime | Not in the map; rebuild the logic (doc 05) and spawn it |

---

## VR

| Symptom | Cause | Fix |
|---|---|---|
| Headset shows nothing, monitor fine | XR runtime not initialised | OpenXR plugin enabled, runtime installed, `-OpenXR` if needed |
| Head is at the floor | Tracking origin `Eye` vs `Floor` | World Settings > VR > Tracking Origin |
| Hands do not movedraw | Motion controller components missing | Recreate `UMotionControllerComponent` with the right `MotionSource` |
| Haptics do nothing | Missing haptic effect asset, or wrong component | Verify asset import; `PlayHapticEffect` on the motion controller |
| Motion sickness in testers | Missing comfort vignette / turn mode changed | Match the shipped settings |
| GPU bound at 45 fps | Dynamic lighting, no LODs, overdraw | LOD bias, forward shading, cut translucents |

---

## Tool building

| Symptom | Cause | Fix |
|---|---|---|
| KismetKompiler `Unsupported instruction` | Very new bytecode or plugin-added node | `kismet-analyzer` CFG dump, read manually |
| KismetKompiler needs `global.utoc` | IoStore game without loose uassets | `--global "<Paks>/global.utoc"` |
| Reflection skips a material | Unsupported asset type | Fall back to UAssetAPI or hand-author |
| `cas` output rejected by UEAssetToolkit | Version outside 4.25-4.27 | Use Reflection for UE5 |
| `.usmap: Unknown file version 4` | `jmap` writes v4; older UAssetAPI tops out at v1 | Use `kismet-analyzer` (reads v4) or FModel; patching the byte gives `EndOfStreamException` |
| `.usmap: File signature mismatch` | A `.jmap` or a raw chunk was passed as mappings | Pass the `.usmap` file (magic `C4 30`) |
| `kismet-analyzer` writes a 148-byte `.dot` | No mappings supplied | Dump with `jmap --pid`, pass `-m file.usmap` |
| `jmap_dumper` reports 0 objects | Attached before the object array exists | Wait for the game to get past the splash, then attach |
| `.uproject` will not open | EngineAssociation points at missing build | Set the version string your launcher has |
| Compile error in generated module | Engine version older than 5.x with 5.x target rules | Regenerate with the right `--ue` |

---

## When nothing makes sense

Reset to first principles, in this order. Ninety percent of "impossible" cases are step 1 or 2.

1. Open the extracted `legacy/` tree in UAssetGUI, one known-good asset. Does it parse?
2. Open the generated project with **zero** imported assets. Does it compile and launch?
3. Import exactly one texture and one mesh at their original paths. Do they appear?
4. Extract and open one level. Do actors appear with the right transforms?

Whatever step fails first is the failing layer. Everything above it is speculation.
