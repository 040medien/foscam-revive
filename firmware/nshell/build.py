#!/usr/bin/env python3
"""Assemble shell.s and wrap the raw .text into a uClinux BFLT v4 flat binary.

Produces firmware/nshell/nshell.bflt — a no-relocation, no-data flat binary the
FI8910W's binfmt_flat loader can exec. Verifies (a) clang assembled it, (b) there
are NO relocations against .text (a flat binary cannot relocate), then disassembles
the result with Capstone as a sanity check.
"""

import gzip
import io
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "shell.s"
OBJ = HERE / "shell.o"
OUT = HERE / "nshell.bflt"

FLAT_FLAG_RAM = 0x1
FLAT_FLAG_GZIP = 0x4


def assemble():
    subprocess.run(
        ["clang", "-target", "armv4t-linux-gnueabi", "-nostdlib", "-c", str(SRC), "-o", str(OBJ)],
        check=True,
    )


def parse_elf_text(data: bytes):
    """Return (text_bytes, reloc_count_against_text). Minimal ELF32-LE parser."""
    assert data[:4] == b"\x7fELF", "not ELF"
    assert data[4] == 1, "not ELF32"
    assert data[5] == 1, "not little-endian"
    e_shoff = struct.unpack_from("<I", data, 0x20)[0]
    e_shentsize = struct.unpack_from("<H", data, 0x2E)[0]
    e_shnum = struct.unpack_from("<H", data, 0x30)[0]
    e_shstrndx = struct.unpack_from("<H", data, 0x32)[0]

    def shdr(i):
        off = e_shoff + i * e_shentsize
        name, typ, flags, addr, offset, size, link, info, align, entsize = \
            struct.unpack_from("<IIIIIIIIII", data, off)
        return dict(name=name, type=typ, offset=offset, size=size, link=link, info=info, entsize=entsize)

    strtab = shdr(e_shstrndx)
    shstr = data[strtab["offset"]:strtab["offset"] + strtab["size"]]

    def secname(nameoff):
        end = shstr.find(b"\x00", nameoff)
        return shstr[nameoff:end].decode()

    sections = [shdr(i) for i in range(e_shnum)]
    names = [secname(s["name"]) for s in sections]

    text_idx = names.index(".text")
    text = data[sections[text_idx]["offset"]:sections[text_idx]["offset"] + sections[text_idx]["size"]]

    # Count relocations targeting .text (.rel.text / .rela.text)
    reloc = 0
    for nm, s in zip(names, sections):
        if nm in (".rel.text", ".rela.text"):
            reloc += s["size"] // (s["entsize"] or 8)
    return text, reloc


def build_bflt(text: bytes) -> bytes:
    # Header offsets describe the *uncompressed* layout. Match the stock binaries:
    # gzip the payload and set RAM|GZIP, big stack — the OEM binfmt_flat expects this shape.
    entry = 0x40
    data_start = entry + len(text)
    data_end = data_start          # no data
    bss_end = data_end             # no bss (uses stack)
    stack_size = 0x64000           # match camera/sh
    reloc_start = data_end
    reloc_count = 0
    flags = FLAT_FLAG_RAM | FLAT_FLAG_GZIP
    hdr = b"bFLT" + struct.pack(">9I", 4, entry, data_start, data_end, bss_end,
                                stack_size, reloc_start, reloc_count, flags)
    hdr = hdr.ljust(64, b"\x00")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0, filename="") as gz:
        gz.write(text)
    return hdr + buf.getvalue()


def main():
    assemble()
    text, reloc = parse_elf_text(OBJ.read_bytes())
    print(f".text size: {len(text)} bytes")
    print(f"relocations against .text: {reloc}")
    if reloc != 0:
        print("ERROR: .text has relocations — a flat binary cannot relocate. Rework shell.s.")
        return 1
    bflt = build_bflt(text)
    OUT.write_bytes(bflt)
    print(f"wrote {OUT} ({len(bflt)} bytes; header 64 + text {len(text)})")

    # Disassemble for sanity
    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_LITTLE_ENDIAN
        md = Cs(CS_ARCH_ARM, CS_MODE_ARM + CS_MODE_LITTLE_ENDIAN)
        print("--- disassembly ---")
        for ins in md.disasm(text, 0):
            print(f"  +0x{ins.address:02x}: {ins.mnemonic:7s} {ins.op_str}")
    except ImportError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
