# 05 - Blueprints: from bytecode to something you can read

Cooked blueprints are not graphs. They are serialized Kismet bytecode attached to a generated
class, plus the class's property defaults. What survives:

- the class hierarchy and its properties (names, types, defaults)
- every function's bytecode, including the compiled event graph and any function graphs
- function signatures and flags
- references to other assets by path

What is gone: node positions, comments, macros as graphs (they are inlined at compile time),
and any purely-editor construct.

---

## Tools

| Tool | What it does | Input |
|---|---|---|
| KismetKompiler | bytecode -> `.kms` C-like pseudocode, and the reverse | `.uasset`, optional `.usmap`, optional `global.utoc` |
| kismet-analyzer | bytecode analysis, patching, CFG dumping | `.uasset` |
| BlueprintToCpp | bulk export of blueprints to C++-ish text, built into FModel | `.uasset` / archive |
| UAssetGUI (kismet view) | instruction-level graph view | `.uasset` |
| UE4SS + jmap | runtime reflection: class names, properties, function signatures | live game |

### KismetKompiler

```bash
# unversioned UE5 game: mappings are mandatory or everything is "None"
KismetKompiler decompile -i BP_PlayerCharacter.uasset -o BP_PlayerCharacter.kms \
    --usmap Mappings.usmap --version 5.3

# IoStore game with no loose uassets: point at the global container
KismetKompiler decompile -i BP_Door.uasset -o BP_Door.kms \
    --global "D:/Games/SomeGame/Content/Paks/global.utoc" --version 5.3
```

Output is C-like pseudocode with real property names, real function calls, and control flow
recovered from jumps. It is readable, not compilable back into the same graph.

Verified against a UE 5.1 IoStore title (KismetKompiler 0.4.0-alpha, retoc `to-legacy` output):

| Behaviour | Consequence |
|---|---|
| No `--usmap` on an unversioned UE5 game | The run still exits 0, logs `Verification succeeded`, and writes a `.kms` - but it contains imports only: class stubs, component names, referenced library calls. No event graphs. A clean exit is not evidence of recovered logic. |
| `--global` passed with legacy `.uasset` input | `UAssetAPI.IO.ZenAsset` throws `InvalidOperationException: Operation is not valid due to the current state of the object`. Drop the flag; it is only for feeding Zen packages straight out of a `.utoc`. |
| `sdk` subcommand | Unimplemented in 0.4.0-alpha, exits with `System.NotImplementedException`. |
| Output encoding | `.kms` is UTF-16LE with BOM. Editors open it fine; `grep`/`head` on it do not. |
| `kismet-analyzer gen-cfg` on the same files | Writes `No ClassExport` into `<asset>.txt` and an empty 148-byte `.dot` graph. Its `to-json` still exits 0, but every export is typed `RawExport` instead of `UClassExport`/`UFunctionExport` - the analyzer's `asset.GetClassExport()` therefore returns null. Same mappings dependency as KismetKompiler, so this path is not a mappings-free fallback on UE5. |
| `kismet-analyzer gen-cfg-tree` | Also requires Graphviz `dot` on `PATH`; without it the run dies in `WriteDotViewer` with `Win32Exception (2)`. |
| `kismet-analyzer` fed a raw Zen package | `FormatException: File signature mismatch` - it wants legacy `.uasset` (the retoc output), not the container chunk. |

So: mappings first, decompile second. Without a `.usmap` you get a class map, not code.

### .usmap

A mappings file records the property names and types for a versioned game. Without it, cooked
UE5 packages have no name table and every property reads as an index. Get one from:

- the game's own files (some ship them for mod support)
- the community mapping repo for that title
- a UE4SS runtime dump (`jmap`)

`repak list` for the name, `retoc list` for IoStore. A wrong-version usmap parses without
error and gives wrong types - check a known class first.

---

## Reading a `.kms` file

Kismet bytecode is a stack machine. What it looks like after decompilation:

```c
// --- Event BeginPlay (0x0000) ---
void BeginPlay()
{
    Health = MaxHealth;
    SetActorTickEnabled(true);
    if (bAutoOpen)
    {
        Open();
    }
}
```

What to expect in a real file:

- `EX_*` constructs surfaced as `if`/`while`/`switch`, with occasional `goto` where the
  decompiler could not recover structure. A `goto` in Kismet output is noise, not a clue.
- Function calls appear as `Class::Function(args)`; names are the real UFunction names, which
  is why a jmap dump is worth the ten minutes.
- Latent nodes (`Delay`, `Timeline`, `Async`) become state-machine-ish blocks with generated
  state names. Read them as "this function resumes here."
- Array/delegate handling shows up as explicit calls (`Array_Add`, `BindEvent`). This is
  faithful to what the compiler emitted.

