#!/usr/bin/env python3
"""ROMFS (un)packer for uClinux `-rom1fs-` volumes.

Spec: Documentation/filesystems/romfs.txt in the Linux kernel source.

Layout summary:
    Header (variable, 16-byte aligned at end):
        8 B  magic "-rom1fs-"
        4 B  filesystem size (BE u32)         <-- internal size; can be < container size
        4 B  header checksum (BE u32)         <-- makes sum-of-first-512-BE-words == 0
        N B  volume name (NUL-terminated, then NUL-pad to 16-byte boundary)

    Per-entry header (16 B + name, aligned to 16):
        4 B  (next_offset & ~0xF) | (mode_bits & 0xF)   (BE u32)
                bits 0..3 = type (0..7), bit 3 = exec flag for type 2 (regular file)
                upper bits = file offset of next sibling (or 0 if last in dir)
        4 B  spec_info (BE u32)                          <-- dir: first child offset; file: 0
        4 B  data size (BE u32)
        4 B  checksum (BE u32)
                computed so the per-entry header bytes (16 + padded name) sum to 0 as BE u32
        N B  filename (NUL-term, NUL-pad to 16-byte boundary)
        M B  file data (NUL-pad to 16-byte boundary)

This module provides:
    - parse(data) -> dict tree with exact byte positions preserved
    - build(tree) -> bytes  (round-trips byte-exact on unmodified input)
    - replace_file(tree, "/abs/path", new_bytes) -> tree (mutates in place)
    - CLI: info / list / roundtrip
"""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path
from typing import Optional

MAGIC = b"-rom1fs-"
ALIGN = 16

TYPE_NAMES = {0: "hard", 1: "dir", 2: "file", 3: "symlink",
              4: "blk", 5: "chr", 6: "sock", 7: "fifo"}


def align_up(n: int, a: int = ALIGN) -> int:
    return (n + a - 1) & ~(a - 1)


def _sum_be(data: bytes) -> int:
    """Sum bytes as 32-bit big-endian words, mod 2^32. Trailing partial word is zero-padded."""
    s = 0
    for i in range(0, len(data), 4):
        s = (s + struct.unpack(">I", data[i:i + 4].ljust(4, b"\x00"))[0]) & 0xFFFFFFFF
    return s


def parse(data: bytes) -> dict:
    """Parse a ROMFS image into a tree, preserving the exact serialized layout."""
    if data[:8] != MAGIC:
        raise ValueError("not a ROMFS volume")
    fs_size = struct.unpack(">I", data[8:12])[0]
    hdr_chk = struct.unpack(">I", data[12:16])[0]
    vol_end = data.index(b"\x00", 16)
    vol_name = data[16:vol_end].decode("latin-1", "replace")
    first_entry = align_up(vol_end + 1)
    container_size = len(data)
    tail_pad = data[fs_size:]  # bytes between internal fs_size and container end

    entries: dict[int, dict] = {}

    def _read_entry(off: int) -> dict:
        if off in entries:
            return entries[off]
        nxt_and_mode = struct.unpack(">I", data[off:off + 4])[0]
        spec = struct.unpack(">I", data[off + 4:off + 8])[0]
        size = struct.unpack(">I", data[off + 8:off + 12])[0]
        chk = struct.unpack(">I", data[off + 12:off + 16])[0]
        type_ = nxt_and_mode & 0x7
        exec_ = bool(nxt_and_mode & 0x8)
        next_off = nxt_and_mode & ~0xF
        name_off = off + 16
        name_end = data.index(b"\x00", name_off)
        name = data[name_off:name_end].decode("latin-1", "replace")
        data_off = align_up(name_off + len(name) + 1)
        name_padded = data[name_off:data_off]  # preserve exact padding bytes
        data_end = data_off + size
        data_padded_end = align_up(data_end)
        file_data = data[data_off:data_end]
        data_pad = data[data_end:data_padded_end]
        ent = {
            "offset": off,
            "type": type_,
            "exec": exec_,
            "next_off": next_off,
            "spec": spec,
            "size": size,
            "chk": chk,
            "name": name,
            "name_padded": name_padded,
            "data": file_data,
            "data_pad": data_pad,
            "children": [],
        }
        entries[off] = ent
        return ent

    def _walk_dir(first_child_off: int) -> list[dict]:
        siblings: list[dict] = []
        off = first_child_off
        while off != 0:
            ent = _read_entry(off)
            siblings.append(ent)
            if ent["type"] == 1 and ent["name"] not in (".", ".."):
                ent["children"] = _walk_dir(ent["spec"])
            off = ent["next_off"]
        return siblings

    root = _walk_dir(first_entry)
    return {
        "magic": MAGIC,
        "fs_size": fs_size,
        "hdr_chk": hdr_chk,
        "vol_name": vol_name,
        "vol_name_padded": data[16:first_entry],
        "first_entry": first_entry,
        "root": root,
        "container_size": container_size,
        "tail_pad": tail_pad,
    }


