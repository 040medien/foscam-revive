#!/usr/bin/env python3
"""Build a TEMPORARY DEBUG firmware: all security patches + a LAN bind-shell.

Layers onto the eu456 base, in order:
  1. /bin/camera  <- all_fixes.apply (get_params + factory_ddns_pwd neuter, *.myfoscam.org
     phone-home -> 127.0.0.1), re-gzipped into a fresh BFLT.
  2. /bin/nshell  <- new file: the ARM bind shell (nshell/nshell.bflt), TCP *:9999 -> /bin/sh.
  3. /bin/init    <- add `/bin/nshell &` right after `camera&` so the shell daemon starts
     at boot. Safe-failure: if nshell can't exec, init continues and `camera` still runs.

Then recompute the comp_firmware_checksum trailer and emit a flashable BNEG bin.

WARNING: this build exposes an UNAUTHENTICATED root shell on the LAN (port 9999). It is a
debug build for a VLAN-isolated camera only. Re-flash the stock eu456 bin to remove it.
"""

import hashlib
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "patches"))

import bneg_pack
import romfs_pack
import bflt_pack
import all_fixes
from emulate_validator import Validator

ORIG = HERE / "eu456-extract/System firmware/lr_cmos_11_37_2_65_63To65.bin"
NSHELL = HERE / "nshell/nshell.bflt"
OUT = Path("/tmp/fw_debug.bin")


def main() -> int:
    orig = ORIG.read_bytes()
    bneg = bneg_pack.parse(orig)
    rfs = romfs_pack.parse(bneg["romfs"])

    # 1. security patches on /bin/camera
    cam = romfs_pack.find_entry(rfs, "/bin/camera")
    bf = bflt_pack.parse(cam["data"])
    patched = all_fixes.apply(bf["payload"])
    diffs = sum(1 for a, b in zip(bf["payload"], patched) if a != b)
    print(f"[1] camera payload patched: {diffs} byte diffs (all_fixes)")
    romfs_pack.replace_file(rfs, "/bin/camera", bflt_pack.build_from_payload(bf, patched))

    # 2. add the bind shell
    nshell = NSHELL.read_bytes()
    romfs_pack.add_file(rfs, "/bin", "nshell", nshell, executable=True)
    print(f"[2] added /bin/nshell ({len(nshell)} B)")

    # 3. patch init to launch it
    init = romfs_pack.find_entry(rfs, "/bin/init")
    new_init = init["data"].replace(b"camera&\n", b"camera&\n/bin/nshell &\n", 1)
    if new_init == init["data"]:
        print("ERROR: init anchor 'camera&\\n' not found")
        return 1
    romfs_pack.replace_file(rfs, "/bin/init", new_init)
    print(f"[3] patched /bin/init:\n----\n{new_init.decode('latin-1')}----")

    # rebuild ROMFS -> BNEG, then fix the trailer
    new_romfs = romfs_pack.build(rfs)
    stub = bneg_pack.build(bneg["version"], bneg["minor"], bneg["zip"], new_romfs, bneg["trailer"])
    bsum = sum(stub[:-8]) & 0xFFFFFFFF
    trailer = Validator().trailer(bsum)
    final = bneg_pack.build(bneg["version"], bneg["minor"], bneg["zip"], new_romfs, trailer)
    OUT.write_bytes(final)
    print(f"\nwrote {OUT}: {len(final)} B  trailer={trailer.hex(' ', 1)}  "
          f"sha={hashlib.sha256(final).hexdigest()[:16]}")

    # ---- verification ----
    print("\n--- verify ---")
    pb = bneg_pack.parse(final)
    print(f"kernel ZIP identical to stock: {pb['zip'] == bneg['zip']}")
    prf = romfs_pack.parse(pb["romfs"])
    ns = romfs_pack.find_entry(prf, "/bin/nshell")
    print(f"/bin/nshell present: {ns is not None}  bytes match: {ns and ns['data'] == nshell}")
    pin = romfs_pack.find_entry(prf, "/bin/init")
    print(f"/bin/init has nshell line: {b'/bin/nshell &' in pin['data']}")
    pcam = bflt_pack.parse(romfs_pack.find_entry(prf, "/bin/camera")["data"])
    print(f"camera get_params patch present: {pcam['payload'][0x28fd4:0x28fd8].hex() == '0030a0e3'}")
    print(f"camera ddns host neutered: {pcam['payload'][0xc92f0:0xc92f9] == b'127.0.0.1'}")
    s = sum(struct.unpack('>128I', pb['romfs'][:512])) & 0xFFFFFFFF
    print(f"ROMFS header checksum valid: {s == 0}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