Do not try to make the pseudocode compile. Read it, note the behaviours, rewrite in C++.

---

## Rebuilding logic as C++

For anything you intend to keep, C++ beats hand-rebuilt graphs: it diffs, it compiles, it does
not fight you on merge conflicts, and a header dump gives you the exact property layout.

Shape of the job:

1. Dump the class layout. From a `jmap`/header dump, or by reading the `.uasset`'s property
   list in UAssetGUI. You are after: class name, parent class, UPROPERTY names/types/defaults,
   UFUNCTION signatures.
2. Write the header to match, exactly:

```cpp
UCLASS()
class SOMEGAME_API APlayerCharacter : public ACharacter
{
    GENERATED_BODY()

public:
    UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Player")
    float MaxHealth = 100.0f;

    UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "Player")
    float Health = 100.0f;

    UFUNCTION(BlueprintCallable, Category = "Player")
    void ApplyDamage(float Amount);

protected:
    virtual void BeginPlay() override;
};
```

3. Port function bodies from the `.kms`, function by function, starting with the ones the
   game cannot run without: BeginPlay, Tick (if present), input handlers, and whatever the
   first interactive object in the first level calls.
4. Set defaults to the values recorded in the class defaults, not to your best guess. The
   shipped defaults are in the package; they are the spec.

Do not port everything. Port the critical path: player controller, game mode, the interaction
base classes, save game. Everything cosmetic can stay missing while you verify the loop.

---

## Dumping the mappings yourself (verified)

Everything above stops at imports-only until you supply a `.usmap`. `jmap` reads reflection data
out of the running game and writes one. Verified end to end on a UE 5.1 shipping build:

```bash
# 1. launch the game, find its PID
powershell -NoProfile -Command "(Get-Process A2-Win64-Shipping).Id"

# 2. dump - the summary line confirms what was read
jmap_dumper.exe --pid <PID> D:/Work/SomeGame/Game.usmap
#   UE 5.1 ++SomeGame+main-CL-7600 21520 objects 2429 vtables
```

The game does not need to reach a menu; the object array exists within seconds of launch. Close
it afterwards. Then feed the file to the analyser:

```bash
kismet-analyzer --ue-version VER_UE5_1 -m D:/Work/SomeGame/Game.usmap \
    gen-cfg legacy/Content/BP_BasicButton.uasset out/
```

Measured effect on an 11-blueprint set, same files, only `-m` added:

| | before | after |
|---|---|---|
| `to-json` | all exports `RawExport` | `ClassExport` + `FunctionExport` + `NormalExport` |
| `gen-cfg` output | 148-byte empty `.dot`, `No ClassExport` | 870 B - 30 KB CFGs |

And the listing is readable, imports resolved by name:

```
FunctionExport ExecuteUbergraph_BP_BasicButton
=== Block @ 615 ===
    Successors: ExecuteUbergraph_BP_BasicButton:15 (Latent), 673

615: EX_CallMath import /Script/Engine->KismetSystemLibrary->Delay
624:     EX_Self
625:     EX_LocalVariable [K2Node_Event_cdLength]
634:     EX_StructConst import /Script/Engine->LatentActionInfo
647:         EX_SkipOffsetConst 15
657:         EX_NameConst ExecuteUbergraph_BP_BasicButton
```

### The version trap

`jmap` 0.2.0 writes **usmap version 4**. KismetKompiler 0.4.0-alpha bundles an older UAssetAPI
whose newest supported version is 1, so it fails with `Unknown file version 4`.

Do not patch the version byte down. The layouts genuinely differ, and the failure moves rather
than disappears: `EndOfStreamException` at v1, `Compressed size must be equal to decompressed
size` at v0. Use `kismet-analyzer` for mapping-backed work - it reads v4 - and FModel, which
ships a newer UAssetAPI.

---

## Where the mechanised routes stop

- No tool reconstructs a node graph from bytecode into a `.uasset` the editor will open as a
  Blueprint with a designer tree. That is not a missing feature; the graph is not in the file.
- Macros and collapsed graphs are inlined at compile time and cannot be recovered as separate
  graphs. You get the expanded logic.
- With mappings you get bytecode, not graphs: the CFG/dot dump is an instruction listing you
  read, not a Blueprint you import.
- `Construction Script` bytecode survives as a function, but with no editor context for it.
- Timelines survive as data plus bytecode driving them; the curve assets are separate assets
  and do export (`CurveFloat`/`CurveVector` come back via FModel JSON).

---

## Practical order

1. `uemanifest.py scan` - how many blueprints are there?
2. Decompile the 20 most-referenced ones (FModel can rank by reference count).
3. Write C++ base classes for those.
4. Only then touch the long tail, and only the parts the game actually exercises.
