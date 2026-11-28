#!/usr/bin/env python3
"""
ueextract.py - drive repak / retoc against a packaged Unreal game.

    python tools/ueextract.py check
    python tools/ueextract.py plan "D:/Games/SomeGame" --out D:/Work/SomeGame
    python tools/ueextract.py run  "D:/Games/SomeGame" --out D:/Work/SomeGame
    python tools/ueextract.py run  "D:/Games/SomeGame" --out D:/Work/SomeGame \
        --aes-key 0x<64 hex> --ue 5.3 --filter "/Game/Characters" --no-shaders

`plan` prints the commands and writes nothing. `run` executes them in order and reports each
result. Nested containers are handled: a game with both IoStore and container paks gets both
passes.

Standard library only. Fails closed: no guessed keys, no implicit overwrite of a populated
output tree without --force.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = REPO_ROOT / "tools" / "bin"
PAKS_PER_CALL = 40          # keeps command lines well under the Windows limit


# ---------------------------------------------------------------------------
# tools
# ---------------------------------------------------------------------------

def find_tool(name: str, bin_dir: Path | None = None) -> str | None:
    suffix = ".exe" if os.name == "nt" else ""
    for directory in (bin_dir, BIN_DIR):
        if directory:
            candidate = Path(directory) / f"{name}{suffix}"
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name)


def tool_version(path: str) -> str:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True,
                             timeout=20)
        text = (out.stdout or out.stderr).strip().splitlines()
        return text[0] if text else "unknown"
    except Exception as exc:                                # noqa: BLE001
        return f"unavailable ({exc.__class__.__name__})"


# ---------------------------------------------------------------------------
# discovery / validation
# ---------------------------------------------------------------------------

def find_paks_dir(root: Path) -> Path | None:
    if root.name.lower() == "paks":
        return root
    direct = root / "Content" / "Paks"
    if direct.is_dir():
        return direct
    for pattern in ("*/Content/Paks", "*/*/Content/Paks"):
        hits = sorted(p for p in root.glob(pattern) if p.is_dir())
        if hits:
            return hits[0]
    return None


def validate_aes_key(key: str) -> str:
    """Accept 0x-prefixed hex, bare hex, or base64. Reject anything else."""
    raw = key.strip()
    if raw.lower().startswith("0x"):
        raw = raw[2:]
    if len(raw) == 64:
        try:
            bytes.fromhex(raw)
        except ValueError as exc:
            raise SystemExit(f"invalid AES key: not hexadecimal ({exc})")
        return "0x" + raw
    try:
        decoded = base64.b64decode(raw, validate=True)
        if len(decoded) == 32:
            return key.strip()
    except (binascii.Error, ValueError):
        pass
    raise SystemExit("invalid AES key: needs 64 hex chars (0x-prefixed or bare) "
                     "or 32 bytes in base64")


def version_token(value: str) -> str:
    """'5.3' or 'UE5_3' -> 'UE5_3'; '4.27' -> 'UE4_27'."""
    text = value.strip().upper().replace("UE", "").replace(".", "_")
    parts = text.split("_")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise SystemExit(f"invalid engine version: {value!r} (expected e.g. 5.3)")
    return f"UE{parts[0]}_{parts[1]}"


# ---------------------------------------------------------------------------
# command construction
# ---------------------------------------------------------------------------

def build_commands(paks_dir: Path, out_dir: Path, *, aes: str | None,
                   ue_token: str | None, asset_filter: str | None,
                   shaders: bool, repak: str | None, retoc: str | None) -> list[dict]:
    paks = sorted(paks_dir.glob("*.pak"))
    utocs = sorted(paks_dir.glob("*.utoc"))
    commands: list[dict] = []
    key_args = ["--aes-key", aes] if aes else []

    if utocs:
        if not retoc:
            raise SystemExit("IoStore container found but retoc is not available; "
                             "run scripts/setup_tools.ps1 or pass --bin <dir>")
        cmd = [retoc, *key_args, "to-legacy"]
        if not shaders:
            cmd.append("--no-shaders")
        if ue_token:
            cmd += ["--version", ue_token]
        if asset_filter:
            cmd += ["--filter", asset_filter]
        # retoc 0.1.x takes <INPUT> <OUTPUT> positionally.
        cmd += [str(paks_dir), str(out_dir / "legacy")]
        commands.append({"stage": "iostore->legacy", "cmd": cmd})

    if paks:
        if not repak:
            raise SystemExit("legacy .pak found but repak is not available; "
                             "run scripts/setup_tools.ps1 or pass --bin <dir>")
        for start in range(0, len(paks), PAKS_PER_CALL):
            batch = paks[start:start + PAKS_PER_CALL]
            cmd = [repak, *key_args, "unpack", *[str(p) for p in batch],
                   "--output", str(out_dir / "loose")]
            commands.append({"stage": "pak->loose", "cmd": cmd})

    return commands


def describe(commands: list[dict]) -> None:
    for index, entry in enumerate(commands, 1):
        print(f"[{index}] {entry['stage']}")
        print("    " + " ".join(f'"{a}"' if " " in a else a for a in entry["cmd"]))
    print()


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------

def run_commands(commands: list[dict], out_dir: Path) -> int:
    failures = 0
    out_dir.mkdir(parents=True, exist_ok=True)
    for entry in commands:
        print(f"== {entry['stage']}")
        try:
            proc = subprocess.run(entry["cmd"], capture_output=True, text=True)
        except OSError as exc:
            print(f"   could not start: {exc}")
            failures += 1
            continue
        tail = (proc.stdout or "").strip().splitlines()[-6:]
        for line in tail:
            print(f"   {line}")
        if proc.returncode != 0:
            failures += 1
            err = (proc.stderr or "").strip().splitlines()[-6:]
            for line in err:
                print(f"   ! {line}")
            print(f"   exit {proc.returncode}")
    return failures


def summarize(out_dir: Path) -> None:
    roots = [p for p in (out_dir / "legacy", out_dir / "loose") if p.is_dir()]
    if not roots:
        print("nothing extracted")
        return
    print()
    for root in roots:
        assets = maps = uexp = 0
        total = 0
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            total += path.stat().st_size
            suffix = path.suffix.lower()
            if suffix == ".uasset":
                assets += 1
            elif suffix == ".umap":
                maps += 1
            elif suffix == ".uexp":
                uexp += 1
        print(f"{root}: {assets} uasset, {maps} umap, {uexp} uexp, "
              f"{total / (1024 ** 3):.2f} GiB")
    print("\nnext: python tools/uemanifest.py scan "
          f'"{roots[0]}" --csv inventory.csv')


# ---------------------------------------------------------------------------
# cli
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Extract a packaged Unreal game.")
    sub = ap.add_subparsers(dest="mode", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("target", help="game root, or its Content/Paks directory")
    common.add_argument("--out", required=True, help="work directory for extraction")
    common.add_argument("--aes-key", help="32-byte key: 0x hex, hex, or base64")
    common.add_argument("--ue", help="engine version for retoc, e.g. 5.3")
    common.add_argument("--filter", dest="asset_filter",
                        help="IoStore asset path prefix, e.g. /Game/Characters")
    common.add_argument("--shaders", action="store_true",
                        help="also convert shader data (slow, huge, not needed)")
    common.add_argument("--bin", help="directory holding repak.exe / retoc.exe")
    common.add_argument("--force", action="store_true",
                        help="allow writing into a populated --out")

    sub.add_parser("plan", parents=[common], help="print commands, write nothing")
    sub.add_parser("run", parents=[common], help="execute the commands")
    check = sub.add_parser("check", help="report tool availability")
    check.add_argument("--bin", help="directory holding repak.exe / retoc.exe")

    args = ap.parse_args(argv)
    bin_dir = Path(args.bin).expanduser() if getattr(args, "bin", None) else None
    repak = find_tool("repak", bin_dir)
    retoc = find_tool("retoc", bin_dir)

    if args.mode == "check":
        for name, path in (("repak", repak), ("retoc", retoc)):
            if path:
                print(f"{name:<6} {path}\n       {tool_version(path)}")
            else:
                print(f"{name:<6} missing - run scripts/setup_tools.ps1")
        print(f"{'python':<6} {sys.version.split()[0]}")
        return 0 if (repak and retoc) else 1

    root = Path(args.target).expanduser()
    if not root.is_dir():
        print(f"target not found: {root}", file=sys.stderr)
        return 2
    paks_dir = find_paks_dir(root)
    if not paks_dir:
        print(f"no Content/Paks under {root}", file=sys.stderr)
        return 2

    out_dir = Path(args.out).expanduser().resolve()
    if out_dir.exists() and any(out_dir.iterdir()) and not args.force:
        print(f"{out_dir} is not empty; pass --force to write into it",
              file=sys.stderr)
        return 2

    aes = validate_aes_key(args.aes_key) if args.aes_key else None
    ue_token = version_token(args.ue) if args.ue else None

    commands = build_commands(paks_dir, out_dir, aes=aes, ue_token=ue_token,
                              asset_filter=args.asset_filter,
                              shaders=args.shaders, repak=repak, retoc=retoc)
    if not commands:
        print(f"nothing to extract in {paks_dir}", file=sys.stderr)
        return 1

    print(f"paks dir: {paks_dir}")
    print(f"out:      {out_dir}")
    if ue_token:
        print(f"version:  {ue_token}")
    print()
    describe(commands)

    if args.mode == "plan":
        return 0

    if not args.shaders:
        print("shaders skipped (pass --shaders if you actually want them)\n")
    failures = run_commands(commands, out_dir)
    summarize(out_dir)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
