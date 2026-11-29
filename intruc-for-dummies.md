# Instructions for dummies

Everything below is copy-paste. You do not need to understand how Unreal works to get through
it. Follow the steps in order and you end up with a folder of unpacked game files and an
Unreal project that opens in the editor.

**Read this line first:** these tools take the files *out of* a game and build a project
around them. They do not turn a finished game back into editable source. Nothing does. You get
the pieces and the empty project; you put the level and the logic back together yourself.

---

## What you need before you start

1. **A PC or VR game you own**, already installed, on a drive with free space.
2. **Windows 10 or 11.**
3. **Python 3.9 or newer.** Open a terminal and check:
   ```bash
   python --version
   ```
   If that says "not recognized", install Python from python.org and tick
   **"Add Python to PATH"** during setup.
4. **The same Unreal Engine version as the game.** You find out which one in Step 2, then
   install that exact version from the Epic Games Launcher. A 5.3 game needs 5.3, a 4.27 game
   needs 4.27. This is not optional if you want the project to open.

Everything else gets downloaded for you in Step 1.

---

## The short version

Five commands, one at a time, in order, from inside the `Ue-Decomp` folder.

```bash
# 1. download the unpacking tools (once, ever)
powershell -ExecutionPolicy Bypass -File scripts/setup_tools.ps1

# 2. ask what the game is
python tools/ueinfo.py "D:/Games/SomeGame"

# 3. see what would happen (writes nothing)
python tools/ueextract.py plan "D:/Games/SomeGame" --out D:/Work/SomeGame

# 4. unpack the game
python tools/ueextract.py run  "D:/Games/SomeGame" --out D:/Work/SomeGame

# 5. make an empty Unreal project to put the pieces into
python tools/ueproject.py new D:/Work/SomeGameProject --name SomeGame --ue 5.3
```

Swap `D:/Games/SomeGame` for wherever your game is, and `--ue 5.3` for whatever Step 2 told
you. On a VR game, add `--vr` to the last command:

```bash
python tools/ueproject.py new D:/Work/SomeGameProject --name SomeGame --ue 5.3 --vr
```

---

## Step 1 - Get the unpacking tools

In a terminal, inside the `Ue-Decomp` folder:

```bash
powershell -ExecutionPolicy Bypass -File scripts/setup_tools.ps1
```

It downloads two small programs, `repak` and `retoc`, into `tools/bin`. Once, ever.

Check it worked:

```bash
python tools/ueextract.py check
```

You want both tools listed with a version. If one says `missing`, run the script again.

---

## Step 2 - Find out what the game is

```bash
python tools/ueinfo.py "D:/Games/SomeGame"
```

You get something like this:

```
game              SomeGame
engine            5.3  (CL 12345678)
packaging         iostore
paks dir          D:\Games\SomeGame\SomeGame\Content\Paks
paks              0 .pak, 3 .utoc, 3 .ucas
pak version       11
encrypted         no / unknown
xr                none detected
vr title          no

next:
  ...
```

Three lines matter:

- **engine** - the Unreal version to install later. If it says
  `not found in binaries`, the game hides its build string; use **engine hint** instead, which
  is a rougher guess based on the pak format.
- **packaging** - `legacy-pak` or `iostore`. You do not act on it, the next tool reads it
  itself. It only matters when something breaks.
- **encrypted** - if it says `yes - AES key required`, see below.

### If it says encrypted

You need the game's AES key: a long hex string people post on forums and wikis. Pass it to the
extraction step:

```bash
python tools/ueextract.py run "D:/Games/SomeGame" --out D:/Work/SomeGame --aes-key 0xPASTE_KEY_HERE
```

There is no way around it. Without the key the files stay scrambled. This repo does not ship
keys and will not help you find them.

### Which folder is "the game"?

The one containing the game's `.exe` and a `Content` folder. If `ueinfo` says it found no
paks, you are one level too high or too low - move up or down a folder and try again.

---

## Step 3 - Dry run

```bash
python tools/ueextract.py plan "D:/Games/SomeGame" --out D:/Work/SomeGame
```

This prints the exact commands it *would* run and writes nothing. Give it a look. If the paths
are wrong, fix them now, because the next step starts writing gigabytes.

---

## Step 4 - Unpack the game

```bash
python tools/ueextract.py run "D:/Games/SomeGame" --out D:/Work/SomeGame
```

This is the slow one. A big game takes tens of minutes and tens of gigabytes. Let it finish.

Depending on the game you get one of these:

```
D:/Work/SomeGame/legacy/     <- IoStore game (.utoc/.ucas)
D:/Work/SomeGame/loose/      <- legacy game (.pak)
```

