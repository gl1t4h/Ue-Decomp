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

Counts it prints are marker/path based and will not match a hand count exactly. On the title
measured above it reports 182 files / 41 unique (because it indexes `.lua` type declarations too)
and 149 prefab packages (any package whose name map mentions the markers, including assets that
merely reference a prefab). The narrower hand count - 162 `.luau` files, 93 assets under
`Content/Prefabs/` - is the one to use when quoting inventory.

---

## The prefab -> script link, and why it is deliberately narrow

Filename matching is the only link the tool asserts: `BallSpawner.uasset` ->
`ballSpawner.luau`. Everything else is reported as not established.

The tempting alternative is scoring a prefab's stub names against a script's `Invoke_*`
declarations. Do not trust it. In the measured title there is a shared `gamemode.luau` holding
87 `Invoke_*` lines, and it scored a perfect 1.0 against prefabs it has nothing to do with, such
as `Trap_Fan` and `ForceFieldC`. A direct check settled it: `Invoke_OnPressEvent` appears twice in
`basicButton.luau` and **zero** times in `gamemode.luau`.

The tool therefore records that number as `hint_coverage` and never as a link. Treat it as "look
here first", nothing more.

Measured result: **8 of 93** prefabs under `Content/Prefabs/` linked by filename (8 of the 149
tree-wide marker matches), 85 left unknown. That is the honest number. The rest are wired from
C++ or from level data, and the stub names alone cannot decide it.

---

## What this layer changes about a rebuild

1. Your logic reference is source, not bytecode - no `.kms`, no CFG reading.
2. The `Invoke_*` list is a free interface spec for the native classes you must write.
3. `props` gives you the shipped defaults directly.
4. Nothing here restores the C++ side, the Blueprint graphs, materials or levels. See
   `docs/04-rebuild.md` and `docs/09-content.md` for those.

If the game has both Blueprints and Luau, do the Blueprints with `docs/05-blueprints.md` and the
scripted prefabs with this page. They are separate populations of assets, not one pipeline.
