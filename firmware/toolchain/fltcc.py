#!/usr/bin/env python3
"""fltcc — compile a C program to a uClinux BFLT flat binary for the FI8910W.

Pipeline:  clang -c (ARMv4T, -fropi, freestanding)  ->  ld.lld (flat layout @0)
           ->  extract the PT_LOAD image  ->  gzip'd BFLT v4 (flags RAM|GZIP).

This first cut targets ZERO-relocation binaries (compile -fropi, no writable globals),
which wrap exactly like nshell. If the link emits relocations, it reports the count and
stops (full reloc->BFLT support is the next toolchain step).

Usage:  fltcc.py <prog.c> <out.bflt>
"""

import gzip
import io
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CRT0 = HERE / "crt0.s"

CC = ["clang", "-target", "armv4t-linux-gnueabi", "-march=armv4t",
      "-fno-pic", "-fropi", "-Os", "-ffreestanding", "-nostdlib", "-fno-stack-protector",
      "-fomit-frame-pointer", "-mno-unaligned-access"]
LD = "ld.lld"

LINKER_SCRIPT = """
ENTRY(_start)
SECTIONS {
  . = 0;
  .text : { *(.text._start) *(.text) *(.text.*) *(.glue_7) *(.glue_7t)
            *(.rodata) *(.rodata.*) }
  .data : { *(.data) *(.data.*) *(.got) *(.got.plt) }
  __load_end = .;
  .bss : { *(.bss) *(.bss.*) *(COMMON) }
  __bss_end = .;
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.attributes) *(.comment) *(.note*) *(.eh_frame*) }
}
"""

FLAT_FLAG_RAM = 0x1
FLAT_FLAG_GZIP = 0x4


def run(cmd):
    subprocess.run(cmd, check=True)


# R_ARM relocation types that need a load-time absolute fixup (a BFLT reloc-table entry).
# Everything the linker resolves PC-relatively (CALL/REL32/PC24/JUMP24/...) needs nothing.
R_ARM_ABS32 = 2
R_ARM_TARGET1 = 38        # =ABS32 on bare-metal targets
ABS_FIXUP_TYPES = {R_ARM_ABS32, R_ARM_TARGET1}
# PC-relative / link-resolved types we explicitly know need NO fixup.
PCREL_TYPES = {0, 1, 3, 10, 25, 28, 29, 30}  # NONE,PC24,REL32,THM_CALL,BASE_PREL,CALL,JUMP24,THM_JUMP24


