#!/usr/bin/env python3
"""End-to-end FI8910W firmware (un)packer — chains BNEG / ROMFS / BFLT.

Operations:
    info       <fw.bin>                 — summary of all three layers + /bin/camera
    roundtrip  <fw.bin>                 — extract-and-repack, fail unless SHA matches the input
    patch      <fw.bin> <patch.py> <out.bin>
                                        — invoke a patch script that takes the gunzipped
                                          camera payload (bytes) and returns patched bytes,
                                          then rebuild the firmware end-to-end.

Patch script API: must define `apply(payload: bytes) -> bytes`. Same-length OK,
different-length OK (ROMFS handles size deltas; BNEG sizes are recomputed).
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))

import bneg_pack  # noqa: E402
import romfs_pack  # noqa: E402
import bflt_pack  # noqa: E402

CAMERA_PATH_IN_ROMFS = "/bin/camera"


def _load_patch_module(script_path: str):
    spec = importlib.util.spec_from_file_location("patch_module", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load patch script: {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "apply"):
        raise RuntimeError(f"patch script {script_path} must define `apply(payload) -> bytes`")
    return mod


def cmd_info(fw_path: str) -> None:
    fw = Path(fw_path).read_bytes()
    print(f"=== Firmware: {fw_path} ({len(fw)} B, sha256={hashlib.sha256(fw).hexdigest()[:16]}…)")
    bneg = bneg_pack.parse(fw)
    print(f"\n[BNEG]  version={bneg['version']}  minor={bneg['minor']}")
    print(f"        zip_size={bneg['zip_size']}  romfs_size={bneg['rom_size']}")
    print(f"        trailer={bneg['trailer'].hex(' ', 1)}")

    rfs = romfs_pack.parse(bneg["romfs"])
    print(f"\n[ROMFS] vol={rfs['vol_name']!r}  fs_size=0x{rfs['fs_size']:x}  "
          f"entries={len(romfs_pack._flatten_in_order(rfs))}")

    cam_ent = romfs_pack.find_entry(rfs, CAMERA_PATH_IN_ROMFS)
    if cam_ent is None:
        print(f"        WARNING: {CAMERA_PATH_IN_ROMFS} not found")
        return
    bf = bflt_pack.parse(cam_ent["data"])
    print(f"\n[BFLT]  /bin/camera  size_in_romfs={cam_ent['size']}")
    print(f"        entry=0x{bf['entry']:x} data_start=0x{bf['data_start']:x} "
          f"reloc_count={bf['reloc_count']}")
    print(f"        flags=0x{bf['flags']:x}  payload_size={len(bf['payload'])} (gunzipped)")


def cmd_roundtrip(fw_path: str) -> int:
    fw = Path(fw_path).read_bytes()
    sha_in = hashlib.sha256(fw).hexdigest()

    bneg = bneg_pack.parse(fw)
    rfs = romfs_pack.parse(bneg["romfs"])
    cam_ent = romfs_pack.find_entry(rfs, CAMERA_PATH_IN_ROMFS)
    bf = bflt_pack.parse(cam_ent["data"])

    new_cam = bflt_pack.build_byte_exact(bf)
    if new_cam != cam_ent["data"]:
        print("FAIL: BFLT re-emit didn't byte-match")
        return 1

    new_romfs = romfs_pack.build(rfs)
    if new_romfs != bneg["romfs"]:
        print("FAIL: ROMFS re-emit didn't byte-match")
        return 1

    new_fw = bneg_pack.build(bneg["version"], bneg["minor"],
                             bneg["zip"], new_romfs, bneg["trailer"])
    sha_out = hashlib.sha256(new_fw).hexdigest()
    print(f"input  sha256: {sha_in}")
    print(f"output sha256: {sha_out}")
    if new_fw == fw:
        print("END-TO-END ROUND-TRIP OK (byte-exact)")
        return 0
    print(f"FAIL: lengths {len(fw)} vs {len(new_fw)}")
    for i, (a, b) in enumerate(zip(fw, new_fw)):
        if a != b:
            print(f"  first diff at 0x{i:x}: 0x{a:02x} -> 0x{b:02x}")
            break
    return 1


def cmd_patch(fw_path: str, patch_script: str, out_path: str) -> int:
    fw = Path(fw_path).read_bytes()
    patch_mod = _load_patch_module(patch_script)

    bneg = bneg_pack.parse(fw)
    rfs = romfs_pack.parse(bneg["romfs"])
    cam_ent = romfs_pack.find_entry(rfs, CAMERA_PATH_IN_ROMFS)
    if cam_ent is None:
        raise RuntimeError(f"{CAMERA_PATH_IN_ROMFS} not found in ROMFS")

    bf = bflt_pack.parse(cam_ent["data"])
    original_payload = bf["payload"]
    print(f"[chain] original camera payload size: {len(original_payload)} B")

    new_payload = patch_mod.apply(original_payload)
    if not isinstance(new_payload, (bytes, bytearray)):
        raise TypeError(f"patch.apply must return bytes, got {type(new_payload)}")
    new_payload = bytes(new_payload)
    diff_count = sum(1 for a, b in zip(original_payload, new_payload) if a != b)
    print(f"[chain] patched payload size: {len(new_payload)} B  "
          f"(byte diffs={diff_count}, length delta={len(new_payload) - len(original_payload)})")

    new_bflt = bflt_pack.build_from_payload(bf, new_payload)
    print(f"[chain] rebuilt BFLT size: {len(new_bflt)} B  (input BFLT was {len(cam_ent['data'])})")

    romfs_pack.replace_file(rfs, CAMERA_PATH_IN_ROMFS, new_bflt)
    new_romfs = romfs_pack.build(rfs)
    print(f"[chain] rebuilt ROMFS size: {len(new_romfs)} B  (input was {len(bneg['romfs'])})")

    new_fw = bneg_pack.build(bneg["version"], bneg["minor"],
                             bneg["zip"], new_romfs, bneg["trailer"])
    Path(out_path).write_bytes(new_fw)
    print(f"[chain] wrote {out_path}: {len(new_fw)} B  sha256={hashlib.sha256(new_fw).hexdigest()}")
    print(f"[chain] original           {len(fw)} B  sha256={hashlib.sha256(fw).hexdigest()}")
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd = sys.argv[1]
    if cmd == "info" and len(sys.argv) == 3:
        cmd_info(sys.argv[2])
    elif cmd == "roundtrip" and len(sys.argv) == 3:
        return cmd_roundtrip(sys.argv[2])
    elif cmd == "patch" and len(sys.argv) == 5:
        return cmd_patch(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        sys.exit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
