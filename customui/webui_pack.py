#!/usr/bin/env python3
"""Pack and unpack the Foscam Web-UI `.bin` container.

Container layout (RE'd from dan-v/foscam-customweb and verified against
firmware 2.4.10.13.bin):

  Offset 0   :  4 B   magic "\xBD\x9A\x0C\x44"
  Offset 4   :  4 B   payload checksum  (sum of bytes from offset 12 to EOF,
                      modulo 2**32, little-endian)
  Offset 8   :  4 B   total file length  (LE)
  Offset 12  :  4 B   version  (4 bytes: major, minor, patch, build — big-endian per byte)
  Offset 16+ :        entry list

Each entry:
  4 B   name length N         (little-endian)
  N B   name (e.g. "/admin.htm")  -- starts with "/", no trailing NUL
  1 B   type:  0x00 = directory   0x01 = file
  if file:
    4 B   file size M  (little-endian)
    M B   raw content

Directories carry no payload; the tree is flat (paths are full absolute
strings, recovered files are written verbatim to the matching path).

Usage:
  webui_pack.py info     <bin>
  webui_pack.py unpack   <bin>           <out_dir>
  webui_pack.py pack     <in_dir>        <out_bin>  --version 2.4.10.13
  webui_pack.py verify   <bin>
  webui_pack.py upload   <bin>           --host 192.168.1.88 --user admin --pass …
"""

from __future__ import annotations

import argparse
import getpass
import struct
import sys
from pathlib import Path
from typing import Iterator

MAGIC = b"\xbd\x9a\x0c\x44"
HEADER_LEN = 16


def validate_name(name: str) -> None:
    parts = name.split("/")
    if (not name.startswith("/") or name == "/" or
            any(p in ("", ".", "..") for p in parts[1:]) or
            any(ord(c) < 32 or c == "\\" for c in name)):
        raise ValueError(f"unsafe entry path: {name!r}")


def validate(buf: bytes) -> None:
    if len(buf) < HEADER_LEN or buf[:4] != MAGIC:
        raise ValueError("missing or invalid header")
    if read_u32_le(buf, 4) != checksum(buf[12:]):
        raise ValueError("checksum mismatch")
    if read_u32_le(buf, 8) not in (len(buf), len(buf) - 12):
        raise ValueError("size field mismatch")
    entries = list(iter_entries(buf))
    if not entries:
        raise ValueError("empty entry list")
    kinds = {name: kind for name, kind, _ in entries}
    for name in kinds:
        parent = name.rsplit("/", 1)[0]
        while parent:
            if kinds.get(parent) == "file":
                raise ValueError(f"file used as directory: {parent}")
            parent = parent.rsplit("/", 1)[0]


def read_u32_le(buf: bytes, off: int) -> int:
    return struct.unpack_from("<I", buf, off)[0]


def checksum(data: bytes) -> int:
    """32-bit additive checksum used by the Web-UI bin format.

    The .bin stores `sum(data) mod 2**32` of all bytes from offset 12 onward.
    """
    return sum(data) & 0xFFFFFFFF


def parse_version(buf: bytes, off: int) -> str:
    a, b, c, d = buf[off:off + 4]
    return f"{a}.{b}.{c}.{d}"


def encode_version(s: str) -> bytes:
    parts = [int(x) for x in s.split(".")]
    if len(parts) != 4 or not all(0 <= p <= 255 for p in parts):
        raise ValueError(f"version must be A.B.C.D with 0..255 parts, got {s!r}")
    return bytes(parts)


