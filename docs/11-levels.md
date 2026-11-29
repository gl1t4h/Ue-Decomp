# 11 - Level definitions: placement and wiring

A cooked `.umap` gives you baked geometry and an actor list, which is not enough to rebuild a
level. When a game ships its levels as **JSON definitions** next to the packaged assets, you get
something much better: every placed object with its transform, its overridden properties, which
script it runs, and which other objects its events are wired to.

This page is the measured description of that data and the tool that dumps it.

---

## Where it lives

Look for a `LevelDefinitions/` folder in the unpacked tree:

```
A2/Content/LevelDefinitions/
    arena_halfcourt_a2level/level.json      <- one shipped level
    arena_halfcourt_a2level/Scripts/*.luau  <- that level's scripts (docs/10-luau.md)
    arena_big.json                          <- older, root-level definitions
    Demo/ Presets/ History/ UnitTests/      <- editor and test content
```

Files under `Scripts/` and `*.vscode/settings.json` are editor config, not level data.

---

## The data shapes

Each placed object:

```json
{ "type": "ObjectPrefab",
  "value": {
    "prefabType": "GoalC",
    "name": "Goal B",
    "position": [2000, 500, 600],
    "rotation": [0, -180, 0],
    "scale": 1,
    "serverOnly": false,
    "idx": "00000000-4395-CB16-300A-A79240E72066",
    "components": {
      "goal.luau": {
        "Script": "goal.luau",
        "props": { "Team": { "Key": "team", "_value": 2 } }
      }
    },
    "serverData": { "default__isEnabled": true, "default__goalShape": 3 },
    "outgoingConnections": {
      "physicalComponent": {
        "00000000-477A-E331-683A-629FC0D2142A": {
          "gamemode.luau": { "OnBallHitsStartTrigger": "OnTwoWayOverlapByDisc" }
        }
      }
    },
    "references": {
      "00000000-44FC-AB8B-2E3F-9D814BFDF115": { "Name": "primaryScoreboard", "_type": "score" }
    }
  } }
```

Read it as four separate things:

| Field | Means |
|---|---|
| `position` / `rotation` / `scale` | transform, in Unreal units (cm) and degrees |
| `components[<script>].props` | the designer's overrides for that script's `props` table |
| `serverData.default__*` | prefab-level property overrides applied on the server |
| `outgoingConnections` | event wiring: `component -> target idx -> script -> {event: handler}` |
| `references` | a name registry for ids, so a target reads as `primaryScoreboard` rather than a GUID |

**Casing is not consistent.** Newer files write `"Script"` and `"Key"`; older ones write
`"script"` and `"key"`. A reader that only handles one casing silently loses every script name in
half the levels - that bug produced an empty script column for all six shipped levels before it
was caught. `uelevels.py` reads keys case-insensitively.

---

## Dumping it: `tools/uelevels.py`

```bash
# what is there - writes nothing
python tools/uelevels.py plan D:/Work/SomeGame/loose

# write per-level pages, an index, and two CSVs
python tools/uelevels.py run D:/Work/SomeGame/loose --out D:/Work/SomeGame/levels

# only the shipped levels, skip editor/test data
python tools/uelevels.py run D:/Work/SomeGame/loose --out D:/Work/SomeGame/levels --only shipped
```

The level folder is auto-detected (a `LevelDefinitions/`, `Levels/` or `LevelDefs/` directory, or
a folder that contains `level.json`). Pass `--leveldefs` when it is somewhere unusual.

### Output

| File | Contents |
|---|---|
| `<level>.md` | prefab counts, then the placement table, then the event-wiring table |
| `placed-objects.csv` | `level, category, prefab, name, position, rotation, scale, scripts, server_only, overrides` |
| `links.csv` | `level, source, source_prefab, component, event, script, target, target_prefab, handler` |
| `INDEX.md` | every level with object and link counts and its top prefab types |

A row of each, from the title measured below:

```
BasicButton | Load Goal A | (1900.0, -8500.0, 300.0) | (0.0, 0.0, 0.0) | 1
            | buttonDebug.luau | | size=6.0; textColor=...

Load Goal A --buttonDebug.luau.OnLoadGoalA--> Goal A (GoalC) goal.luau:OnButtonPress
```

### Measured output

On the VR title used for these notes: 972 placed objects across 30 level files (178 in the six
shipped `*_a2level` levels, 439 legacy root definitions, 355 editor/test), **2,177 event links**,
261 objects carrying a script component, 694 carrying overrides. Targets resolve to a name and
prefab type for 1,967 of 2,177 links (90%); the rest point at ids that appear in no `references`
table, so they keep their GUID.

---

## Using it for a rebuild

1. **Placement.** Work level by level, shipped first. Position/rotation/scale come straight from
   the JSON, so the blockout stops being guesswork - place the prefab, apply the transform,
   set the overrides.
2. **Overrides are the spec.** `props` and `default__*` are what the shipped level actually ran
   with. Put them in the class defaults or set them per instance; do not invent values.
3. **Wiring is the behaviour graph.** `event -> handler` rows tell you what has to call what:
   the gamemode poking the scoreboard, a button firing a goal's `OnButtonPress`, a trigger
   calling the gamemode's overlap handler. That is the reconstruction order for Blueprints/C++.
4. **Category matters.** `editor/test` content (`Debug/`, `Demo/`, `Presets/`, `History/`,
   `UnitTests/`) is not a shipped level, and `legacy level` files are older formats that may
   disagree with the shipped one. Rebuild shipped levels; keep the others as reference.

### What this does not give you

- **It is not verified against the engine.** Transforms are the designer's values; whether the
  prefab's origin and scale line up 1:1 when placed in an editor level was not checked here
  (no matching engine install). Treat the first level as a calibration step.
- **Geometry is not here.** Walls, floors and props that are baked into the `.umap` are absent;
  these are the *placeable objects*, not the level mesh.
- **Wiring is event links, not asset references.** It says a button calls a goal handler; it does
  not contain the handler's code. Pair it with `docs/10-luau.md` (scripts) and
  `docs/05-blueprints.md` (bytecode) for the bodies.
- **Unnamed objects** show their GUID. Keep it: it is the key that links rows across tables.
