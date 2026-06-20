#!/usr/bin/env python3
"""Minimal ROMFS extractor.

ROMFS is a small read-only filesystem used by uClinux/embedded Linux.
Spec: Documentation/filesystems/romfs.txt in the kernel source.

Layout:
  Header (16 + variable):
    8 B  magic "-rom1fs-"
    4 B  filesystem size in bytes (big-endian)
    4 B  checksum
    N B  volume name (null-terminated, padded to 16)
  File headers (each 16 + name):
    4 B  next_filehdr | mode_lo3
        bits 0..3 = file type:
            0 hard link, 1 directory, 2 regular, 3 symlink,
            4 block dev, 5 char dev, 6 socket, 7 fifo
        bits 1 (decimal +0x18) -> "executable" flag for type 2
        upper bits = offset of next sibling (must clear low 4 bits)
        next=0 means last entry in this directory
    4 B  spec_info (for dirs: offset of first child)
    4 B  size of file data
    4 B  checksum
    N B  filename (null-terminated, padded to 16)
    M B  file data (padded to 16)
"""

import os
import struct
import sys


def read_u32(data, off):
    return struct.unpack(">I", data[off:off + 4])[0]


def read_cstr(data, off):
    end = data.index(b"\x00", off)
    return data[off:end].decode("latin-1", "replace"), end + 1


def align16(off):
    return (off + 15) & ~15


TYPES = {0: "hard", 1: "dir", 2: "file", 3: "symlink",
         4: "blkdev", 5: "chrdev", 6: "sock", 7: "fifo"}


def parse_header(data):
    assert data[:8] == b"-rom1fs-", "not a ROMFS image"
    fs_size = read_u32(data, 8)
    chk = read_u32(data, 12)
    name, after = read_cstr(data, 16)
    return fs_size, chk, name, align16(after)


def walk(data, off, base, out_root):
    while off != 0:
        nxt_and_mode = read_u32(data, off)
        spec = read_u32(data, off + 4)
        size = read_u32(data, off + 8)
        # chk = read_u32(data, off + 12)  # ignored
        name, _ = read_cstr(data, off + 16)
        type_ = nxt_and_mode & 7
        exec_ = bool(nxt_and_mode & 8)
        next_off = nxt_and_mode & ~15
        data_off = align16(off + 16 + len(name) + 1)
        full = os.path.join(base, name)
        target = os.path.join(out_root, full.lstrip("/"))
        print(f"{type_}:{TYPES.get(type_,'?')} {full:60s} size={size}")
        if type_ == 1:  # dir
            if name not in (".", ".."):
                os.makedirs(target, exist_ok=True)
                walk(data, spec, full, out_root)
        elif type_ == 2:  # file
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            with open(target, "wb") as f:
                f.write(data[data_off:data_off + size])
            if exec_:
                os.chmod(target, 0o755)
        elif type_ == 3:  # symlink
            os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
            link_target = data[data_off:data_off + size].rstrip(b"\x00").decode("latin-1", "replace")
            try:
                if os.path.lexists(target):
                    os.remove(target)
                os.symlink(link_target, target)
            except OSError as e:
                print(f"  ! symlink {full} -> {link_target}: {e}")
        off = next_off


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: extract_romfs.py <image> <out_dir>")
    img, out = sys.argv[1], sys.argv[2]
    data = open(img, "rb").read()
    fs_size, chk, name, first_entry = parse_header(data)
    print(f"ROMFS: vol={name!r} size={fs_size} chk={chk:08x} first={first_entry}")
    os.makedirs(out, exist_ok=True)
    walk(data, first_entry, "/", out)


if __name__ == "__main__":
    main()
