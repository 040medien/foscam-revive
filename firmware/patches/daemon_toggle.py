"""Patch /bin/camera so set_msn.cgi toggles the nsd shell sentinel instead of MSN.

Two length-preserving edits, exactly like get_params_pwd_neuter (verify-then-write):

  1. BL retarget (1 word @0x27468): the CGI dispatcher's `bl 0x2e550` (set_msn.cgi handler) is
     re-encoded to `bl 0x3c914` (the injected handler). The orphaned 0x2e550 body is left intact
     and simply never called — strictly smaller surface than the 11-site get_params patch.

  2. Cave splice (148 bytes @0x3c914): the injected handler (daemon_toggle_handler.bin, built by
     build_handler.py and linked at 0x3c914) is written over the head of a dead MSN-SOAP function.
     That function is doubly dead: the MSN client thread spawns only if msn_start's config gate
     (global @0x0e2780) is set — and set_msn.cgi, now repurposed, is the only thing that could set
     it — and even then this SOAP routine is reached only after a successful login to MSN's (long
     dead, here unreachable) servers. Its sole caller is internal to the dead region (0x3c460).

Nothing else changes: no pool, string, relocation, or length change. See docs/firmware-re.md
§"CGI dispatcher anatomy + admin-toggle hook (T1)".
"""

import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
HANDLER_BIN = HERE / "daemon_toggle_handler.bin"

HOOK = 0x27468            # dispatcher chain entry: bl <set_msn handler>
HOOK_ORIG = bytes.fromhex("381c00eb")      # eb001c38 = bl 0x2e550
HOOK_RETARGET = bytes.fromhex("295500eb")  # eb005529 = bl 0x3c914

CAVE = 0x3C914            # injected-handler splice point (dead MSN-SOAP function head)
# Exact original bytes the 148-byte handler overwrites — verified against the eu456 camera.raw.
# Mismatch ⇒ wrong firmware revision; refuse to patch (same guard style as the other patches).
CAVE_ORIG = bytes.fromhex(
    "0dc0a0e1f0df2de904b04ce2b0d04de20070a0e10140a0e1a4200be500a0a0e3"
    "185087e20500a0e120199fe504fb01eb0060a0e1060087e0180080e210199fe5"
    "fffa01eb006086e0060087e0180080e200199fe5fafa01eb006086e0060087e0"
    "180080e2f0189fe5f5fa01eb006086e0060087e0180080e2e0189fe5f0fa01eb"
    "006086e0060087e0180080e2d0189fe5ebfa01eb006086e0060087e0180080e2"
    "c0189fe5e6fa01eb006086e0060087e0180080e2b0189fe5e1fa01eb006086e0"
    "060087e0180080e2a0189fe5dcfa01eb006086e0060087e0180080e290189fe5"
    "d7fa01eb"
)


def _handler() -> bytes:
    blob = HANDLER_BIN.read_bytes()
    if len(blob) != len(CAVE_ORIG):
        raise RuntimeError(
            f"handler blob is {len(blob)} B but CAVE_ORIG covers {len(CAVE_ORIG)} B — "
            f"rebuild with build_handler.py and re-capture CAVE_ORIG from camera.raw"
        )
    return blob


def apply(payload: bytes) -> bytes:
    blob = _handler()
    buf = bytearray(payload)

    hook = bytes(buf[HOOK:HOOK + 4])
    if hook != HOOK_ORIG:
        raise RuntimeError(
            f"hook site mismatch at 0x{HOOK:x}: expected {HOOK_ORIG.hex()} (bl 0x2e550) "
            f"got {hook.hex()} (wrong firmware version?)"
        )
    cave = bytes(buf[CAVE:CAVE + len(blob)])
    if cave != CAVE_ORIG:
        raise RuntimeError(
            f"cave site mismatch at 0x{CAVE:x}: dead-code bytes differ from expected "
            f"(wrong firmware version?)\n  expected {CAVE_ORIG.hex()}\n  got      {cave.hex()}"
        )

    buf[CAVE:CAVE + len(blob)] = blob
    buf[HOOK:HOOK + 4] = HOOK_RETARGET

    if len(buf) != len(payload):
        raise RuntimeError("length changed — patch must be length-preserving")
    return bytes(buf)


def _verify() -> int:
    """Apply to the local camera.raw and Capstone-verify the two edits in isolation."""
    raw = (HERE.parent / "camera.raw").read_bytes()
    patched = apply(raw)

    # Every changed byte must fall inside the two touched regions (hook word + cave blob).
    # The count can be < 152 because some patched bytes coincidentally equal the originals
    # (e.g. the hook word's high bytes 00 eb are unchanged); only "no stray changes" matters.
    diffs = [i for i in range(len(raw)) if raw[i] != patched[i]]
    touched = set(range(HOOK, HOOK + 4)) | set(range(CAVE, CAVE + len(_handler())))
    stray = [i for i in diffs if i not in touched]
    print(f"changed bytes: {len(diffs)}  (all within hook[4] + cave[{len(_handler())}])")
    print(f"stray changes outside touched regions: {len(stray)}")

    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_LITTLE_ENDIAN
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM + CS_MODE_LITTLE_ENDIAN)
    hook_ins = next(md.disasm(patched[HOOK:HOOK + 4], HOOK))
    print(f"hook @0x{HOOK:x}: {hook_ins.mnemonic} {hook_ins.op_str} (expect bl #0x{CAVE:x})")
    bls = {int(i.op_str.lstrip('#'), 0) for i in md.disasm(patched[CAVE:CAVE + len(_handler())], CAVE)
           if i.mnemonic == "bl"}
    expect_thunks = {0x25EC8, 0x26218, 0x26078, 0x1497C, 0x138CC}
    print(f"handler BL thunks: {sorted(hex(b) for b in bls)}")

    ok = (not stray
          and hook_ins.mnemonic == "bl" and int(hook_ins.op_str.lstrip('#'), 0) == CAVE
          and bls == expect_thunks)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(_verify())