Either way, that folder holds the game's files as individual `.uasset` packages. That is your
raw material.

### Useful extras

Only want part of the game? The filter only works for IoStore games and takes a game path:

```bash
python tools/ueextract.py run "D:/Games/SomeGame" --out D:/Work/SomeGame --filter /Game/Maps
```

Shaders are skipped by default because they are huge and useless to you. If you really want
them, add `--shaders`.

It stopped halfway and you want to start over? Add `--force` to write into a folder that
already has files. Without it, the tool refuses, on purpose.

---

## Step 5 - See what you actually got

```bash
python tools/uemanifest.py scan D:/Work/SomeGame/legacy --csv inventory.csv
```

Change `legacy` to `loose` if that is the folder you got. This changes nothing on disk; it just
counts files by type and folder and flags broken ones.

Read the totals before you plan anything. If there are 200 maps and 9,000 textures, pick **one
map** and go deep. Nobody finishes a whole AAA game this way, and trying is how people quit.

---

## Step 6 - Make the Unreal project

```bash
python tools/ueproject.py new D:/Work/SomeGameProject --name SomeGame --ue 5.3
```

This writes a real Unreal project: a `.uproject`, the config files, and a C++ module so the
engine has something to build. Add `--vr` for VR, plus `--steamvr` if the game shipped on
SteamVR. Add `--dry-run` to see the file list without writing anything.

Then:

1. Double-click the `.uproject`.
2. If Windows asks which engine version to open it with, pick the one from Step 2.
3. Say yes when it offers to rebuild the module.
4. You get an empty project. **That is correct.** It is the box you now fill.

The project is empty because Unreal cannot open cooked game files. No flag fixes that. Anyone
telling you otherwise is selling something.

---

## Step 7 - Put things into the project

This part is manual, and every guide that claims otherwise is lying. Do it in this order:

One thing the repo *does* automate: once FModel has exported the meshes, textures and audio,
point `tools/uecontent.py` at that folder and it copies everything into the project, keeps the
folder layout, and writes an import script you run inside the editor. It also refuses cooked
`.uasset` files on purpose, because those are the thing that ruins projects.

```bash
python tools/uecontent.py stage D:/Work/SomeGame/FModelOutput --project D:/Work/SomeGameProject
```

Then in the editor: `Window > Output Log`, set the dropdown to **Python**, and run the
`Scripts/import_content.py` path it printed. Full detail in `docs/09-content.md`.

1. **Meshes.** Open the unpacked folder in **FModel**, export the models you need as glTF or
   PSK, import them into the editor. Static meshes come in clean; skeletal meshes usually need
   their skeleton rebuilt. If FModel shows every asset as "unknown" on a UE5 game, it has no
   mapping file - you have to dump a `.usmap` from the running game first (`docs/09-content.md`).
2. **Textures.** Export as PNG, import. Set the compression back to what the game used -
   normal maps are not colour textures, and getting that wrong is why everything looks like
   plastic.
3. **Materials.** The original node graphs are gone. Rebuild the 10 you actually see from the
   textures plus the JSON parameter dump, and ignore the other 400.
4. **Levels.** A cooked level is baked geometry plus a list of actors. Rebuild as a blockout,
   then place the imported meshes on it. Expect this to be the slowest step.
5. **Logic.** This is the blueprints, below.

### The blueprint part, in plain words

Shipped blueprints are not node graphs. They are compiled bytecode, the same idea as a compiled
`.exe`. You can still read them:

1. Get **KismetKompiler** from `github.com/tge-was-taken/KismetKompiler`.
2. Point it at the blueprint files in your unpacked folder. If they are UE5 assets, it needs the
   map file from Step 8 as well.
3. It writes `.kms` text files: readable pseudocode showing what each blueprint does, which
   variables it has, and what it calls.

Then **rewrite that logic by hand** as a Blueprint or as C++ in your project. The `.kms` file
is a reference to read, not a file you drop into the editor. No tool anywhere converts bytecode
back into draggable node graphs, so budget real time here.

---

## Step 8 - Dump the map file (UE5 games only)

Skip this for UE4 games. For a UE5 game, this one file is the difference between tools saying
"unknown" and tools showing you real data. It is not a key and it is not decryption - it is the
game's own list of what its data means, read out of the game while it runs.

1. Start the game. You do not have to reach a menu; a few seconds is enough.
2. Find its process ID: `powershell -NoProfile -Command "(Get-Process A2-Win64-Shipping).Id"`
3. Dump it:

