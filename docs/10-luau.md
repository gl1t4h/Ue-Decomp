# 10 - Games with a Luau script layer

Some shipped Unreal games do not put their gameplay in Blueprints. A set of assets carry
`ObjectPrefab` and `LuauScript` in their name map, and the behaviour lives in a **Luau** script
layer. If you meet those assets, three things follow: a blueprint decompiler is the wrong tool,
there is no `.usmap` problem to solve, and the code you want is already plain text inside the
container.

This page is the measured description of that situation, not a theory of it.

---

## Symptom: `No ClassExport`

`kismet-analyzer` prints this for every such asset, and `gen-cfg` writes an empty graph or a
148-byte `.dot`. Dumping mappings does not help - the failure is not missing schema.

The prefab's `.uexp` holds a Luau **type stub** rather than bytecode:

```
local OnPress: () -> ()
local OnPressServer: () -> ()
local OnPressNameServer: (name: String) -> ()
local OnCooldownFinishedServer: () -> ()
local Enable: () -> ()
local Disable: () -> ()
```

The package has no class export and no compiled function bodies, so there is nothing to
decompile. `GetClassExport()` returning null is the honest answer.

Measured on one UE 5.1 VR title: of 326 packages matching a blueprint marker, 172 decoded,
90 were class-only, and **64 printed `No ClassExport`** - all of them `Content/Prefabs/**`.

---

## The scripts ship as source

Where the layer is Luau, the `.luau` files sit in the container as ordinary text.
`retoc unpack` writes them straight out; no parsing, no mapping file, no AES key:

```bash
retoc unpack "<Game>/Content/Paks" D:/Work/SomeGame/loose
find D:/Work/SomeGame/loose -iname "*.luau" | head
```

Measured inventory on that title:

| | |
|---|---|
| files | 162 |
| bytes | 336,005 |
| unique contents | **39** (every level keeps its own copy of the same script) |
| with `.lua` type files included | 182 files, 41 unique (adds `_types.d.lua` and friends) |
| largest | `gamemode.luau` 17,959 B, `halfcourtGamemode.luau` 9,214 B |
| locations | `Content/Scripts/**`, `Content/LevelDefinitions/<level>_a2level/Scripts/**`, plus `liveScripts/` |

Dedupe is worth doing: 162 files are 39 scripts, and reading 39 is a day's work instead of a
week's.

---

## Anatomy of a script

```lua
-- External Definitions, Please do not touch
-- =================================
function Invoke_OnPressEvent(): () end
props = {
	team = 0
}
-- =================================

function Delegate_OnPress()
    Invoke_OnPressEvent()
end
```

That is one complete script. Read the three parts this way:

- **`Invoke_*` declarations** - the event surface the engine side calls. Generated, marked
  "do not touch". This is your map of what the C++/UFUNCTION side expects.
- **`props`** - tunables the level designer edits. These are the shipped defaults; take them as
  the spec when you rebuild the class.
- **`Delegate_*` handlers** - the actual script logic, usually a few lines forwarding into an
  `Invoke_`. In the title measured here, that is all most scripts do, which means the real
  behaviour is still on the native side.

So the scripting layer is glue and tuning, not the game. It tells you the interface and the
numbers; it does not replace the missing C++.

---

## Dumping and indexing: `tools/uescripts.py`

```bash
# what is there, writes nothing
python tools/uescripts.py plan D:/Work/SomeGame/loose

# copy one readable file per unique script, build the prefab table
python tools/uescripts.py run D:/Work/SomeGame/loose --out D:/Work/SomeGame/luau

# prefabs live in a separate legacy extraction
python tools/uescripts.py run D:/Work/SomeGame/loose --out D:/Work/SomeGame/luau \
    --assets D:/Work/SomeGame/legacy
```

It produces:

| Output | Contents |
|---|---|
| `scripts/` | one copy per unique script, original folder layout kept |
| `luau-links.json` | per prefab: stub functions, matched script, how it was matched, `hint_script` + `hint_coverage` |
| `LUAU.md` | the same as readable tables |

It prints both prefab counts, so the output can be quoted directly against this page: `149
package(s) ... (93 under Content/Prefabs/)`. The script count still includes `.lua` type
declarations (182 files / 41 unique on this title) while the `.luau`-only hand count is 162 / 39;
the tool prints what it indexed rather than silently filtering it out.

Level data is found automatically by looking for a `LevelDefinitions/` folder under the tree.
Point it somewhere explicit when the definitions live outside the unpacked folders:

```bash
python tools/uescripts.py run D:/Work/SomeGame/loose --out D:/Work/SomeGame/luau \
    --leveldefs D:/Work/SomeGame/loose/A2/Content/LevelDefinitions
```

---

## The prefab -> script link, in precedence order

The tool asserts two kinds of link, in this order:

1. **Level definitions** - the authoritative wiring. A level definition stores each placed object
   as `{type: ObjectPrefab, value: {prefabType, components}}`, and each component names the script
   that object runs:

   ```json
   "components": {
     "goal.luau": { "script": "goal.luau", "props": { "Team": { "key": "team", "_value": 1 } } }
   }
   ```

   That gives prefab type -> script directly, including the `props` the level overrides. Names are
   normalised, so `PrimitiveCubePurple` and `Primitive_Cube_Purple` match.
2. **Filename** - `BallSpawner.uasset` -> `ballSpawner.luau`, when the level data has nothing.

Some prefabs are generic carriers rather than one-script objects: `Cube` appears 61 times running
four different scripts. Those are reported as `level definitions (multi-script prefab)` with the
full script list, never collapsed to one guess.

The tempting alternative is scoring a prefab's stub names against a script's `Invoke_*`
declarations. Do not trust it. In the measured title there is a shared `gamemode.luau` holding
87 `Invoke_*` lines, and it scored a perfect 1.0 against prefabs it has nothing to do with, such
as `Trap_Fan` and `ForceFieldC`. A direct check settled it: `Invoke_OnPressEvent` appears twice in
`basicButton.luau` and **zero** times in `gamemode.luau`.

The tool therefore records that number as `hint_coverage` and never as a link. Treat it as "look
here first", nothing more.

Measured result for the 93 prefabs under `Content/Prefabs/`:

| Outcome | Count | Meaning |
|---|---|---|
| linked by filename | 8 | script named like the prefab |
| linked by level data | 9 | placed with an explicit script component |
| **native-only** | 41 | placed 12-46 times each with **no script component** - behaviour is native, there is no Luau to find |
| unknown | 35 | never placed in the 33 shipped level files, so nothing records their wiring |

So 17 links recovered, and the previous "85 unknown" collapses into 41 that provably have no
script and 35 that the shipped data simply does not place. `native-only` is a real answer, not a
gap - `SmallBoostPickup` is placed 46 times with no script attached.

---

## What this layer changes about a rebuild

1. Your logic reference is source, not bytecode - no `.kms`, no CFG reading.
2. The `Invoke_*` list is a free interface spec for the native classes you must write.
3. `props` gives you the shipped defaults directly.
4. Nothing here restores the C++ side, the Blueprint graphs, materials or levels. See
   `docs/04-rebuild.md` and `docs/09-content.md` for those.

If the game has both Blueprints and Luau, do the Blueprints with `docs/05-blueprints.md` and the
scripted prefabs with this page. They are separate populations of assets, not one pipeline.
