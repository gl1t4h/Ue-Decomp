# Ue-Decomp

Tooling and a written procedure for turning a **packaged** Unreal Engine game (flat PC or VR)
into a **project you can open in the Unreal editor**: cooked assets extracted to legacy
`.uasset`/`.uexp`, an inventory you can plan a rebuild against, a generated `.uproject`
skeleton, and decompiled blueprint bytecode you read while you rebuild.

**Never done this before?** Read [intruc-for-dummies.md](intruc-for-dummies.md) instead of this
file. It is the same procedure written for someone who has never opened Unreal, five commands
long, with the failure table at the bottom.

No game content lives in this repository. Everything extracted stays on your disk and out of
git, by policy and by `.gitignore` - see [docs/08-scope.md](docs/08-scope.md).

---

## What this gives you, honestly

| You get | You do not get |
|---|---|
| Engine version, packaging format, XR stack of the target | The original `.uproject` or source |
| Every cooked asset out of the `.pak` / `.utoc` containers | Editable assets - cooked packages are read-only |
| Meshes as glTF/PSK, textures as PNG, audio as WAV, data as JSON | Original material graphs, Niagara graphs, anim BPs |
| Those exports staged into a real project, with an import script | Cooked `.uasset` files opening as editable assets - they never will |
| Blueprint logic as readable pseudocode (`.kms`), and instruction-level CFGs with mappings | Blueprints that reopen as node graphs |
| A compiling UE project skeleton at the right engine version | C++ classes as they were written (only as reflection dumps) |
| A file/extension/size inventory to scope the rebuild | A one-click "decompile to project" button |

A cooked level contains baked geometry and actor instances, not editor data. You reconstruct:
the level is a blockout plus actors, the Blueprints become C++ (or hand-rebuilt graphs), and
materials are rebuilt from the texture set and the JSON parameter dump. That is the honest
ceiling of the technique, and this repo is built around reaching it fast rather than pretending
past it.

---

## Quickstart

```bash
# 0. one-time: fetch the container tools into tools/bin
powershell -ExecutionPolicy Bypass -File scripts/setup_tools.ps1

# 1. what is this game?
python tools/ueinfo.py "D:/Games/SomeGame"

# 2. plan the extraction (prints exact commands, touches nothing)
python tools/ueextract.py plan "D:/Games/SomeGame" --out D:/Work/SomeGame

# 3. run it (.pak -> repak, IoStore .utoc/.ucas -> retoc to-legacy)
python tools/ueextract.py run  "D:/Games/SomeGame" --out D:/Work/SomeGame

# 4. inventory what came out, to scope the rebuild
python tools/uemanifest.py scan D:/Work/SomeGame/legacy --csv inventory.csv

# 5. generate the editor project at the detected engine version
python tools/ueproject.py new D:/Work/SomeGameProject --name SomeGame --ue 5.3 --vr

# 6. stage exported content into it, then run the generated import script in the editor
python tools/uecontent.py stage D:/Work/SomeGame/FModelOutput --project D:/Work/SomeGameProject
```

Then follow [docs/04-rebuild.md](docs/04-rebuild.md) for the import order and
[docs/05-blueprints.md](docs/05-blueprints.md) for the blueprint side.

---

## Tools

| Tool | What it does | Needs |
|---|---|---|
| `tools/ueinfo.py` | Scans the game dir: engine version from the shipping binary build string, `.pak` footer (version, index offset/size, encryption flag), presence of IoStore, XR plugin tokens. Prints the extraction command it recommends. | Python 3.9+, stdlib |
| `tools/ueextract.py` | Resolves `Content/Paks`, decides legacy vs IoStore, builds and runs `repak` / `retoc` with the right flags. `plan` never writes, `run` executes. | repak, retoc |
| `tools/uemanifest.py` | Walks an extracted tree, groups by extension and folder, totals bytes, flags anomalies, emits JSON/CSV. | Python 3.9+, stdlib |
| `tools/ueproject.py` | Emits a `.uproject` + `Config/` + `Source/` skeleton at a chosen engine version, with VR plugins and modules wired when asked. | Python 3.9+, stdlib |
| `tools/uelevels.py` | Dumps placed objects from level definition JSON: prefab type, transform, prop overrides, script, plus the `outgoingConnections` event wiring, as per-level Markdown pages and two CSVs. | Python 3.9+, stdlib |
| `tools/uescripts.py` | Finds the game's Luau `.luau`/`.lua` files in an unpacked tree, dedupes them by hash into one readable copy per script, and rebuilds the prefab -> script table from `ObjectPrefab`/`LuauScript` assets. | Python 3.9+, stdlib |
| `tools/uecontent.py` | Stages FModel exports (glTF/PNG/WAV) into `<project>/Content/`, writes an import manifest and a generated editor Python script, and refuses cooked `.uasset` files that would only break the project. | Python 3.9+, stdlib |
| `scripts/setup_tools.ps1` | Downloads the latest `repak`, `retoc` and `jmap` Windows releases into `tools/bin`. | PowerShell 5.1+ |

