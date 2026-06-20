#!/usr/bin/env python3
"""Emulate nsd's spawn/kill state machine in Unicorn (like firmware/emulate_validator.py).

Static disassembly proves the instruction encodings; this proves the *runtime behaviour*: that
the supervisor loop calls the right syscalls in the right order as the /tmp/run/nsh.on sentinel
toggles. Unicorn does not implement syscalls, so we trap every `swi` and model just enough of the
kernel (a scripted sentinel timeline + a fake child) to drive the loop and record what nsd did.

The decompressed BFLT text is mapped at base 0 (entry _start is at vaddr 0), so a text offset
equals its Unicorn address — same convention as emulate_validator.py.

Two scenarios:
  A. parent state machine: vfork returns a real pid, so we follow the parent path and assert the
     absent->present->present->absent timeline produces exactly: no early spawn, one vfork on
     toggle-on, no re-spawn while the child runs, kill(SIGTERM)+blocking-reap on toggle-off.
  B. child exec path: vfork returns 0 once, so we follow the child branch and assert it execve's
     "/bin/nshell" with argv[0]=="/bin/nshell".
"""

from __future__ import annotations

import gzip
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_INTR, UC_HOOK_MEM_UNMAPPED
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP, UC_ARM_REG_PC,
)

HERE = Path(__file__).resolve().parent
BFLT = HERE / "nsd.bflt"

TEXT_BASE = 0x0
TEXT_MAP = 0x10000
STACK_BASE = 0x100000
STACK_MAP = 0x10000
SP = STACK_BASE + 0x8000
ARGV0_STR = SP + 0x100              # where we park the "/bin/nsd" argv[0] string

# OABI syscall numbers (swi #(0x900000+nr)).
NR = {1: "exit", 3: "read", 4: "write", 5: "open", 6: "close", 7: "waitpid",
      11: "execve", 37: "kill", 39: "mkdir", 162: "nanosleep", 190: "vfork"}
WNOHANG = 1
SIGTERM = 15
ENOENT = -2
SENTINEL = b"/tmp/run/nsh.on"
INSN_CAP = 200_000                  # safety cap so a logic bug can't spin forever


def load_text() -> bytes:
    data = BFLT.read_bytes()
    assert data[:4] == b"bFLT", "not a BFLT"
    reloc_count = struct.unpack(">I", data[32:36])[0]   # header word 7 (flags is word 8 @36)
    body = gzip.decompress(data[64:])
    return body[: len(body) - reloc_count * 4]   # strip any trailing reloc table (0 here)


class Sim:
    """One emulation run over a scripted sentinel timeline (one bool per ~2 s tick)."""

    def __init__(self, timeline: list[bool], vfork_returns_zero: bool = False):
        self.timeline = timeline
        self.vfork_returns_zero = vfork_returns_zero
        self.tick = 0
        self.child_pid = 0
        self.child_alive = False
        self.log: list[tuple] = []

        text = load_text()
        uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(TEXT_BASE, TEXT_MAP)
        uc.mem_write(TEXT_BASE, text)
        uc.mem_map(STACK_BASE, STACK_MAP)
        # crt0 reads argc at [sp] and argv at sp+4: [argc=1][argv0][NULL].
        uc.mem_write(SP, struct.pack("<III", 1, ARGV0_STR, 0))
        uc.mem_write(ARGV0_STR, b"/bin/nsd\x00")
        uc.reg_write(UC_ARM_REG_SP, SP)
        uc.hook_add(UC_HOOK_INTR, self._on_swi)
        uc.hook_add(UC_HOOK_MEM_UNMAPPED, self._on_unmapped)
        self.uc = uc

    def _on_unmapped(self, uc, access, address, size, value, user):
        pc = uc.reg_read(UC_ARM_REG_PC)
        raise RuntimeError(f"unmapped access addr=0x{address:x} size={size} pc=0x{pc:x}")

    def _read_cstr(self, addr: int) -> bytes:
        out = b""
        while True:
            b = self.uc.mem_read(addr, 1)
            if b == b"\x00":
                return out
            out += b
            addr += 1

    def _on_swi(self, uc, intno, user):
        pc = uc.reg_read(UC_ARM_REG_PC)
        word = struct.unpack("<I", uc.mem_read(pc - 4, 4))[0]   # swi sits one insn back
        assert (word >> 24) & 0x0F == 0x0F, f"not an svc at 0x{pc - 4:x}: {word:08x}"
        nr = (word & 0x00FFFFFF) - 0x900000
        r0 = uc.reg_read(UC_ARM_REG_R0)
        r1 = uc.reg_read(UC_ARM_REG_R1)
        r2 = uc.reg_read(UC_ARM_REG_R2)
        name = NR.get(nr, f"nr{nr}")
        ret = 0

        if name == "mkdir":
            self.log.append(("mkdir", self._read_cstr(r0).decode()))
        elif name == "open":
            path = self._read_cstr(r0)
            present = self.tick < len(self.timeline) and self.timeline[self.tick]
            ret = 3 if (path == SENTINEL and present) else ENOENT
            self.log.append(("open", path.decode(), ret))
        elif name == "close":
            ret = 0
        elif name == "vfork":
            if self.vfork_returns_zero:
                ret = 0                       # child path
            else:
                self.child_pid = 100          # parent path: hand back a fake pid
                self.child_alive = True
                ret = self.child_pid
            self.log.append(("vfork", ret))
        elif name == "execve":
            path = self._read_cstr(r0)
            argv0 = struct.unpack("<I", uc.mem_read(r1, 4))[0]
            self.log.append(("execve", path.decode(), self._read_cstr(argv0).decode()))
            uc.emu_stop()                     # child would replace its image here
            return
        elif name == "kill":
            self.log.append(("kill", r0, r1))
            ret = 0
        elif name == "waitpid":
            if r2 & WNOHANG:
                ret = 0 if self.child_alive else -10        # 0 = "still running, nothing reaped"
            else:
                ret = self.child_pid                        # blocking reap after a kill
                self.child_alive = False
            self.log.append(("waitpid", r0, "WNOHANG" if r2 & WNOHANG else "block", ret))
        elif name == "nanosleep":
            self.log.append(("nanosleep",))
            self.tick += 1
            if self.tick >= len(self.timeline):
                uc.emu_stop()
        elif name == "exit":
            self.log.append(("exit", r0))
            uc.emu_stop()
            return
        uc.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF)

    def run(self):
        self.uc.emu_start(TEXT_BASE, TEXT_MAP, count=INSN_CAP)
        return self.log


