#!/usr/bin/env python3
"""Build the admin-toggleable-shell DEBUG firmware (off by default). DRY RUN — does not flash.

Layers onto the eu456 base, in order:
  1. /bin/camera  <- all_fixes.apply (get_params + factory_ddns_pwd neuter, *.myfoscam.org ->
     127.0.0.1) THEN daemon_toggle.apply (set_msn.cgi BL retarget @0x27468 + injected handler in
     the dead MSN-SOAP cave @0x3c914). Re-gzipped into a fresh BFLT.
  2. /bin/nshell  <- nshell/nshell.bflt: the SENTINEL-GATED bind shell. It binds :9999 only while
     /tmp/run/nsh.on exists and stops within ~1-2 s once it's removed (reliable OFF). No nsd, no
     vfork — nsd's poll-loop vfork-spawn proved unreliable on this no-MMU kernel, so the gating
     logic moved into nshell itself, launched directly by init (the proven-reliable path).
  3. /bin/init    <- add `/bin/nshell &` right after `camera&`.

Then recompute the comp_firmware_checksum trailer and emit a flashable BNEG bin to /tmp.

This build leaves the shell OFF at every boot: /tmp is ramfs, so the sentinel is absent after each
reboot, and nshell won't bind until an admin toggles it on via set_msn.cgi?enable=1. Re-flash the
stock eu456 bin (or the all_fixes-only build) to remove the feature entirely.

STOP POINT: this script writes the artifact and self-verifies. It never uploads. Flashing is a
separate, explicit, user-initiated step (upload_firmware.py).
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
import daemon_toggle
from emulate_validator import Validator

ORIG = HERE / "eu456-extract/System firmware/lr_cmos_11_37_2_65_63To65.bin"
NSHELL = HERE / "nshell/nshell.bflt"
OUT = Path("/tmp/fw_daemon_toggle.bin")


def main() -> int:
    orig = ORIG.read_bytes()
    bneg = bneg_pack.parse(orig)
    rfs = romfs_pack.parse(bneg["romfs"])

    # 1. security patches + daemon-toggle hook on /bin/camera
    cam = romfs_pack.find_entry(rfs, "/bin/camera")
    bf = bflt_pack.parse(cam["data"])
    patched = daemon_toggle.apply(all_fixes.apply(bf["payload"]))
    diffs = sum(1 for a, b in zip(bf["payload"], patched) if a != b)
    print(f"[1] camera payload patched: {diffs} byte diffs (all_fixes + daemon_toggle)")
    romfs_pack.replace_file(rfs, "/bin/camera", bflt_pack.build_from_payload(bf, patched))

    # 2. add the sentinel-gated bind shell
    nshell = NSHELL.read_bytes()
    romfs_pack.add_file(rfs, "/bin", "nshell", nshell, executable=True)
    print(f"[2] added /bin/nshell ({len(nshell)} B)")

    # 3. patch init to launch nshell directly (it self-gates on /tmp/run/nsh.on)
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
    ns_e = romfs_pack.find_entry(prf, "/bin/nshell")
    print(f"/bin/nshell present: {ns_e is not None}  bytes match: {ns_e and ns_e['data'] == nshell}")
    pin = romfs_pack.find_entry(prf, "/bin/init")
    print(f"/bin/init has '/bin/nshell &': {b'/bin/nshell &' in pin['data']}")
    pcam = bflt_pack.parse(romfs_pack.find_entry(prf, "/bin/camera")["data"])["payload"]
    print(f"camera get_params patch present: {pcam[0x28fd4:0x28fd8].hex() == '0030a0e3'}")
    print(f"camera ddns host neutered: {pcam[0xc92f0:0xc92f9] == b'127.0.0.1'}")
    print(f"daemon_toggle BL retarget present: {pcam[0x27468:0x2746c] == daemon_toggle.HOOK_RETARGET}")
    spliced = pcam[0x3c914:0x3c914 + len(daemon_toggle._handler())] == daemon_toggle._handler()
    print(f"daemon_toggle handler spliced: {spliced}")
    s = sum(struct.unpack('>128I', pb['romfs'][:512])) & 0xFFFFFFFF
    print(f"ROMFS header checksum valid: {s == 0}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
