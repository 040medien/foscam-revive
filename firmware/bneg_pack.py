#!/usr/bin/env python3
"""BNEG firmware-container (un)packer for FI8910W (`lr_cmos_*.bin`).

Layout (verified by round-trip against eu456 and fc121 bins, 2026-06-07):

  +0x00   4 B    magic "BNEG"
  +0x04   4 B    version  (u32 LE, observed = 1)
  +0x08   4 B    second header word (u32 LE, observed = 1; docs call this "payload count" but content suggests version-minor)
  +0x0C   4 B    ZIP payload size in bytes (u32 LE)
  +0x10   4 B    ROMFS payload size in bytes (u32 LE)
  +0x14         ZIP payload (single-entry archive containing `linux.bin` = compressed uClinux kernel)
  +0x14+zip_sz  ROMFS payload (`-rom1fs-` volume, possibly zero-padded to a sector boundary)
  EOF-8   8 B    trailer (origin unknown — two known firmware images with byte-identical bodies
                 carry different trailers, so it is build-side metadata, not a body checksum the
                 camera strictly verifies. Round-trip preserves whatever the input had.)

The two payload sizes in the header are authoritative; the file size MUST equal
0x14 + zip_sz + rom_sz + 8.

Usage:
    bneg_pack.py info       <bin>
    bneg_pack.py unpack     <bin>  <out_dir>
    bneg_pack.py pack       <in_dir> <out_bin>
    bneg_pack.py roundtrip  <bin>                 # extract+repack, fail unless SHA-256 matches
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

MAGIC = b"BNEG"
HEADER_LEN = 0x14
TRAILER_LEN = 8


def parse(data: bytes) -> dict:
    if data[:4] != MAGIC:
        raise ValueError(f"not a BNEG container: magic={data[:4]!r}")
    version = struct.unpack_from("<I", data, 4)[0]
    minor = struct.unpack_from("<I", data, 8)[0]
    zip_sz = struct.unpack_from("<I", data, 0xC)[0]
    rom_sz = struct.unpack_from("<I", data, 0x10)[0]
    expected_total = HEADER_LEN + zip_sz + rom_sz + TRAILER_LEN
    if len(data) != expected_total:
        raise ValueError(
            f"size mismatch: file is {len(data)} bytes; header declares "
            f"0x14 + 0x{zip_sz:x} + 0x{rom_sz:x} + 8 = {expected_total}"
        )
    zip_off = HEADER_LEN
    rom_off = HEADER_LEN + zip_sz
    return {
        "version": version,
        "minor": minor,
        "zip_size": zip_sz,
        "rom_size": rom_sz,
        "zip": data[zip_off:zip_off + zip_sz],
        "romfs": data[rom_off:rom_off + rom_sz],
        "trailer": data[-TRAILER_LEN:],
    }


def build(version: int, minor: int, zip_payload: bytes, romfs_payload: bytes, trailer: bytes) -> bytes:
    if len(trailer) != TRAILER_LEN:
        raise ValueError(f"trailer must be {TRAILER_LEN} bytes, got {len(trailer)}")
    header = MAGIC + struct.pack("<IIII", version, minor, len(zip_payload), len(romfs_payload))
    return header + zip_payload + romfs_payload + trailer


def cmd_info(bin_path: str) -> None:
    data = Path(bin_path).read_bytes()
    p = parse(data)
    sha = hashlib.sha256(data).hexdigest()
    print(f"file:      {bin_path} ({len(data)} bytes)")
    print(f"sha256:    {sha}")
    print(f"version:   {p['version']}")
    print(f"minor:     {p['minor']}")
    print(f"zip:       offset=0x{HEADER_LEN:x}  size=0x{p['zip_size']:x}  ({p['zip_size']} B)")
    print(f"romfs:     offset=0x{HEADER_LEN + p['zip_size']:x}  size=0x{p['rom_size']:x}  ({p['rom_size']} B)")
    print(f"trailer:   {p['trailer'].hex(' ', 1)}")
    print(f"zip[:4]:   {p['zip'][:4].hex(' ', 1)}  (expect 50 4b 03 04)")
    print(f"romfs[:8]: {p['romfs'][:8]!r}  (expect b'-rom1fs-')")


def cmd_unpack(bin_path: str, out_dir: str) -> None:
    data = Path(bin_path).read_bytes()
    p = parse(data)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "header.json").write_text(
        json.dumps({"version": p["version"], "minor": p["minor"]}, indent=2) + "\n"
    )
    (out / "kernel.zip").write_bytes(p["zip"])
    (out / "romfs.bin").write_bytes(p["romfs"])
    (out / "trailer.bin").write_bytes(p["trailer"])
    print(f"wrote {out}/kernel.zip ({p['zip_size']} B)")
    print(f"wrote {out}/romfs.bin  ({p['rom_size']} B)")
    print(f"wrote {out}/trailer.bin (8 B)")


def cmd_pack(in_dir: str, out_bin: str) -> None:
    src = Path(in_dir)
    hdr = json.loads((src / "header.json").read_text())
    zip_payload = (src / "kernel.zip").read_bytes()
    romfs_payload = (src / "romfs.bin").read_bytes()
    trailer = (src / "trailer.bin").read_bytes()
    out = build(hdr["version"], hdr["minor"], zip_payload, romfs_payload, trailer)
    Path(out_bin).write_bytes(out)
    print(f"wrote {out_bin} ({len(out)} bytes)")
    print(f"sha256: {hashlib.sha256(out).hexdigest()}")


def cmd_roundtrip(bin_path: str) -> int:
    data = Path(bin_path).read_bytes()
    p = parse(data)
    rebuilt = build(p["version"], p["minor"], p["zip"], p["romfs"], p["trailer"])
    sha_in = hashlib.sha256(data).hexdigest()
    sha_out = hashlib.sha256(rebuilt).hexdigest()
    print(f"input  sha256: {sha_in}")
    print(f"output sha256: {sha_out}")
    if rebuilt == data:
        print("ROUND-TRIP OK (byte-exact)")
        return 0
    print(f"ROUND-TRIP FAIL: lengths {len(data)} vs {len(rebuilt)}")
    for i, (a, b) in enumerate(zip(data, rebuilt)):
        if a != b:
            print(f"  first diff at offset 0x{i:x}: 0x{a:02x} -> 0x{b:02x}")
            break
    return 1


def main() -> int:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "info" and len(sys.argv) == 3:
        cmd_info(sys.argv[2])
    elif cmd == "unpack" and len(sys.argv) == 4:
        cmd_unpack(sys.argv[2], sys.argv[3])
    elif cmd == "pack" and len(sys.argv) == 4:
        cmd_pack(sys.argv[2], sys.argv[3])
    elif cmd == "roundtrip" and len(sys.argv) == 3:
        return cmd_roundtrip(sys.argv[2])
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