def iter_entries(buf: bytes) -> Iterator[tuple[str, str, bytes]]:
    """Yield (path, kind, data) where kind in {'dir','file'}."""
    off = HEADER_LEN
    end = len(buf)
    seen = set()
    while off < end:
        if off + 4 > end:
            raise ValueError("truncated entry name length")
        n_size = read_u32_le(buf, off)
        off += 4
        if n_size == 0 or off + n_size + 1 > end:
            raise ValueError("truncated or empty entry name")
        name = buf[off:off + n_size].decode("latin-1")
        validate_name(name)
        if name in seen:
            raise ValueError(f"duplicate entry: {name}")
        seen.add(name)
        off += n_size
        type_byte = buf[off]
        off += 1
        if type_byte == 0x00:
            yield name, "dir", b""
        elif type_byte == 0x01:
            if off + 4 > end:
                raise ValueError("truncated file length")
            f_size = read_u32_le(buf, off)
            off += 4
            if off + f_size > end:
                raise ValueError(f"truncated file: {name}")
            yield name, "file", buf[off:off + f_size]
            off += f_size
        else:
            raise ValueError(f"unknown entry type 0x{type_byte:02x} at offset {off - 1}")


def cmd_info(bin_path: Path) -> int:
    buf = bin_path.read_bytes()
    validate(buf)
    if buf[:4] != MAGIC:
        print(f"!! bad magic: {buf[:4].hex()}", file=sys.stderr)
        return 1
    stored_cksum = read_u32_le(buf, 4)
    stored_size = read_u32_le(buf, 8)
    version = parse_version(buf, 12)
    calc_cksum = checksum(buf[12:])
    print(f"file       : {bin_path}")
    print(f"size       : {len(buf)} bytes (header says {stored_size})")
    print(f"version    : {version}")
    print(f"checksum   : stored 0x{stored_cksum:08x} | computed 0x{calc_cksum:08x} | "
          f"{'OK' if stored_cksum == calc_cksum else 'MISMATCH'}")
    n_dirs = n_files = total_data = 0
    for _, kind, data in iter_entries(buf):
        if kind == "dir":
            n_dirs += 1
        else:
            n_files += 1
            total_data += len(data)
    print(f"entries    : {n_dirs} dirs, {n_files} files, {total_data} bytes of file data")
    return 0


def cmd_unpack(bin_path: Path, out_dir: Path) -> int:
    buf = bin_path.read_bytes()
    validate(buf)
    if buf[:4] != MAGIC:
        print("!! bad magic", file=sys.stderr)
        return 1
    out_dir.mkdir(parents=True, exist_ok=True)
    # Manifest preserves entry order — critical for byte-identical repack
    manifest = []
    for name, kind, data in iter_entries(buf):
        # name always starts with "/"
        rel = name.lstrip("/")
        target = out_dir / rel
        if not target.resolve().is_relative_to(out_dir.resolve()):
            raise ValueError(f"entry escapes output directory: {name}")
        if kind == "dir":
            target.mkdir(parents=True, exist_ok=True)
            manifest.append(f"D {name}")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            manifest.append(f"F {name}")
    version = parse_version(buf, 12)
    (out_dir / ".manifest").write_text("\n".join(manifest) + "\n")
    (out_dir / ".version").write_text(version + "\n")
    print(f"unpacked {len(manifest)} entries into {out_dir}, version {version}")
    return 0


def cmd_pack(in_dir: Path, out_path: Path, version: str | None) -> int:
    if version is None:
        ver_file = in_dir / ".version"
        if not ver_file.is_file():
            print("!! no --version and no .version file in dir", file=sys.stderr)
            return 1
        version = ver_file.read_text().strip()
    manifest_path = in_dir / ".manifest"
    if not manifest_path.is_file():
        print("!! .manifest missing — required for deterministic ordering", file=sys.stderr)
        return 1
    body = bytearray()
    body += encode_version(version)  # the version slot lives inside the checksummed region
    n_dirs = n_files = 0
    for line in manifest_path.read_text().splitlines():
        if not line.strip():
            continue
        kind_char, name = line.split(" ", 1)
        validate_name(name)
        nb = name.encode("latin-1")
        body += struct.pack("<I", len(nb))
        body += nb
        if kind_char == "D":
            body += b"\x00"
            n_dirs += 1
        elif kind_char == "F":
            rel = name.lstrip("/")
            if not (in_dir / rel).resolve().is_relative_to(in_dir.resolve()):
                raise ValueError(f"entry escapes input directory: {name}")
            data = (in_dir / rel).read_bytes()
            body += b"\x01"
            body += struct.pack("<I", len(data))
            body += data
            n_files += 1
        else:
            print(f"!! bad manifest line: {line!r}", file=sys.stderr)
            return 1
    cksum = checksum(body)
    # The 12-byte header is magic(4) + checksum(4) + size(4); the version is at offset 12 and IS part of body
    out = bytearray()
    out += MAGIC
    out += struct.pack("<I", cksum)
    out += struct.pack("<I", HEADER_LEN - 4 + len(body))
    out += body
    validate(bytes(out))
    out_path.write_bytes(out)
    print(f"packed {n_dirs} dirs + {n_files} files, version {version}, "
          f"cksum 0x{cksum:08x}, total {len(out)} bytes -> {out_path}")
    return 0