def _flatten_in_order(rfs: dict) -> list[dict]:
    """Return all entries sorted by their on-disk offset."""
    seen: dict[int, dict] = {}

    def visit(siblings: list[dict]):
        for e in siblings:
            seen[e["offset"]] = e
            if e["children"]:
                visit(e["children"])

    visit(rfs["root"])
    return [seen[k] for k in sorted(seen.keys())]


def build(rfs: dict) -> bytes:
    """Re-serialize a ROMFS tree to bytes. Round-trips byte-exact on unmodified input."""
    out = bytearray()
    out += MAGIC
    out += struct.pack(">I", rfs["fs_size"])
    out += struct.pack(">I", rfs["hdr_chk"])
    out += rfs["vol_name_padded"]
    assert len(out) == rfs["first_entry"], f"header length: {len(out)} vs {rfs['first_entry']}"

    entries = _flatten_in_order(rfs)
    for ent in entries:
        # Pad up to entry offset if needed (defensive — shouldn't normally trigger)
        while len(out) < ent["offset"]:
            out += b"\x00"
        assert len(out) == ent["offset"], f"offset drift at {ent['name']}: {len(out)} vs {ent['offset']}"
        first_word = (ent["next_off"] & ~0xF) | (ent["type"] & 0x7) | (0x8 if ent["exec"] else 0)
        out += struct.pack(">I", first_word)
        out += struct.pack(">I", ent["spec"])
        out += struct.pack(">I", ent["size"])
        out += struct.pack(">I", ent["chk"])
        out += ent["name_padded"]
        out += ent["data"]
        out += ent["data_pad"]

    # Pad to internal fs_size, then append the tail pad block
    while len(out) < rfs["fs_size"]:
        out += b"\x00"
    out += rfs["tail_pad"]
    return bytes(out)


def find_entry(rfs: dict, path: str) -> Optional[dict]:
    parts = [p for p in path.strip("/").split("/") if p]

    def descend(siblings: list[dict], remaining: list[str]) -> Optional[dict]:
        if not remaining:
            return None
        head, *rest = remaining
        for e in siblings:
            if e["name"] == head:
                if not rest:
                    return e
                return descend(e["children"], rest)
        return None

    return descend(rfs["root"], parts)


def _entry_header_bytes(ent: dict, chk_value: int) -> bytes:
    first_word = (ent["next_off"] & ~0xF) | (ent["type"] & 0x7) | (0x8 if ent["exec"] else 0)
    return (struct.pack(">I", first_word) + struct.pack(">I", ent["spec"])
            + struct.pack(">I", ent["size"]) + struct.pack(">I", chk_value)
            + ent["name_padded"])


def _recompute_entry_chk(ent: dict) -> int:
    """ROMFS spec: per-entry header bytes (16 + padded name) sum to 0 as BE u32."""
    s = _sum_be(_entry_header_bytes(ent, 0))
    return (-s) & 0xFFFFFFFF


def _recompute_hdr_chk(rfs: dict) -> int:
    """Spec: sum of first 512 bytes treated as BE u32 must equal 0."""
    rfs_copy = dict(rfs)
    rfs_copy["hdr_chk"] = 0
    first_512 = build(rfs_copy)[:512]
    s = _sum_be(first_512)
    return (-s) & 0xFFFFFFFF


def replace_file(rfs: dict, path: str, new_data: bytes) -> dict:
    """Substitute the contents of `path` with `new_data`. Mutates `rfs` in place."""
    target = find_entry(rfs, path)
    if target is None:
        raise KeyError(f"not in ROMFS: {path}")
    if target["type"] != 2:
        raise ValueError(f"not a regular file: {path}")

    old_padded = align_up(target["size"])
    new_padded = align_up(len(new_data))
    delta = new_padded - old_padded

    target["data"] = new_data
    target["data_pad"] = b"\x00" * (new_padded - len(new_data))
    target["size"] = len(new_data)

    if delta != 0:
        # All entries after `target` shift by `delta`.
        entries = _flatten_in_order(rfs)
        target_idx = entries.index(target)
        offmap: dict[int, int] = {}
        for i in range(target_idx + 1):
            offmap[entries[i]["offset"]] = entries[i]["offset"]
        running = (entries[target_idx]["offset"] + 16
                   + len(target["name_padded"]) + new_padded)
        for i in range(target_idx + 1, len(entries)):
            offmap[entries[i]["offset"]] = running
            running += 16 + len(entries[i]["name_padded"]) + align_up(entries[i]["size"])
        offmap[0] = 0
        for e in entries:
            if e["next_off"] in offmap:
                e["next_off"] = offmap[e["next_off"]]
            if e["type"] == 1 and e["spec"] in offmap:
                e["spec"] = offmap[e["spec"]]
            if e["offset"] in offmap:
                e["offset"] = offmap[e["offset"]]
        rfs["fs_size"] = align_up(rfs["fs_size"] + delta)

    # Recompute all entry chks (size and possibly next_off/spec changed)
    for e in _flatten_in_order(rfs):
        e["chk"] = _recompute_entry_chk(e)
    rfs["hdr_chk"] = _recompute_hdr_chk(rfs)
    return rfs


