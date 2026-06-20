#!/usr/bin/env python3
"""Emulate the FI8910W firmware-checksum cipher straight out of camera.raw (Unicorn).

Instead of reimplementing the OEM's custom Blowfish in Python (which has a bug we
couldn't isolate by inspection), this runs the REAL ARM code from the binary:

  - polynomial   camera.raw:0x7570..0x75b8  (r4 = body byte sum -> chk1, chk2)
  - key_schedule camera.raw:0x4370          (r0 = key_buf out, r1 = key ptr, r2 = key len)
  - cipher       camera.raw:0x4264          (r0 = key_buf, r1 = &L, r2 = &R)

The whole image is mapped at Unicorn base 0, so a camera.raw file offset equals its
Unicorn address. The only fix-ups needed are the four S-box source pointers in the key
schedule's literal pool: they are stored big-endian (relocated entries) and must be
rewritten as little-endian absolute (base-0) addresses so the CPU loads them correctly.
Everything else the cipher path touches is PC-relative or passed by register.

Validation oracle: the eu456 firmware's body byte sum 0x0dea28ba must yield the trailer
05 42 2a 14 e9 3a ba 08 (the trailer the camera shipped with and accepts).
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_ARM,
    UC_HOOK_MEM_UNMAPPED, UC_HOOK_CODE,
)
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R4, UC_ARM_REG_R11, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
)

HERE = Path(__file__).resolve().parent
CAMERA = HERE / "camera.raw"

IMAGE_BASE = 0x0
MAP_SIZE = 0x200000          # covers text + data + bss (bss_end = 0x1bf788)
STACK_BASE = 0x200000
STACK_SIZE = 0x80000
SCRATCH = 0x280000
SCRATCH_SIZE = 0x10000
RET = 0x290000               # return sentinel; emu stops when PC reaches here

POLY_START = 0x7570
POLY_END = 0x75b8            # just past the second STR (chk2)
KEY_SCHED = 0x4370
CIPHER = 0x4264

RELOC_START = 0xf0360       # camera.raw offset of the relocation table
RELOC_COUNT = 14404

# Real addresses the validator itself uses (so emulation matches the device layout exactly).
KEY_ADDR = 0xc9668          # "pingbangball-18-vinda" string in the data section
KEY_LEN = 0x15              # 21
KEY_BUF = 0xf4b1c           # bss scratch the validator passes to key_schedule


def _apply_relocations(img: bytearray) -> None:
    """Byte-swap every relocation target from big-endian (file) to little-endian (runtime).

    This OEM's BFLT linker stores relocated pointers big-endian; the loader byte-swaps and
    adds the load base. We map at base 0, so the BE-stored value (a camera.raw offset) becomes
    the correct little-endian absolute address after the swap. Reloc target offsets are
    camera.raw-relative (verified against known S-box pointer pool entries)."""
    for i in range(RELOC_COUNT):
        e = struct.unpack(">I", img[RELOC_START + i * 4: RELOC_START + i * 4 + 4])[0]
        off = e & 0xFFFFFF
        if off + 4 <= len(img):
            val = struct.unpack(">I", img[off:off + 4])[0]
            img[off:off + 4] = struct.pack("<I", val)


class Validator:
    def __init__(self, trace: bool = False):
        img = bytearray(CAMERA.read_bytes())
        _apply_relocations(img)

        uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(IMAGE_BASE, MAP_SIZE)
        uc.mem_write(IMAGE_BASE, bytes(img))
        uc.mem_map(STACK_BASE, STACK_SIZE)
        uc.mem_map(SCRATCH, SCRATCH_SIZE)
        uc.mem_map(RET, 0x1000)
        self.uc = uc

        def on_unmapped(uc, access, address, size, value, user):
            pc = uc.reg_read(UC_ARM_REG_PC)
            print(f"  !! unmapped access type={access} addr=0x{address:x} size={size} pc=0x{pc:x}")
            return False

        uc.hook_add(UC_HOOK_MEM_UNMAPPED, on_unmapped)

        if trace:
            def on_code(uc, address, size, user):
                w = struct.unpack("<I", uc.mem_read(address, 4))[0]
                print(f"    pc=0x{address:x}  {w:08x}")
            uc.hook_add(UC_HOOK_CODE, on_code)

    def _call(self, pc: int, args: list[int]):
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, STACK_BASE + STACK_SIZE - 0x4000)
        regs = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
        for i, a in enumerate(args):
            uc.reg_write(regs[i], a & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_LR, RET)
        uc.emu_start(pc, RET)

    def polynomial(self, bsum: int) -> tuple[int, int]:
        """Run camera.raw:0x7570..0x75b8 to derive (chk1, chk2) from the body byte sum."""
        uc = self.uc
        fp = SCRATCH + 0x4000
        uc.reg_write(UC_ARM_REG_R4, bsum & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R11, fp)
        uc.reg_write(UC_ARM_REG_SP, STACK_BASE + STACK_SIZE - 0x4000)
        uc.emu_start(POLY_START, POLY_END)
        chk1 = struct.unpack("<I", uc.mem_read(fp - 0x28, 4))[0]
        chk2 = struct.unpack("<I", uc.mem_read(fp - 0x2c, 4))[0]
        return chk1, chk2

    def trailer(self, bsum: int) -> bytes:
        chk1, chk2 = self.polynomial(bsum)
        l_addr = SCRATCH + 0x3000
        r_addr = SCRATCH + 0x3004
        self._call(KEY_SCHED, [KEY_BUF, KEY_ADDR, KEY_LEN])
        self.uc.mem_write(l_addr, struct.pack("<I", chk1))
        self.uc.mem_write(r_addr, struct.pack("<I", chk2))
        self._call(CIPHER, [KEY_BUF, l_addr, r_addr])
        L = struct.unpack("<I", self.uc.mem_read(l_addr, 4))[0]
        R = struct.unpack("<I", self.uc.mem_read(r_addr, 4))[0]
        return struct.pack("<II", L, R)


def main() -> int:
    trace = "--trace" in sys.argv
    v = Validator(trace=trace)

    bsum = 0x0dea28ba
    chk1, chk2 = v.polynomial(bsum)
    print(f"eu456 bsum=0x{bsum:08x}  ->  chk1=0x{chk1:08x}  chk2=0x{chk2:08x}")
    t = v.trailer(bsum)
    print(f"computed trailer: {t.hex(' ', 1)}")
    print(f"expected trailer: 05 42 2a 14 e9 3a ba 08")
    if t == bytes.fromhex("05422a14e93aba08"):
        print("EMULATION VALIDATED — matches the camera's known-good trailer")
        return 0
    print("MISMATCH — emulation setup needs adjustment")
    return 1


if __name__ == "__main__":
    sys.exit(main())
