#!/usr/bin/env python3
"""
ueinfo.py - identify the Unreal Engine build behind a packaged game directory.

Reports:
  * engine version + changelist, from the build string stamped into the shipping binary
  * packaging format: legacy .pak vs IoStore (.utoc/.ucas)
  * .pak footer geometry (version, index offset/size, encryption hint)
  * XR plugin tokens, so VR titles are flagged before you plan the rebuild
  * the exact extraction command to run next

Read-only. Writes nothing. Standard library only.

    python tools/ueinfo.py "D:/Games/SomeGame"
    python tools/ueinfo.py "D:/Games/SomeGame" --json > info.json
    python tools/ueinfo.py "D:/Games/SomeGame/Content/Paks" --paks-only
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
from pathlib import Path

PAK_MAGIC = b"\xe1\x12\x6f\x5a"
FOOTER_WINDOW = 4096
MAX_BINARIES = 12
MAX_BINARY_BYTES = 512 * 1024 * 1024
CHUNK = 8 * 1024 * 1024
OVERLAP = 128

BUILD_RE = re.compile(rb"\+\+(UE[45])\+Release-(\d+\.\d+)(?:\.\d+)?-CL-(\d+)")
BUILD_RE_ALT = re.compile(rb"(?:UnrealEngine[- ]?|UE)(\d)\.(\d+)\.(\d+)-(\d{6,})")
BANNER_U16 = "Unreal Engine ".encode("utf-16-le")
BANNER_NUM = re.compile(r"^(\d)\.(\d+)")
BANNER_PLAIN = re.compile(rb"Unreal Engine (\d)\.(\d+)")

# Pak version -> the feature that bumped it. This is NOT an engine release
# mapping: version 9 has been written by every engine from 4.27 through 5.x.
# Read it as "how modern is this container", nothing more.
PAK_VERSIONS = {
    1: "4.0 - 4.2 (initial)",
    2: "4.3 - 4.15 (no timestamps)",
    3: "4.16 - 4.19 (compression + encryption)",
    4: "4.20 - 4.21 (index encryption)",
    5: "4.22 (relative chunk offsets)",
    6: "4.23 (delete records)",
    7: "4.24 (encryption key guid)",
    8: "4.22 - 4.27 (compression method by name; 8A/8B variant)",
    9: "4.26 - 5.x (frozen index; still written by UE5)",
    10: "4.26 - 5.x (path hash index)",
    11: "4.27 - 5.x (fnv64 fix; the common UE5 value)",
}

# IoStore TocVersion (byte 16 of the .utoc) -> engine window that writes it.
# Coarse on purpose: the container format changes less often than the engine.
TOC_VERSION_HINT = {
    4: "5.0",
    5: "5.1 - 5.2",
    6: "5.3",
    7: "5.4 - 5.6",
    8: "5.7+",
}

XR_TOKENS = [
    (b"OpenXR", "OpenXR"),
    (b"OpenXRHMD", "OpenXR"),
    (b"OpenXRInput", "OpenXR"),
    (b"SteamVR", "SteamVR"),
    (b"OpenVR", "OpenVR"),
    (b"OculusHMD", "Oculus"),
    (b"OVRPlugin", "Oculus"),
    (b"XRBase", "XRBase"),
    (b"HeadMountedDisplay", "HeadMountedDisplay"),
    (b"VRExpansion", "VRExpansionPlugin"),
    (b"MixedReality", "WMR"),
    (b"PSVR2", "PSVR2"),
    (b"PicoXR", "Pico"),
    (b"Quest", "Quest"),
    (b"HandTracking", "HandTracking"),
]


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------

def find_paks_dir(root: Path) -> Path | None:
    if root.name.lower() == "paks":
        return root
    direct = root / "Content" / "Paks"
    if direct.is_dir():
        return direct
    # <Game>/<Project>/Content/Paks, and two-level project layouts
    for pattern in ("*/Content/Paks", "*/*/Content/Paks", "*/Content/Paks/*"):
        hits = sorted(p for p in root.glob(pattern) if p.is_dir())
        if hits:
            return hits[0]
    return None


def find_binaries(root: Path) -> list[Path]:
    exes: list[Path] = []
    for pattern in ("*.exe", "Binaries/Win64/*.exe", "*/*/Binaries/Win64/*.exe",
                    "*/Binaries/Win64/*.exe", "Binaries/Win32/*.exe"):
        exes.extend(p for p in root.glob(pattern) if p.is_file())
    dlls: list[Path] = []
    for pattern in ("Binaries/Win64/*.dll", "*/*/Binaries/Win64/*.dll"):
        dlls.extend(p for p in root.glob(pattern) if p.is_file())
    # shipping build first, then biggest modules
    exes.sort(key=lambda p: (0 if "Shipping" in p.name else 1, -p.stat().st_size))
    dlls.sort(key=lambda p: -p.stat().st_size)
    out = exes[:4] + dlls[:MAX_BINARIES]
    seen: set[Path] = set()
    unique = []
    for p in out:
        if p not in seen and p.is_file():
            seen.add(p)
            unique.append(p)
    return unique


# ---------------------------------------------------------------------------
# scanning
# ---------------------------------------------------------------------------

def scan_build_strings(path: Path) -> dict | None:
    """Return the engine build string found in a binary, if any."""
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size == 0 or size > MAX_BINARY_BYTES:
        return None
    buf = b""
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            window = buf + block
            m = BUILD_RE.search(window)
            if m:
                family, ver, cl = m.group(1), m.group(2), m.group(3)
                return {"engine": f"{family.decode()} {ver.decode()}",
                        "changelist": cl.decode(), "source": path.name}
            m2 = BUILD_RE_ALT.search(window)
            if m2:
                return {"engine": f"UE{m2.group(1).decode()}.{m2.group(2).decode()}."
                                  f"{m2.group(3).decode()}",
                        "changelist": m2.group(4).decode(), "source": path.name}
            buf = window[-OVERLAP:] if len(window) > OVERLAP else window
    return None


def scan_banner(path: Path) -> dict | None:
    """Weak fallback: the UTF-16 "Unreal Engine 5.1" banner some builds keep.

    Stripped shipping builds drop the ++UE5+Release build string but often keep
    this banner, usually because a third-party SDK was compiled against it. It
    identifies the SDK's engine at least, which is a better guess than nothing.
    """
    try:
        if path.stat().st_size > MAX_BINARY_BYTES:
            return None
    except OSError:
        return None
    buf = b""
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            window = buf + block
            idx = window.find(BANNER_U16)
            if idx >= 0:
                tail = window[idx + len(BANNER_U16):idx + len(BANNER_U16) + 24]
                try:
                    num = tail.decode("utf-16-le", "ignore")
                except UnicodeError:
                    num = ""
                m = BANNER_NUM.match(num)
                if m:
                    return {"engine": f"{m.group(1)}.{m.group(2)}",
                            "changelist": None, "source": f"{path.name} (banner)"}
            m = BANNER_PLAIN.search(window)
            if m:
                return {"engine": f"{m.group(1).decode()}.{m.group(2).decode()}",
                        "changelist": None, "source": f"{path.name} (banner)"}
            buf = window[-OVERLAP:] if len(window) > OVERLAP else window
    return None


def toc_version(path: Path) -> int | None:
    """IoStore TocVersion: byte 16 of the header, after the 16-byte magic."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(32)
    except OSError:
        return None
    if len(head) < 17 or not head.startswith(b"-==--==-"):
        return None
    return head[16]


