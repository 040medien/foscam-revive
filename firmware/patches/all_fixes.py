"""Combined on-device patch: get_params credential neuter + *.myfoscam.org phone-home neuter.

Applies, in one firmware build:
  1. The 11 get_params.cgi credential-field neuters (see get_params_pwd_neuter.py).
  2. DDNS phone-home neuter: rewrite the two hardcoded *.myfoscam.org hostnames so the
     factory DDNS client can never reach Foscam's servers.

DDNS detail: camera.raw has two hardcoded hosts used as gethostbyname() targets —
  - 0xc92f0 "ddns.myfoscam.org" (factory DDNS update via twupdate.aspx?...&acod=)
  - 0xc975c "www.myfoscam.org"
Both feed `bl 0xbceac` (gethostbyname); a NULL result branches to the error path with
no connection. We overwrite each in place with "127.0.0.1" (NUL-padded to the original
length): the resolver either returns loopback (request hits the camera's own webserver,
never leaving the device) or fails (clean abort). Either way: no external phone-home.
Offsets/lengths preserved, so no pool or relocation changes.
"""

import get_params_pwd_neuter as _gp

MOV_R3_0 = bytes.fromhex("0030a0e3")  # MOV r3, #0

# (offset, original hostname bytes) — overwritten with 127.0.0.1, NUL-padded to len.
DDNS_HOSTS = [
    (0xc92f0, b"ddns.myfoscam.org"),
    (0xc975c, b"www.myfoscam.org"),
]
REDIRECT = b"127.0.0.1"

# get_factory_ddns.cgi leaks factory_ddns_pwd in plaintext — same escape-loop pattern
# as the get_params fields (first-byte LDRSB -> MOV r3,#0 forces the empty fast path).
FACTORY_DDNS_PWD = [
    (0x336c4, "factory_ddns_pwd", bytes.fromhex("d030d1e1")),  # LDRSB r3,[r1]
]


def apply(payload: bytes) -> bytes:
    buf = bytearray(payload)

    # 1. get_params credential neuter (reuse the verified 11-site map) + factory_ddns_pwd
    for off, field, expected in _gp.PATCHES + FACTORY_DDNS_PWD:
        actual = bytes(buf[off:off + 4])
        if actual != expected:
            raise RuntimeError(
                f"credential patch mismatch for {field} at 0x{off:x}: "
                f"expected {expected.hex()} got {actual.hex()}"
            )
        buf[off:off + 4] = MOV_R3_0

    # 2. DDNS phone-home neuter
    for off, host in DDNS_HOSTS:
        actual = bytes(buf[off:off + len(host)])
        if actual != host:
            raise RuntimeError(
                f"DDNS host mismatch at 0x{off:x}: expected {host!r} got {actual!r}"
            )
        replacement = REDIRECT.ljust(len(host), b"\x00")  # NUL-pad to original length
        buf[off:off + len(host)] = replacement

    return bytes(buf)
