#!/usr/bin/env python3
"""Assemble + link daemon_toggle_handler.s at its fixed cave address and emit the raw blob.

The handler is spliced into /bin/camera at CAVE (0x3c914), so it must be linked there: that
makes every PC-relative offset final — the BLs to the in-binary thunks (get_query_param /
status_responder / not_authorized) and the `adr` string loads all resolve to the right places.
We link with `-Ttext=CAVE`, extract the post-link `.text`, and Capstone-verify that the thunk
BLs landed on their absolute targets and that the sentinel syscalls are present. Output:
daemon_toggle_handler.bin (the exact bytes daemon_toggle.py writes into the cave).
"""

import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "daemon_toggle_handler.s"
OBJ = HERE / "daemon_toggle_handler.o"
ELF = HERE / "daemon_toggle_handler.elf"
OUT = HERE / "daemon_toggle_handler.bin"

CAVE = 0x3C914
THUNKS = {0x25EC8: "get_query_param", 0x26218: "status_responder", 0x26078: "not_authorized",
          0x1497C: "conn_info", 0x138CC: "authenticate"}
SYSCALLS = {0x900008: "creat", 0x900006: "close", 0x90000A: "unlink"}


def section(elf: bytes, want: str) -> tuple[bytes, int]:
    """Return (bytes, vaddr) of a named section from a linked ELF32-LE."""
    e_shoff = struct.unpack_from("<I", elf, 0x20)[0]
    e_shentsize = struct.unpack_from("<H", elf, 0x2E)[0]
    e_shnum = struct.unpack_from("<H", elf, 0x30)[0]
    e_shstrndx = struct.unpack_from("<H", elf, 0x32)[0]
    str_off = struct.unpack_from("<I", elf, e_shoff + e_shstrndx * e_shentsize + 16)[0]

    def name(n):
        end = elf.find(b"\x00", str_off + n)
        return elf[str_off + n:end].decode()

    for i in range(e_shnum):
        base = e_shoff + i * e_shentsize
        nameoff, _typ, _flags, addr, off, size = struct.unpack_from("<IIIIII", elf, base)
        if name(nameoff) == want:
            return elf[off:off + size], addr
    raise RuntimeError(f"section {want} not found")


def main() -> int:
    subprocess.run(["clang", "-target", "armv4t-linux-gnueabi", "-march=armv4t",
                    "-nostdlib", "-c", str(SRC), "-o", str(OBJ)], check=True)
    subprocess.run(["ld.lld", f"-Ttext=0x{CAVE:x}", "--emit-relocs", "-e", "_hstart",
                    "--defsym", "get_query_param=0x25ec8",
                    "--defsym", "status_responder=0x26218",
                    "--defsym", "not_authorized=0x26078",
                    "--defsym", "conn_info=0x1497c",
                    "--defsym", "authenticate=0x138cc",
                    "-o", str(ELF), str(OBJ)], check=True)
    text, addr = section(ELF.read_bytes(), ".text")
    if addr != CAVE:
        print(f"ERROR: .text linked at 0x{addr:x}, expected 0x{CAVE:x}")
        return 1

    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_LITTLE_ENDIAN
    except ImportError:
        print("capstone required for verification")
        return 1
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM + CS_MODE_LITTLE_ENDIAN)

    print(f"--- daemon_toggle handler @0x{CAVE:x} ({len(text)} bytes) ---")
    bl_targets, swi_imms = [], []
    for ins in md.disasm(text, CAVE):
        word = struct.unpack_from("<I", text, ins.address - CAVE)[0]
        note = ""
        if ins.mnemonic == "bl":
            t = int(ins.op_str.lstrip("#"), 0)
            bl_targets.append(t)
            note = f"   ; -> {THUNKS.get(t, hex(t))}"
        elif ins.mnemonic in ("svc", "swi"):
            imm = int(ins.op_str.lstrip("#"), 0)
            swi_imms.append(imm)
            note = f"   ; {SYSCALLS.get(imm, hex(imm))}"
        print(f"  0x{ins.address:06x}: {word:08x}  {ins.mnemonic:6s} {ins.op_str}{note}")

    ok = True
    for t in THUNKS:
        present = t in bl_targets
        print(("  PASS " if present else "  FAIL ") + f"BL -> {THUNKS[t]} (0x{t:x})")
        ok = ok and present
    for s in SYSCALLS:
        present = s in swi_imms
        print(("  PASS " if present else "  FAIL ") + f"syscall {SYSCALLS[s]} (swi 0x{s:x})")
        ok = ok and present
    for tok in (b"enable\x00", b"/tmp/run/nsh.on\x00", b"OK\x00", b"ok.\x00"):
        present = tok in text
        print(("  PASS " if present else "  FAIL ") + f"string {tok!r}")
        ok = ok and present
    if not ok:
        print("FAILED verification")
        return 1

    OUT.write_bytes(text)
    print(f"\nwrote {OUT}: {len(text)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