def scan_xr_tokens(paths: list[Path], budget_bytes: int = 512 * 1024 * 1024) -> list[str]:
    """Stream the binaries: XR tokens sit deep in a shipping exe, not in the first block."""
    found: set[str] = set()
    labels = {label for _, label in XR_TOKENS}
    spent = 0
    for path in paths:
        if spent >= budget_bytes or found == labels:
            break
        try:
            fh = open(path, "rb")
        except OSError:
            continue
        with fh:
            carry = b""
            while spent < budget_bytes:
                block = fh.read(CHUNK)
                if not block:
                    break
                spent += len(block)
                window = carry + block
                for token, label in XR_TOKENS:
                    if token in window:
                        found.add(label)
                carry = window[-64:]
                if found == labels:
                    break
    order = ["OpenXR", "SteamVR", "OpenVR", "Oculus", "XRBase", "HeadMountedDisplay",
             "VRExpansionPlugin", "WMR", "PSVR2", "Pico", "Quest", "HandTracking"]
    return [label for label in order if label in found]


def pak_footer(path: Path) -> dict | None:
    """Parse a legacy .pak footer. Geometry layout is stable across versions."""
    try:
        size = path.stat().st_size
    except OSError:
        return None
    if size < 64:
        return None
    read_len = min(FOOTER_WINDOW, size)
    try:
        with open(path, "rb") as fh:
            fh.seek(size - read_len)
            tail = fh.read(read_len)
    except OSError:
        return None
    at = tail.rfind(PAK_MAGIC)
    if at < 0 or at + 44 > len(tail):
        return None
    version = struct.unpack_from("<i", tail, at + 4)[0]
    index_offset, index_size = struct.unpack_from("<qq", tail, at + 8)
    index_hash = tail[at + 24: at + 44].hex()
    # sanity: the index must live inside the file
    if not (0 <= index_offset < size) or not (0 <= index_size <= size):
        return None
    encrypted = None
    if version >= 7 and at + 45 <= len(tail):
        encrypted = tail[at + 44] == 1          # after EncryptionKeyGuid (16 bytes)
    elif 4 <= version < 7 and at + 29 <= len(tail):
        encrypted = tail[at + 28] == 1          # directly after the hash
    return {
        "file": path.name,
        "bytes": size,
        "pak_version": version,
        "engine_range": PAK_VERSIONS.get(version, "unknown"),
        "index_offset": index_offset,
        "index_size": index_size,
        "index_sha1": index_hash,
        "encrypted_index": encrypted,
    }


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------

