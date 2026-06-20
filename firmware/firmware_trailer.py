#!/usr/bin/env python3
"""Compute the 8-byte trailer the FI8910W's `upgrade_firmware.cgi` validator expects.

The validator at camera.raw:0x7504 implements:

    bsum  = sum(body_bytes) mod 2**32          # body = everything except the last 8 trailer bytes
    chk1  = (50997 * bsum + 0x4ae)          mod 2**32
    chk2  = ((1671075937 * bsum + 0x25756ce) ^ 0x13b09ad8)  mod 2**32
    (L,R) = blowfish_encrypt(chk1, chk2, key="pingbangball-18-vinda")
    trailer = struct.pack("<II", L, R)

Reference vector (eu456 firmware):
    bsum = 0x0dea28ba  →  trailer = 05 42 2a 14 e9 3a ba 08

The S-box initial values are loaded directly from camera.raw (offsets 0xc7c04..0xc8c04)
to guarantee bit-exact agreement with the camera, in case the OEM tweaked them.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path


# OEM deviation from standard Blowfish: the P-array initial values are ALL ZERO,
# not the usual pi-digit constants. After zero-init the standard key XOR proceeds.
P_INIT = [0] * 18


def _load_sboxes() -> list[list[int]]:
    cam_raw = Path(__file__).resolve().parent / "camera.raw"
    if not cam_raw.exists():
        raise FileNotFoundError(
            f"need {cam_raw} for Blowfish S-box init "
            f"(run firmware/bflt_extract.py rootfs/bin/camera firmware/camera.raw)"
        )
    data = cam_raw.read_bytes()
    sboxes: list[list[int]] = []
    for off in (0xc7c04, 0xc8004, 0xc8404, 0xc8804):
        sboxes.append(list(struct.unpack("<256I", data[off:off + 1024])))
    return sboxes


def _f(x: int, S: list[list[int]]) -> int:
    a = (x >> 24) & 0xFF
    b = (x >> 16) & 0xFF
    c = (x >> 8) & 0xFF
    d = x & 0xFF
    return ((((S[0][a] + S[1][b]) & 0xFFFFFFFF) ^ S[2][c]) + S[3][d]) & 0xFFFFFFFF


def _encrypt_block(P: list[int], S: list[list[int]], L: int, R: int) -> tuple[int, int]:
    """16-round Blowfish encrypt. Paired-round form (no explicit swap) — matches the
    reference `blowfish` and pycryptodome packages, with output order (R^P[17], L^P[16])."""
    L &= 0xFFFFFFFF
    R &= 0xFFFFFFFF
    for pair in range(8):
        L = (L ^ P[2 * pair]) & 0xFFFFFFFF
        R = (R ^ _f(L, S)) & 0xFFFFFFFF
        R = (R ^ P[2 * pair + 1]) & 0xFFFFFFFF
        L = (L ^ _f(R, S)) & 0xFFFFFFFF
    return (R ^ P[17]) & 0xFFFFFFFF, (L ^ P[16]) & 0xFFFFFFFF


def _key_schedule(key_bytes: bytes) -> tuple[list[int], list[list[int]]]:
    P = list(P_INIT)
    S = _load_sboxes()
    klen = len(key_bytes)
    j = 0
    for i in range(18):
        k = 0
        for _ in range(4):
            k = ((k << 8) | key_bytes[j]) & 0xFFFFFFFF
            j = (j + 1) % klen
        P[i] = (P[i] ^ k) & 0xFFFFFFFF
    L = R = 0
    for i in range(0, 18, 2):
        L, R = _encrypt_block(P, S, L, R)
        P[i] = L
        P[i + 1] = R
    for sbox in range(4):
        for i in range(0, 256, 2):
            L, R = _encrypt_block(P, S, L, R)
            S[sbox][i] = L
            S[sbox][i + 1] = R
    return P, S


_KEY = b"pingbangball-18-vinda"
_POLY_CHK1 = 50997
_POLY_CHK2 = 1671075937
_ADD_CHK1 = 0x4ae
_ADD_CHK2 = 0x25756ce
_XOR_CHK2 = 0x13b09ad8  # bytes `d8 9a b0 13` at camera.raw:0x7618, LE-decoded (non-relocated pool entry)


def compute_trailer(body_byte_sum: int) -> bytes:
    bsum = body_byte_sum & 0xFFFFFFFF
    chk1 = (_POLY_CHK1 * bsum + _ADD_CHK1) & 0xFFFFFFFF
    chk2 = ((_POLY_CHK2 * bsum + _ADD_CHK2) ^ _XOR_CHK2) & 0xFFFFFFFF
    P, S = _key_schedule(_KEY)
    L, R = _encrypt_block(P, S, chk1, chk2)
    return struct.pack("<II", L, R)


def trailer_for_body(body: bytes) -> bytes:
    return compute_trailer(sum(body) & 0xFFFFFFFF)


def _self_test() -> int:
    expected = bytes.fromhex("05422a14e93aba08")
    got = compute_trailer(0x0dea28ba)
    print(f"input byte-sum:  0x0dea28ba")
    print(f"expected trailer: {expected.hex(' ', 1)}")
    print(f"computed trailer: {got.hex(' ', 1)}")
    if got == expected:
        print("SELF-TEST PASS — algorithm matches the camera's validator")
        return 0
    print("SELF-TEST FAIL — implementation does not match the camera's algorithm")
    return 1


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cmd = sys.argv[1]
    if cmd == "test":
        return _self_test()
    if cmd == "compute" and len(sys.argv) == 3:
        bsum = int(sys.argv[2], 0)
        t = compute_trailer(bsum)
        print(f"byte_sum=0x{bsum:08x}  trailer={t.hex(' ', 1)}")
        return 0
    if cmd == "file" and len(sys.argv) == 3:
        body = Path(sys.argv[2]).read_bytes()
        body_no_tail = body[:-8] if len(body) > 8 else body
        bsum = sum(body_no_tail) & 0xFFFFFFFF
        t = compute_trailer(bsum)
        print(f"body_size={len(body_no_tail)}  byte_sum=0x{bsum:08x}  trailer={t.hex(' ', 1)}")
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