All Python tools are stdlib-only, read-only unless told to write, and never touch the network.

---

## Docs

| Doc | Contents |
|---|---|
| [intruc-for-dummies.md](intruc-for-dummies.md) | Plain-language walkthrough: the five commands, what the output means, what goes wrong |
| [00-pipeline.md](docs/00-pipeline.md) | The whole flow, the two packaging worlds, the decision tree |
| [01-identify.md](docs/01-identify.md) | Engine version, encryption, IoStore vs legacy, VR detection |
| [02-extract.md](docs/02-extract.md) | repak, retoc, UnrealPak, FModel, AES keys, pakchunks, shaders |
| [03-assets.md](docs/03-assets.md) | Cooked -> editor: JSON export, meshes, textures, audio, data tables |
| [04-rebuild.md](docs/04-rebuild.md) | Project skeleton, import order, materials, levels, references |
| [05-blueprints.md](docs/05-blueprints.md) | Kismet bytecode, KismetKompiler, usmap, rebuilding logic as C++ |
| [06-vr.md](docs/06-vr.md) | VR-specific: XR plugins, input, stereo, tracking, perf |
| [07-troubleshooting.md](docs/07-troubleshooting.md) | Symptom -> cause -> fix table |
| [08-scope.md](docs/08-scope.md) | What may and may not be committed; the legal shape of this work |
| [09-content.md](docs/09-content.md) | Cooked -> project content: why a `.usmap` is mandatory, FModel export settings, staging and the editor import script |
| [10-luau.md](docs/10-luau.md) | Games whose gameplay is a Luau script layer: the `ObjectPrefab`/`LuauScript` assets, where the plain-text scripts live, and how to dump and index them |
| [11-levels.md](docs/11-levels.md) | Level definition JSON: placed objects with transforms and overrides, and the event wiring between them - the placement data a rebuild needs |

---

## External tools this procedure relies on

None of these are bundled here. Install what your target needs.

| Tool | Role | Source |
|---|---|---|
| repak | `.pak` extract/repack, all versions | github.com/trumank/repak |
| retoc | IoStore `.utoc`/`.ucas` <-> legacy `.uasset`, Zen convert | github.com/trumank/retoc |
| jmap | Dumps the `.usmap` mappings from a running game - required by every UE5 asset tool | github.com/trumank/jmap |
| FModel | GUI browser + bulk export of cooked assets | fmodel.app |
| CUE4Parse | The parser behind FModel (C# API) | github.com/FabianFG/CUE4Parse |
| UAssetGUI / UAssetAPI | Low-level `.uasset` read/write + JSON | github.com/atenfyr |
| KismetKompiler | Cooked blueprint bytecode -> `.kms` pseudocode | github.com/tge-was-taken/KismetKompiler |
| kismet-analyzer | Bytecode analysis / mutation | github.com/trumank/kismet-analyzer |
| Reflection (JsonAsAsset) | Imports FModel JSON straight into the editor | github.com/JsonAsAsset/Reflection |
| UEAssetToolkit + CAS | Bulk cooked -> editor asset reconstruction | github.com/Archengius |
| UnrealPskPSA | PSK/PSA import for UE5 | github.com/halfuwu |
| Suzie | Generates UHT + content from a jmap dump | github.com/trumank |
| UE4SS | Runtime reflection dump: `jmap`, header dump, live object walk | github.com/UE4SS-RE/RE-UE4SS |

---

## Requirements

- Windows 10/11 for the tooling path (retoc/repak ship win64 builds; source builds work elsewhere).
- Python 3.9+ (3.14 verified).
- The same **major.minor** engine version you detected, installed, if you intend to open or
  cook the reconstructed project. A 5.3 game wants 5.3; 4.27 wants 4.27.

---

## Legal shape

Reverse engineering a game you own for interoperability, preservation, study or modding is
normal practice in this scene and is what this repo supports. Redistributing the extracted
content is not. Keep extracted assets local, keep this repo code-and-docs only, and read
[docs/08-scope.md](docs/08-scope.md) before you push anything.