def cmd_verify(bin_path: Path) -> int:
    buf = bin_path.read_bytes()
    try:
        validate(buf)
    except ValueError as e:
        print(f"FAIL: {e}")
        return 1
    stored = read_u32_le(buf, 4)
    print(f"OK: {bin_path} version={parse_version(buf, 12)} size={len(buf)} cksum=0x{stored:08x}")
    return 0


def cmd_upload(bin_path: Path, host: str, user: str, pwd: str) -> int:
    import urllib.request, urllib.parse
    data = bin_path.read_bytes()
    validate(data)
    # multipart/form-data with single field "file"
    boundary = "----foscamReviveBoundary7c5e"
    body = bytearray()
    body += f"--{boundary}\r\n".encode()
    body += (f'Content-Disposition: form-data; name="file"; '
             f'filename="{bin_path.name}"\r\n').encode()
    body += b"Content-Type: application/octet-stream\r\n\r\n"
    body += data
    body += f"\r\n--{boundary}--\r\n".encode()
    qs = urllib.parse.urlencode({"user": user, "pwd": pwd})
    url = f"http://{host}/upgrade_htmls.cgi?{qs}"
    req = urllib.request.Request(
        url, data=bytes(body), method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    print(f"POST http://{host}/upgrade_htmls.cgi  ({len(body)} bytes; credentials hidden)")
    # Flash write keeps the connection open well past the body upload: port 80
    # flaps for ~60-80s while the camera writes. Allow generous headroom.
    with urllib.request.urlopen(req, timeout=180) as resp:
        print(f"HTTP {resp.status}")
        result = resp.read().decode("latin-1", "replace").strip()
        if result != "ok.":
            print("Upload not acknowledged; response omitted to protect credentials.")
            return 1
        print("Upload acknowledged. Wait for the camera to finish writing flash.")
    return 0


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="webui_pack.py")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info"); s.add_argument("bin", type=Path)
    s = sub.add_parser("unpack"); s.add_argument("bin", type=Path); s.add_argument("out", type=Path)
    s = sub.add_parser("pack")
    s.add_argument("in_dir", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--version", help="A.B.C.D; defaults to .version file in in_dir")
    s = sub.add_parser("verify"); s.add_argument("bin", type=Path)
    s = sub.add_parser("upload")
    s.add_argument("bin", type=Path)
    s.add_argument("--host", required=True)
    s.add_argument("--user", required=True)
    s.add_argument("--pass", dest="pwd", help="Omit to enter securely at a prompt")

    args = p.parse_args(argv)
    if args.cmd == "info":   return cmd_info(args.bin)
    if args.cmd == "unpack": return cmd_unpack(args.bin, args.out)
    if args.cmd == "pack":   return cmd_pack(args.in_dir, args.out, args.version)
    if args.cmd == "verify": return cmd_verify(args.bin)
    if args.cmd == "upload":
        try:
            return cmd_upload(args.bin, args.host, args.user,
                              args.pwd if args.pwd is not None else getpass.getpass("Camera password: "))
        except ValueError as e:
            print(f"Upload rejected: {e}", file=sys.stderr)
            return 1
        except OSError:
            # urllib exception strings can contain the full authenticated URL.
            print("Upload connection failed. Check camera status before retrying; details omitted to protect credentials.", file=sys.stderr)
            return 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