def add_file(rfs: dict, dir_path: str, name: str, filedata: bytes,
             executable: bool = True) -> dict:
    """Add a new regular file `name` into directory `dir_path`. Mutates `rfs` in place.

    The new entry is appended at the end of the image (offset = current fs_size) so no
    existing entry offset shifts; only the directory's last child is relinked to it."""
    parent = find_entry(rfs, dir_path)
    if parent is None or parent["type"] != 1:
        raise KeyError(f"not a directory: {dir_path}")
    full = dir_path.rstrip("/") + "/" + name
    if find_entry(rfs, full) is not None:
        raise ValueError(f"already exists: {full}")

    name_bytes = name.encode("latin-1")
    name_padded = (name_bytes + b"\x00").ljust(align_up(len(name_bytes) + 1), b"\x00")
    data_pad = b"\x00" * (align_up(len(filedata)) - len(filedata))
    new_off = align_up(rfs["fs_size"])

    new = {
        "offset": new_off, "type": 2, "exec": executable, "next_off": 0, "spec": 0,
        "size": len(filedata), "chk": 0, "name": name, "name_padded": name_padded,
        "data": filedata, "data_pad": data_pad, "children": [],
    }

    # Relink the directory's child list so the new node becomes the last sibling.
    if parent["children"]:
        last = parent["children"][-1]
        last["next_off"] = new_off
        last["chk"] = _recompute_entry_chk(last)
    else:
        parent["spec"] = new_off
        parent["chk"] = _recompute_entry_chk(parent)
    parent["children"].append(new)
    new["chk"] = _recompute_entry_chk(new)

    node_size = 16 + len(name_padded) + len(filedata) + len(data_pad)
    rfs["fs_size"] = align_up(new_off + node_size)
    rfs["hdr_chk"] = _recompute_hdr_chk(rfs)
    return rfs


def cmd_info(path: str) -> None:
    data = Path(path).read_bytes()
    rfs = parse(data)
    sha = hashlib.sha256(data).hexdigest()
    entries = _flatten_in_order(rfs)
    print(f"file:        {path} ({len(data)} bytes)")
    print(f"sha256:      {sha}")
    print(f"fs_size:     0x{rfs['fs_size']:x} ({rfs['fs_size']})")
    print(f"hdr_chk:     0x{rfs['hdr_chk']:08x}")
    print(f"vol_name:    {rfs['vol_name']!r}")
    print(f"entry count: {len(entries)}")
    print(f"tail_pad:    {len(rfs['tail_pad'])} bytes (zero-fill to container size)")


def cmd_list(path: str) -> None:
    rfs = parse(Path(path).read_bytes())

    def walk(siblings, depth=0):
        for e in siblings:
            t = TYPE_NAMES.get(e["type"], "?")
            x = "x" if e["exec"] else "-"
            print(f"  {'  ' * depth}{t}{x} off=0x{e['offset']:06x} size={e['size']:>8d}  {e['name']}")
            if e["children"]:
                walk(e["children"], depth + 1)

    walk(rfs["root"])


def cmd_roundtrip(path: str) -> int:
    data = Path(path).read_bytes()
    rfs = parse(data)
    rebuilt = build(rfs)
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
            ctx_lo = max(0, i - 8)
            ctx_hi = min(len(data), i + 16)
            print(f"  first diff at offset 0x{i:x}: original=0x{a:02x} rebuilt=0x{b:02x}")
            print(f"  original ctx: {data[ctx_lo:ctx_hi].hex(' ', 1)}")
            print(f"  rebuilt  ctx: {rebuilt[ctx_lo:ctx_hi].hex(' ', 1)}")
            break
    return 1


def main() -> int:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "info" and len(sys.argv) == 3:
        cmd_info(sys.argv[2])
    elif cmd == "list" and len(sys.argv) == 3:
        cmd_list(sys.argv[2])
    elif cmd == "roundtrip" and len(sys.argv) == 3:
        return cmd_roundtrip(sys.argv[2])
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