def version_token(engine: str, hint: str | None) -> str | None:
    """retoc's --version token, e.g. UE5_1, from the best evidence available.

    A range hint ("5.1 - 5.2") resolves to its low end: retoc's converter is
    built per release, and the older release is the safer first attempt.
    """
    for text in (engine or "", hint or ""):
        m = re.search(r"([45])\.(\d+)", text)
        if m:
            return f"UE{m.group(1)}_{m.group(2)}"
    return None


def cmdline(info: dict) -> str:
    paks = info.get("paks_dir") or "<Game>/Content/Paks"
    token = info.get("retoc_version_token") or "UE5_3"
    if info.get("packaging") == "iostore":
        # retoc 0.1.x takes <INPUT> <OUTPUT> positionally and wants the whole
        # Paks directory: metadata chunks live in the sibling global.utoc.
        return (f'retoc to-legacy --version {token} "{paks}" "./legacy"')
    first = (info.get("pak_footers") or [{}])[0].get("file", "*.pak")
    return f'repak unpack "{paks}/{first}" --output "./legacy"'


def build_report(root: Path) -> dict:
    info: dict = {"game": str(root)}
    binaries = find_binaries(root)
    info["binaries_scanned"] = [p.name for p in binaries]

    build = None
    for binary in binaries:
        build = scan_build_strings(binary)
        if build:
            break
    if not build:
        for binary in binaries:
            build = scan_banner(binary)
            if build:
                break
    info["build"] = build
    info["engine"] = build["engine"] if build else None
    info["changelist"] = build["changelist"] if build else None
    info["engine_source"] = build["source"] if build else None

    xr = scan_xr_tokens(binaries)
    info["xr_tokens"] = xr
    info["vr_title"] = any(t not in ("HeadMountedDisplay",) for t in xr) if xr else False

    paks = find_paks_dir(root)
    info["paks_dir"] = str(paks) if paks else None

    paks_list: list[Path] = []
    utocs: list[Path] = []
    if paks:
        paks_list = sorted(paks.glob("*.pak"))
        utocs = sorted(paks.glob("*.utoc"))
        info["pak_count"] = len(paks_list)
        info["utoc_count"] = len(utocs)
        info["ucas_count"] = len(list(paks.glob("*.ucas")))
        info["pak_footers"] = [f for f in (pak_footer(p) for p in paks_list[:8]) if f]
    else:
        info["pak_count"] = 0
        info["utoc_count"] = 0
        info["ucas_count"] = 0
        info["pak_footers"] = []

    if utocs:
        info["packaging"] = "iostore"
    elif paks_list:
        info["packaging"] = "legacy-pak"
    else:
        info["packaging"] = "unknown"

    info["toc_version"] = toc_version(utocs[0]) if utocs else None
    info["toc_engine_hint"] = TOC_VERSION_HINT.get(info["toc_version"] or -1)

    pak_range = None
    if info["pak_footers"]:
        pak_range = info["pak_footers"][0].get("engine_range")
    info["pak_engine_range_hint"] = pak_range
    info["retoc_version_token"] = version_token(
        info["engine"] or "", info["toc_engine_hint"] or pak_range)

    encrypted = [f["encrypted_index"] for f in info["pak_footers"]
                 if f.get("encrypted_index")]
    info["encrypted_index_hint"] = bool(encrypted)
    info["next_command"] = cmdline(info)
    return info


