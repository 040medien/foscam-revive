#!/usr/bin/env python3
"""Emulate the spliced daemon_toggle handler in Unicorn — behaviour, not just bytes.

build_handler.py proves the encodings; daemon_toggle.py proves the splice is length-preserving
and reloc-safe. This proves the handler *does the right thing* when the dispatcher calls it.

We apply all_fixes + daemon_toggle to camera.raw, map the patched image at base 0, and start
execution at the handler entry (0x3c914) with r0=conn, r1=priv. The five in-binary thunks are
intercepted at their entry addresses and their returns modelled, and the sentinel syscalls
(creat/close/unlink) are trapped:
  get_query_param(name)            -> a per-name fake value (cam_user/cam_pwd/enable) or NULL
  conn_info(conn)                  -> a dummy info pointer
  authenticate(cam_user,cam_pwd,_) -> a configurable priv (admin == >2, mirroring the stock gate)
  status_responder / not_authorized-> recorded

The handler mirrors the stock set_msn auth: connection priv>2 is a fast-path; otherwise it
re-authenticates cam_user/cam_pwd via authenticate() and requires the result >2.

Scenarios:
  conn priv>2                                  -> fast-path, enable=1 -> ON (no re-auth)
  conn priv=1, cam_user absent                 -> reject
  conn priv=1, cam_user+cam_pwd, auth=1        -> reject (not admin)
  conn priv=1, cam_user+cam_pwd, auth=3, en=1  -> ON  (gqp x3, conn_info, auth, creat, close, 200)
  conn priv=1, cam_user+cam_pwd, auth=3, en=0  -> OFF (unlink, 200)
  conn priv=1, cam_user+cam_pwd, auth=3, en=-  -> ack (200, no fs change)
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_UNMAPPED
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import all_fixes
import daemon_toggle

CAMERA = HERE.parent / "camera.raw"

CAVE = 0x3C914
GQP, STATUS, NOTAUTH = 0x25EC8, 0x26218, 0x26078
CONN_INFO, AUTHENTICATE = 0x1497C, 0x138CC
IMAGE_SIZE = 0x100000
STACK = 0x300000
SCRATCH = 0x200000
U_VAL, P_VAL, E_VAL, INFO = SCRATCH + 0, SCRATCH + 0x20, SCRATCH + 0x40, SCRATCH + 0x100
RET = 0x900000
CONN = 0xCAFE0000


def patched_image() -> bytes:
    return daemon_toggle.apply(all_fixes.apply(CAMERA.read_bytes()))


class Run:
    def __init__(self, conn_priv, *, cam_user=True, cam_pwd=True, auth_ret=3, enable=b"1"):
        self.conn_priv = conn_priv
        self.cam_user, self.cam_pwd = cam_user, cam_pwd
        self.auth_ret, self.enable = auth_ret, enable
        self.calls: list[tuple] = []

        uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        uc.mem_map(0, IMAGE_SIZE)
        uc.mem_write(0, patched_image()[:IMAGE_SIZE])
        uc.mem_map(STACK, 0x10000)
        uc.mem_map(SCRATCH, 0x1000)
        uc.mem_map(RET & ~0xFFF, 0x1000)
        uc.mem_write(U_VAL, b"admin\x00")
        uc.mem_write(P_VAL, b"secret\x00")
        if enable is not None:
            uc.mem_write(E_VAL, enable + b"\x00")
        uc.hook_add(UC_HOOK_CODE, self._on_code)
        uc.hook_add(UC_HOOK_INTR, self._on_swi)
        uc.hook_add(UC_HOOK_MEM_UNMAPPED, self._on_unmapped)
        self.uc = uc

    def _on_unmapped(self, uc, access, address, size, value, user):
        raise RuntimeError(f"unmapped access 0x{address:x} pc=0x{uc.reg_read(UC_ARM_REG_PC):x}")

    def _cstr(self, addr):
        out = b""
        while (c := self.uc.mem_read(addr, 1)) != b"\x00":
            out += c
            addr += 1
        return out

    def _ret(self, uc, val):
        uc.reg_write(UC_ARM_REG_R0, val & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def _on_code(self, uc, address, size, user):
        if address == GQP:
            name = self._cstr(uc.reg_read(UC_ARM_REG_R0)).decode()
            val = {"cam_user": U_VAL if self.cam_user else 0,
                   "cam_pwd": P_VAL if self.cam_pwd else 0,
                   "enable": E_VAL if self.enable is not None else 0}.get(name, 0)
            self.calls.append(("get_query_param", name, val))
            self._ret(uc, val)
        elif address == CONN_INFO:
            self.calls.append(("conn_info", uc.reg_read(UC_ARM_REG_R0)))
            self._ret(uc, INFO)
        elif address == AUTHENTICATE:
            self.calls.append(("authenticate",
                               self._cstr(uc.reg_read(UC_ARM_REG_R0)).decode(),
                               self._cstr(uc.reg_read(UC_ARM_REG_R1)).decode(),
                               self.auth_ret))
            self._ret(uc, self.auth_ret)
        elif address == STATUS:
            self.calls.append(("status_responder", uc.reg_read(UC_ARM_REG_R0),
                               uc.reg_read(UC_ARM_REG_R1),
                               self._cstr(uc.reg_read(UC_ARM_REG_R2)).decode(),
                               self._cstr(uc.reg_read(UC_ARM_REG_R3)).decode()))
            self._ret(uc, 0)
        elif address == NOTAUTH:
            self.calls.append(("not_authorized", uc.reg_read(UC_ARM_REG_R0)))
            self._ret(uc, 0)
        elif address == RET:
            uc.emu_stop()

    def _on_swi(self, uc, intno, user):
        pc = uc.reg_read(UC_ARM_REG_PC)
        nr = (struct.unpack("<I", uc.mem_read(pc - 4, 4))[0] & 0xFFFFFF) - 0x900000
        name = {8: "creat", 6: "close", 10: "unlink"}.get(nr, f"nr{nr}")
        r0 = uc.reg_read(UC_ARM_REG_R0)
        if name in ("creat", "unlink"):
            self.calls.append((name, self._cstr(r0).decode()))
            uc.reg_write(UC_ARM_REG_R0, 3 if name == "creat" else 0)
        else:
            self.calls.append((name, r0) if name == "close" else (name,))
            uc.reg_write(UC_ARM_REG_R0, 0)

    def go(self):
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, STACK + 0x8000)
        uc.reg_write(UC_ARM_REG_R0, CONN)
        uc.reg_write(UC_ARM_REG_R1, self.conn_priv)
        uc.reg_write(UC_ARM_REG_LR, RET)
        uc.emu_start(CAVE, RET, count=4000)
        return self.calls


def kinds(calls):
    return [c[0] for c in calls]


def scenario(label, run, expect_kinds, checks=lambda c: []):
    calls = run.go()
    print(f"\n--- {label} ---")
    for c in calls:
        print("   ", c)
    ok = kinds(calls) == expect_kinds
    print(("  PASS " if ok else "  FAIL ") + f"call sequence == {expect_kinds}")
    for desc, cond in checks(calls):
        print(("  PASS " if cond else "  FAIL ") + desc)
        ok = ok and cond
    return ok


def main() -> int:
    r = []

    r.append(scenario(
        "fast-path: connection priv>2, enable=1 -> ON",
        Run(3, enable=b"1"),
        ["get_query_param", "creat", "close", "status_responder"],
        lambda c: [("no re-auth (straight to enable)", c[0][1] == "enable"),
                   ("creat sentinel", c[1][1] == "/tmp/run/nsh.on")]))

    r.append(scenario(
        "re-auth: cam_user absent -> reject",
        Run(1, cam_user=False),
        ["get_query_param", "not_authorized"],
        lambda c: [("queried cam_user", c[0][1] == "cam_user")]))

    r.append(scenario(
        "re-auth: authenticate=1 (not admin) -> reject",
        Run(1, auth_ret=1),
        ["get_query_param", "get_query_param", "conn_info", "authenticate", "not_authorized"]))

    r.append(scenario(
        "re-auth: admin (auth=3), enable=1 -> ON",
        Run(1, auth_ret=3, enable=b"1"),
        ["get_query_param", "get_query_param", "conn_info", "authenticate",
         "get_query_param", "creat", "close", "status_responder"],
        lambda c: [("authenticate got cam_user/cam_pwd", c[3][1] == "admin" and c[3][2] == "secret"),
                   ("creat sentinel", c[5][1] == "/tmp/run/nsh.on"),
                   ("200 OK ok.", c[7][2] == 200 and c[7][4] == "ok.")]))

    r.append(scenario(
        "re-auth: admin, enable=0 -> OFF",
        Run(1, auth_ret=3, enable=b"0"),
        ["get_query_param", "get_query_param", "conn_info", "authenticate",
         "get_query_param", "unlink", "status_responder"],
        lambda c: [("unlink sentinel", c[5][1] == "/tmp/run/nsh.on")]))

    r.append(scenario(
        "re-auth: admin, no enable param -> ack only",
        Run(1, auth_ret=3, enable=None),
        ["get_query_param", "get_query_param", "conn_info", "authenticate",
         "get_query_param", "status_responder"],
        lambda c: [("200 OK, no fs change", c[5][2] == 200)]))

    print()
    if all(r):
        print("EMULATION VALIDATED — daemon_toggle handler behaves as designed")
        return 0
    print("FAILED — handler behaviour does not match the design")
    return 1


if __name__ == "__main__":
    sys.exit(main())
