# 01 - Identify the target

Run this first. Every later flag depends on it.

```bash
python tools/ueinfo.py "D:/Games/SomeGame"
python tools/ueinfo.py "D:/Games/SomeGame" --json > info.json
```

It reports: engine build string, pak version + index geometry, IoStore presence, encryption
hint, XR plugin tokens, and the exact extraction command to run next.

---

## Engine version - the authoritative source

The shipping executable and its modules contain the engine build string that Epic's build
system stamps in:

```
++UE5+Release-5.3-CL-27405482
++UE4+Release-4.27-CL-18319896
```

`ueinfo.py` scans the `.exe` and the largest DLLs for that pattern. It is exact, and it
survives the game renaming everything else.

Fallbacks, in order of reliability:

| Source | How | Notes |
|---|---|---|
| Build string in binary | `strings` / `ueinfo.py` | Exact version + changelist |
| Pak version number | `repak info foo.pak` | Range only, see table below |
| IoStore container version | `retoc info foo.utoc` | Range only |
| `.usmap` / mappings file | ships with some games | Names the exact version it was dumped from |
| FModel auto-detect | FModel's archive loader | Reads the exe the same way |
| Exe timestamps, UE4SS logs | indirect | Last resort |

### Pak version -> engine range

`repak`/CUE4Parse numbering. Treat as a hint, cross-check with the build string.

| Pak version | Engine |
|---|---|
| 1 | 4.0 - 4.2 |
| 2 | 4.3 - 4.15 |
| 3 | 4.16 - 4.19 |
| 4 | 4.20 - 4.21 |
| 5 | 4.22 |
| 6 | 4.23 |
| 7 | 4.24 |
| 8 / 8A / 8B | 4.25 / 4.25 encrypted index / 4.26 |
| 9 | 4.27 |
| 10 | 5.0 - 5.3 (directory index, FString paths) |
| 11 | 5.4+ (perfect-hash index) |

---

## Packaging format

```bash
ls "D:/Games/SomeGame/Content/Paks"
```

- `.pak` only -> legacy. `repak`.
- `.utoc` + `.ucas` -> IoStore. `retoc to-legacy`. The `.pak` files next to them are usually
  container paks holding non-asset payload; still unpack them for shaders and loose files.
- Module-style games (many small paks, `pakchunk0-WindowsNoEditor.pak`, `..._P.pak` patches)
  -> unpack all of them, later chunks override earlier ones. Order matters if you merge.

`Content/Paks` is not always directly under the game root. Common layouts:

```
<Game>/Content/Paks
<Game>/<ProjectName>/Content/Paks
<Game>/Binaries/Win64 + <Game>/<ProjectName>/Content/Paks
```

`ueextract.py` searches all three.

---

## Encryption

An encrypted game needs a **256-bit AES key** before anything can be read. Symptoms: the pak
index fails to parse, or `repak` errors during index decryption; `retoc` complains the
container header is garbage.

- `repak info foo.pak` prints encryption state.
- `ueinfo.py` reads the footer's `bEncryptedIndex` byte (best effort across versions).
- Key format either tool accepts: `--aes-key 0x<64 hex chars>` or base64.

Obtaining a key is outside this repo. Games in this scene commonly publish theirs; otherwise
it is derived at runtime from the game itself. Do not commit keys - `.gitignore` blocks the
usual filenames for a reason.

---

## VR detection

A VR title is a normal UE game plus an XR runtime plugin. `ueinfo.py` scans binaries for the
plugin tokens that give it away:

```
OpenXR  SteamVR  OpenVR  Oculus  XRBase  HeadMountedDisplay
VRExpansion  Vive  WMR/MixedReality  Pico  PSVR2  Quest  HandTracking
```

Two of those present (usually `OpenXR` + one runtime) means: build the project with XR
plugins enabled, expect stereo rendering settings, expect input assets rather than the legacy
input system, and expect a tracking origin. See [06-vr.md](06-vr.md).

If the game ships `Engine/Plugins/Runtime/...` content paks (a modular build), also check
whether the XR plugin content itself is in a pak - it tells you which runtime it targeted.

---

## What to record before you start

Write this down once per target; it saves you a day later.

```
game:
exe:
engine:        UE5.3.2 (CL 27405482)
packaging:     IoStore / legacy
paks dir:
encrypted:     yes/no, key ref
xr:            yes/no, runtime
project name:  (from the shipping exe's folder structure)
content roots: which top-level /Game/ folders exist
size:          extracted bytes, asset count
```
