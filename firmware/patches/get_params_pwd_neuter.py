"""Patch /bin/camera so get_params.cgi emits empty strings for EVERY credential field.

Each leaked field in get_params.cgi is emitted by the same escape-loop pattern:

    LDRSB r3, [val_ptr]    ; first byte of the value      <-- patch target
    CMP   r3, r6 (==0)     ; empty-string check
    BEQ   <close>          ; fast path: emit "';\n"
    ...byte-escape loop...

Replacing the first LDRSB with `MOV r3, #0` (0xe3a03000) forces the empty path every
time, so the field always renders as `''`. r6 is 0 at the check (unset fields already
emit '' in stock firmware), so this is safe. Stored credentials are untouched — only
the CGI output is neutered, so authentication keeps working.

Site map verified with Capstone against camera.raw; see docs/firmware-re.md Task #12.
Proven on the live camera 2026-06-07 (user/dev rows flashed first; full set here).
"""

MOV_R3_0 = bytes.fromhex("0030a0e3")  # MOV r3, #0

# (offset, field, original 4 LE bytes that must be present)
PATCHES = [
    (0x28fd4, "user1-8_pwd",  bytes.fromhex("d030d4e1")),  # LDRSB r3,[r4]
    (0x292e8, "dev2-9_pwd",   bytes.fromhex("d43096e1")),  # LDRSB r3,[r6,r4]
    (0x29854, "wifi_key1",    bytes.fromhex("d030d4e1")),  # LDRSB r3,[r4]
    (0x298e4, "wifi_key2",    bytes.fromhex("d030d1e1")),  # LDRSB r3,[r1]
    (0x29974, "wifi_key3",    bytes.fromhex("d030d1e1")),  # LDRSB r3,[r1]
    (0x29a00, "wifi_key4",    bytes.fromhex("d030d2e1")),  # LDRSB r3,[r2]
    (0x29b40, "wifi_wpa_psk", bytes.fromhex("d030d5e1")),  # LDRSB r3,[r5]
    (0x29c94, "pppoe_pwd",    bytes.fromhex("d030d2e1")),  # LDRSB r3,[r2]
    (0x29df0, "ddns_pwd",     bytes.fromhex("d030d1e1")),  # LDRSB r3,[r1]
    (0x2a134, "mail_pwd",     bytes.fromhex("d030d1e1")),  # LDRSB r3,[r1]
    (0x2a5fc, "ftp_pwd",      bytes.fromhex("d030d1e1")),  # LDRSB r3,[r1]
]


def apply(payload: bytes) -> bytes:
    buf = bytearray(payload)
    for off, field, expected in PATCHES:
        actual = bytes(buf[off:off + 4])
        if actual != expected:
            raise RuntimeError(
                f"patch site mismatch for {field} at 0x{off:x}: "
                f"expected {expected.hex()} got {actual.hex()} (wrong firmware version?)"
            )
        buf[off:off + 4] = MOV_R3_0
    return bytes(buf)
