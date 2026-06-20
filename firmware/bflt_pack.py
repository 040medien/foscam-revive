#!/usr/bin/env python3
"""BFLT v4 (un)packer for uClinux flat binaries (FI8910W: rootfs/bin/camera).

Header (BE u32 fields, see firmware/bflt_extract.py):
    +0x00   4 B   magic "bFLT"
    +0x04   4 B   version (=4)
    +0x08   4 B   entry
    +0x0C   4 B   data_start
    +0x10   4 B   data_end
    +0x14   4 B   bss_end
    +0x18   4 B   stack_size
    +0x1C   4 B   reloc_start
    +0x20   4 B   reloc_count
    +0x24   4 B   flags  (bit 0 = RAM, bit 1 = GOTPIC, bit 2 = GZIP, bit 3 = GZDATA)
    +0x28  24 B   reserved/padding (kept verbatim)
    +0x40         payload = text + data + relocs.  Gzip-compressed if FLAG_GZIP set.

`build_byte_exact(bf)` re-emits using the original gzip body — byte-exact for
unmodified inputs (round-trip gate).

`build_from_payload(bf, payload)` re-gzips the (possibly patched) payload using
Python's gzip module with the original mtime/xfl/os bytes preserved. Output will
not byte-match the OEM build (zlib's deflate differs from the OEM's 2013 toolchain)
but is a structurally valid BFLT the kernel binfmt_flat loader accepts. Any size
delta is absorbed by ROMFS rebuild downstream.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import struct
import sys
from pathlib import Path

MAGIC = b"bFLT"
HEADER_LEN = 64
FLAG_RAM = 0x1
FLAG_GOTPIC = 0x2
FLAG_GZIP = 0x4
FLAG_GZDATA = 0x8


def parse(data: bytes) -> dict:
    if data[:4] != MAGIC:
        raise ValueError(f"not a BFLT binary: magic={data[:4]!r}")
    version = struct.unpack(">I", data[4:8])[0]
    if version != 4:
        raise ValueError(f"unsupported BFLT version: {version}")
    fields = struct.unpack(">9I", data[4:4 + 36])
    (_v, entry, data_start, data_end, bss_end, stack_size,
     reloc_start, reloc_count, flags) = fields
    raw_header = bytes(data[:HEADER_LEN])
    body = data[HEADER_LEN:]
    gz_meta = None
    payload = body
    if flags & FLAG_GZIP:
        if body[:2] != b"\x1f\x8b":
            raise ValueError("FLAG_GZIP set but gzip magic missing")
        gz_meta = {
            "method": body[2],
            "flags": body[3],
            "mtime": struct.unpack("<I", body[4:8])[0],
            "xfl": body[8],
            "os": body[9],
        }
        payload = gzip.decompress(body)
    return {
        "raw_header": raw_header,
        "version": version,
        "entry": entry,
        "data_start": data_start,
        "data_end": data_end,
        "bss_end": bss_end,
        "stack_size": stack_size,
        "reloc_start": reloc_start,
        "reloc_count": reloc_count,
        "flags": flags,
        "body": body,
        "payload": payload,
        "gz_meta": gz_meta,
    }


def build_byte_exact(bf: dict) -> bytes:
    return bf["raw_header"] + bf["body"]


def build_from_payload(bf: dict, payload: bytes, gzip_level: int = 9) -> bytes:
    if not (bf["flags"] & FLAG_GZIP):
        return bf["raw_header"] + payload
    meta = bf["gz_meta"] or {}
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=gzip_level,
                       mtime=meta.get("mtime", 0), filename="") as gz:
        gz.write(payload)
    raw = bytearray(buf.getvalue())
    # Force the optional gzip-header bytes (xfl at +8, OS at +9) to match the OEM's stream
    # so a casual hexdump comparison highlights only the deflate content differences.
    if "xfl" in meta:
        raw[8] = meta["xfl"]
    if "os" in meta:
        raw[9] = meta["os"]
    return bf["raw_header"] + bytes(raw)


def cmd_info(path: str) -> None:
    bf = parse(Path(path).read_bytes())
    print(f"file:         {path}")
    print(f"version:      {bf['version']}")
    print(f"entry:        0x{bf['entry']:x}")
    print(f"data_start:   0x{bf['data_start']:x}")
    print(f"data_end:     0x{bf['data_end']:x}")
    print(f"bss_end:      0x{bf['bss_end']:x}")
    print(f"stack_size:   0x{bf['stack_size']:x}")
    print(f"reloc_start:  0x{bf['reloc_start']:x}")
    print(f"reloc_count:  {bf['reloc_count']}")
    print(f"flags:        0x{bf['flags']:x}  GZIP={bool(bf['flags']&FLAG_GZIP)} "
          f"RAM={bool(bf['flags']&FLAG_RAM)}")
    print(f"body size:    {len(bf['body'])} (gzip stream)")
    print(f"payload size: {len(bf['payload'])} (gunzipped)")
    if bf["gz_meta"]:
        m = bf["gz_meta"]
        print(f"gz mtime:     0x{m['mtime']:08x}")
        print(f"gz xfl:       {m['xfl']}")
        print(f"gz os:        {m['os']}")
        print(f"gz flags:     0x{m['flags']:02x}")


def cmd_roundtrip(path: str) -> int:
    data = Path(path).read_bytes()
    bf = parse(data)
    rebuilt = build_byte_exact(bf)
    sha_in = hashlib.sha256(data).hexdigest()
    sha_out = hashlib.sha256(rebuilt).hexdigest()
    print(f"input  sha256: {sha_in}")
    print(f"output sha256: {sha_out}")
    if rebuilt == data:
        print("ROUND-TRIP OK (byte-exact, original gzip body preserved)")
        return 0
    print(f"ROUND-TRIP FAIL: lengths {len(data)} vs {len(rebuilt)}")
    return 1


def cmd_extract(bflt_path: str, out_path: str) -> None:
    bf = parse(Path(bflt_path).read_bytes())
    Path(out_path).write_bytes(bf["payload"])
    print(f"wrote {out_path}: {len(bf['payload'])} bytes")


def cmd_rebuild(bflt_path: str, payload_path: str, out_path: str) -> None:
    bf = parse(Path(bflt_path).read_bytes())
    payload = Path(payload_path).read_bytes()
    rebuilt = build_from_payload(bf, payload)
    src_size = Path(bflt_path).stat().st_size
    Path(out_path).write_bytes(rebuilt)
    print(f"wrote {out_path}: {len(rebuilt)} bytes  (original BFLT was {src_size})")


def main() -> int:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "info" and len(sys.argv) == 3:
        cmd_info(sys.argv[2])
    elif cmd == "roundtrip" and len(sys.argv) == 3:
        return cmd_roundtrip(sys.argv[2])
    elif cmd == "extract" and len(sys.argv) == 4:
        cmd_extract(sys.argv[2], sys.argv[3])
    elif cmd == "rebuild" and len(sys.argv) == 5:
        cmd_rebuild(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