def print_report(info: dict) -> None:
    def line(label: str, value) -> None:
        print(f"{label:<18}{value if value not in (None, '') else '-'}")

    print(f"game              {info['game']}")
    print(f"engine            {info['engine'] or 'not found in binaries'}"
          + (f"  (CL {info['changelist']})" if info.get("changelist") else ""))
    if info.get("build"):
        print(f"  from            {info['build']['source']}")
    line("packaging", info["packaging"])
    line("paks dir", info["paks_dir"])
    line("paks", f"{info['pak_count']} .pak, {info['utoc_count']} .utoc, "
                 f"{info['ucas_count']} .ucas")
    line("pak version", (info["pak_footers"][0]["pak_version"]
                         if info["pak_footers"] else "-"))
    if info.get("toc_version") is not None:
        line("toc version", f"{info['toc_version']} "
                            f"({info.get('toc_engine_hint') or 'unknown window'})")
    line("engine hint", info.get("pak_engine_range_hint"))
    line("encrypted", "yes - AES key required" if info.get("encrypted_index_hint")
         else "no / unknown")
    line("xr", ", ".join(info["xr_tokens"]) if info["xr_tokens"] else "none detected")
    line("vr title", "likely" if info.get("vr_title") else "no")
    print()
    print("next:")
    print(f"  {info['next_command']}")
    if info["packaging"] == "iostore":
        token = info.get("retoc_version_token") or "UE5_x"
        print(f'  (--version {token}'
              f'{" --aes-key 0x<KEY>" if info["encrypted_index_hint"] else ""})')
        print("  (if that reports 0 extracted and N failed, the version is wrong:")
        print("   rerun ueextract.py run with --ue <other engine version>)")
    print()
    print("then:")
    print(f'  python tools/ueextract.py plan "{info["game"]}" --out <workdir>')


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Identify the Unreal Engine build behind a packaged game.")
    ap.add_argument("path", help="game root, or its Content/Paks directory")
    ap.add_argument("--json", action="store_true", help="emit JSON instead of a summary")
    ap.add_argument("--paks-only", action="store_true",
                    help="skip binary scanning (fast; version comes from pak footers)")
    args = ap.parse_args(argv)

    root = Path(args.path).expanduser()
    if not root.exists():
        print(f"path not found: {root}", file=sys.stderr)
        return 2
    if not root.is_dir():
        root = root.parent

    if args.paks_only:
        paks = find_paks_dir(root)
        info = {"game": str(root), "paks_dir": str(paks) if paks else None,
                "engine": None, "changelist": None, "xr_tokens": [], "vr_title": False,
                "packaging": "unknown", "pak_count": 0, "utoc_count": 0, "ucas_count": 0,
                "pak_footers": [], "binaries_scanned": []}
        if paks:
            paks_list = sorted(paks.glob("*.pak"))
            utocs = sorted(paks.glob("*.utoc"))
            info.update(pak_count=len(paks_list), utoc_count=len(utocs),
                        ucas_count=len(list(paks.glob("*.ucas"))),
                        pak_footers=[f for f in (pak_footer(p) for p in paks_list[:8]) if f],
                        packaging="iostore" if utocs else
                        ("legacy-pak" if paks_list else "unknown"))
        info["pak_engine_range_hint"] = (
            info["pak_footers"][0].get("engine_range") if info["pak_footers"] else None)
        info["retoc_version_token"] = version_token(
            "", info["pak_engine_range_hint"])
        info["encrypted_index_hint"] = any(
            f.get("encrypted_index") for f in info["pak_footers"])
        info["next_command"] = cmdline(info)
    else:
        info = build_report(root)

    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print_report(info)
    return 0 if info["packaging"] != "unknown" else 1


if __name__ == "__main__":
    raise SystemExit(main())