def names(log, *kinds):
    return [e for e in log if e[0] in kinds]


def scenario_a() -> bool:
    """absent -> on -> on -> off: assert the supervisor's spawn/kill sequencing."""
    log = Sim([False, True, True, False]).run()
    print("--- scenario A: state machine (absent, on, on, off) ---")
    for e in log:
        print("   ", e)

    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("  PASS " if cond else "  FAIL ") + msg)
        ok = ok and cond

    vforks = names(log, "vfork")
    kills = names(log, "kill")
    blocking_waits = [e for e in log if e[0] == "waitpid" and e[2] == "block"]
    opens = names(log, "open")

    check(("mkdir", "/tmp/run") in log, "mkdir(/tmp/run) once at startup")
    # No spawn before the sentinel appears: first vfork must come after >=1 open returning ENOENT.
    first_vfork_idx = next((i for i, e in enumerate(log) if e[0] == "vfork"), None)
    first_open_absent = log.index(("open", SENTINEL.decode(), ENOENT))
    check(first_vfork_idx is not None and first_vfork_idx > first_open_absent,
          "no spawn while sentinel absent (vfork only after a failed open)")
    check(len(vforks) == 1, f"exactly one vfork over the run (got {len(vforks)})")
    check(bool(vforks) and vforks[0][1] == 100, "vfork returns the child pid to the parent")
    check(len(kills) == 1 and kills[0][1] == 100 and kills[0][2] == SIGTERM,
          "kill(child=100, SIGTERM) exactly once on toggle-off")
    check(len(blocking_waits) == 1 and blocking_waits[0][3] == 100,
          "blocking waitpid reaps pid 100 after the kill")
    # The kill must land on a tick whose sentinel open returned ENOENT (toggle-off), after spawn.
    kill_idx = next(i for i, e in enumerate(log) if e[0] == "kill")
    check(any(e[0] == "open" and e[2] == ENOENT for e in log[first_vfork_idx + 1: kill_idx]),
          "kill happens on a tick where the sentinel open returned ENOENT")
    check(len(opens) == 4, f"sentinel polled once per tick (got {len(opens)} opens)")
    return ok


def scenario_b() -> bool:
    """vfork->0: assert the child branch execve's /bin/nshell with the right argv."""
    log = Sim([True], vfork_returns_zero=True).run()
    print("\n--- scenario B: child exec path (vfork->0) ---")
    for e in log:
        print("   ", e)
    execs = names(log, "execve")
    ok = len(execs) == 1 and execs[0][1] == "/bin/nshell" and execs[0][2] == "/bin/nshell"
    print(("  PASS " if ok else "  FAIL ")
          + 'child execve("/bin/nshell", argv0="/bin/nshell")')
    return ok


def main() -> int:
    a = scenario_a()
    b = scenario_b()
    print()
    if a and b:
        print("EMULATION VALIDATED — nsd supervisor state machine behaves as designed")
        return 0
    print("FAILED — state machine does not match the design")
    return 1


if __name__ == "__main__":
    sys.exit(main())