```bash
jmap_dumper.exe --pid 12345 D:/Work/SomeGame/Game.usmap
#   UE 5.1 ++SomeGame+main-CL-7600 21520 objects 2429 vtables
```

4. Close the game. Keep the `.usmap` next to your work folder.

What it changes, measured: without it, every blueprint tool prints an empty 148-byte result and
the word `No ClassExport`. With `-m Game.usmap` the same files produce 1-30 KB of real listing:

```
615: EX_CallMath import /Script/Engine->KismetSystemLibrary->Delay
624:     EX_Self
625:     EX_LocalVariable [K2Node_Event_cdLength]
```

One catch: some older tools only read up to usmap version 1 and will say `Unknown file version
4`. Do not edit the file to fool them - the layouts differ. Use `kismet-analyzer` or FModel,
which read the current format. Details in `docs/05-blueprints.md`.

---

## The whole thing as a picture

```
game on disk
   |  ueinfo.py        what engine, what format, is it encrypted
   v
.pak or .utoc/.ucas files
   |  ueextract.py     unpack them
   v
legacy/ or loose/ folder of .uasset files
   |  uemanifest.py    count and sort them
   |  FModel           export meshes, textures, data
   v
.png .gltf .json files
   |  ueproject.py     empty project at the right engine version
   |  manual import    drag the exports in
   v
an Unreal project you can open
```

---

## Do not keep two copies

Unpacking is the part that fills your disk. One game can turn into: the game itself, the
unpacked version, and a second unpacked version because you tried the other tool. That is how
a 1.6 GB game leaves 8 GB of junk behind.

- **Unpack once.** Pick `retoc` or `repak`, not both. Same game, one folder.
- **Do not unpack "just in case" either.** When you have the assets you wanted, delete the
  big folders.
- **Keep the small notes.** Digests, inventories, JSON dumps and logs are kilobytes. Keep those,
  delete the trees.
- **Nothing is lost.** The game files are still on your disk, so unpacking again rebuilds the
  same thing. That is why deleting is safe.

```bash
# see what is big
cd /path/to/your/work/folder && du -sh * | sort -h | tail -10

# delete the unpacked trees, keep everything small
rm -rf A2-work/dir-5_1 A2-work/unpacked
```

---

## Things that will go wrong, and what to do

| What you see | What it means | Fix |
|---|---|---|
| `python: command not found` | Python is not on PATH | Reinstall Python, tick "Add to PATH" |
| No paks found | Wrong folder | Point at the folder containing the game `.exe` |
| `repak` / `retoc` missing | Step 1 skipped | Run the setup script, then `check` |
| `encrypted - AES key required` | Key needed | Get the key, pass `--aes-key` |
| IoStore game, extraction does nothing | `retoc` not found | Run Step 1, then `plan` to read the commands |
| `Extracted 0 (2836 failed)` | Wrong engine version for the converter | Rerun with `--ue 5.1`, then 5.2, 5.3... until assets appear |
| `.uproject` will not open | Wrong engine version installed | Install the exact version from Step 2 |
| Module rebuild fails | No C++ toolchain | Install Visual Studio with "Game development with C++" |
| Everything imports but looks black | Textures imported as normal maps or vice versa | Fix texture settings, not the mesh |
| FModel cannot read the files | Wrong engine version in FModel | Set the version by hand in its settings |
| Out of disk space | Games are big | Free 3x the game's size before starting |

---

## Rules you should not break

- **Keep unpacked game files off GitHub.** This repo is code and words only; extracted content
  stays on your disk. See `docs/08-scope.md`.
- **Do not share the game files, the keys, or a "ready to play" build.** That is
  redistribution, which is a different thing from looking at a game you own.
- **Do not sell it.** Same reason.

Taking apart a game you bought, to learn from it or keep it running, is normal. Handing the
pieces to strangers is not. Stay on the right side of that and the whole procedure is fine.

---

## Where to read more

You do not need any of this to start. Read a page when that step fights back.

| If you want to know | Read |
|---|---|
| How the whole flow fits together | `docs/00-pipeline.md` |
| Why it detected the wrong engine version | `docs/01-identify.md` |
| What repak and retoc are actually doing | `docs/02-extract.md` |
| How to get a mesh out without it looking melted | `docs/03-assets.md` |
| The proper import order for a rebuild | `docs/04-rebuild.md` |
| The blueprint bytecode side in detail | `docs/05-blueprints.md` |
| VR games specifically | `docs/06-vr.md` |
| An error not in the table above | `docs/07-troubleshooting.md` |
| What you may and may not put in git | `docs/08-scope.md` |