def elf_loadable(elf: bytes):
    """Return (payload, mem_size, entry, abs_offsets) from a linked ELF32-LE.

    abs_offsets: image offsets (vaddr, base-0) of words that need an absolute
    load-base fixup. PC-relative relocations are excluded; unknown types raise.
    """
    assert elf[:4] == b"\x7fELF" and elf[4] == 1 and elf[5] == 1, "not ELF32-LE"
    e_entry = struct.unpack_from("<I", elf, 0x18)[0]
    e_phoff = struct.unpack_from("<I", elf, 0x1C)[0]
    e_phentsize = struct.unpack_from("<H", elf, 0x2A)[0]
    e_phnum = struct.unpack_from("<H", elf, 0x2C)[0]
    e_shoff = struct.unpack_from("<I", elf, 0x20)[0]
    e_shentsize = struct.unpack_from("<H", elf, 0x2E)[0]
    e_shnum = struct.unpack_from("<H", elf, 0x30)[0]

    payload, memsz = b"", 0
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = \
            struct.unpack_from("<8I", elf, off)
        if p_type == 1:  # PT_LOAD
            payload = elf[p_offset:p_offset + p_filesz]
            memsz = p_memsz
            break

    abs_offsets, unknown = [], set()
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        sh_type = struct.unpack_from("<I", elf, off + 4)[0]
        sh_offset = struct.unpack_from("<I", elf, off + 16)[0]
        sh_size = struct.unpack_from("<I", elf, off + 20)[0]
        sh_entsize = struct.unpack_from("<I", elf, off + 36)[0]
        if sh_type not in (9, 4) or not sh_entsize:   # SHT_REL=9, SHT_RELA=4
            continue
        for j in range(sh_size // sh_entsize):
            r_off, r_info = struct.unpack_from("<II", elf, sh_offset + j * sh_entsize)
            rtype = r_info & 0xFF
            if rtype in ABS_FIXUP_TYPES:
                abs_offsets.append(r_off)
            elif rtype not in PCREL_TYPES:
                unknown.add(rtype)
    if unknown:
        raise ValueError(f"unhandled R_ARM reloc types {sorted(unknown)} — "
                         f"extend ABS_FIXUP_TYPES/PCREL_TYPES in fltcc.py")
    return payload, memsz, e_entry, sorted(abs_offsets)


HEADER_LEN = 0x40  # BFLT v4 header; header offsets (entry/data_start/relocs) include it.


def build_bflt(payload: bytes, memsz: int, abs_offsets: list[int]) -> bytes:
    text_len = len(payload)
    # Reloc table: BE u32 image offsets (vaddr base-0 + header shift) appended after text.
    reloc_tbl = b"".join(struct.pack(">I", o + HEADER_LEN) for o in abs_offsets)
    body = payload + reloc_tbl
    entry = HEADER_LEN
    data_start = entry + text_len           # no separate .data section in -fropi build
    data_end = data_start
    bss_end = data_end + max(0, memsz - text_len)
    stack_size = 0x64000        # match nshell/camera/sh — the value proven on hardware; on no-MMU
    #                             binfmt_flat carves stack (and heap) from this, and 0x4000 (16 KB)
    #                             left nsd faulting at startup on the device.
    reloc_start = entry + text_len          # relocs live right after text in the image
    reloc_count = len(abs_offsets)
    flags = FLAT_FLAG_RAM | FLAT_FLAG_GZIP
    hdr = b"bFLT" + struct.pack(">9I", 4, entry, data_start, data_end, bss_end,
                                stack_size, reloc_start, reloc_count, flags)
    hdr = hdr.ljust(HEADER_LEN, b"\x00")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0, filename="") as gz:
        gz.write(body)
    return hdr + buf.getvalue()


def main() -> int:
    if len(sys.argv) != 3:
        sys.exit("usage: fltcc.py <prog.c> <out.bflt>")
    src, out = sys.argv[1], sys.argv[2]
    crt0_o, prog_o, elf = "/tmp/crt0.o", "/tmp/prog.o", "/tmp/prog.elf"
    lds = "/tmp/flat.ld"
    Path(lds).write_text(LINKER_SCRIPT)
    run(CC + ["-c", str(CRT0), "-o", crt0_o])
    run(CC + ["-c", src, "-o", prog_o])
    run([LD, "-T", lds, "--emit-relocs", "-o", elf, crt0_o, prog_o])
    payload, memsz, entry, abs_offsets = elf_loadable(Path(elf).read_bytes())
    print(f"entry=0x{entry:x}  payload={len(payload)} B  memsz={memsz} B  "
          f"abs-relocs={len(abs_offsets)}")
    if entry != 0:
        print(f"ERROR: entry is 0x{entry:x}, expected 0 (_start must be first)."); return 1
    if abs_offsets:
        print(f"NOTE: {len(abs_offsets)} absolute relocation(s) at {[hex(o) for o in abs_offsets]} "
              f"— emitting a BFLT reloc table. This path is UNVERIFIED on hardware; "
              f"prefer -fropi with no writable globals to keep it at zero.")
    bflt = build_bflt(payload, memsz, abs_offsets)
    Path(out).write_bytes(bflt)
    print(f"wrote {out}: {len(bflt)} B (64 B header + gzip[text+{len(abs_offsets)} relocs])")
    return 0


if __name__ == "__main__":
    sys.exit(main())
