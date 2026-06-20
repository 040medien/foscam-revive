#!/usr/bin/env python3
"""Upload a firmware .bin to FI8910W's `/upgrade_firmware.cgi`.

CRITICAL — read before running:

  - This is NOT the same endpoint as the Web-UI swap (`/upgrade_htmls.cgi`).
    `/upgrade_firmware.cgi` flashes the FULL kernel/userspace via the OEM's BNEG
    container. A malformed-but-trailer-accepted bin will brick the device.
  - The camera's `comp_firmware_checksum` validates the 8-byte trailer against
    the body byte sum BEFORE flashing. If the trailer is wrong, the camera
    returns "error: error checksum" and deletes `/swap/firmware.bin` — no flash,
    no brick. This is the safe failure mode we depend on while iterating.
  - Have the original `lr_cmos_11_37_2_65_63To65.bin` ready for rollback in case
    a malformed upload still passes validation (the recovery would be re-uploading
    the original).

Usage:
    upload_firmware.py <bin> --host <ip> --user <admin> --pass <pwd> [--dry-run]

The script prints the camera's response verbatim, then probes /get_status.cgi
to confirm the device is still reachable (helps detect post-flash bricking).
"""

from __future__ import annotations

import argparse
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def upload(bin_path: Path, host: str, user: str, pwd: str, *, dry_run: bool = False) -> int:
    qs = urllib.parse.urlencode({"user": user, "pwd": pwd})
    url = f"http://{host}/upgrade_firmware.cgi?{qs}"

    boundary = "----foscamReviveFwBoundary8a3b"
    body = bytearray()
    body += f"--{boundary}\r\n".encode()
    body += (f'Content-Disposition: form-data; name="file"; '
             f'filename="{bin_path.name}"\r\n').encode()
    body += b"Content-Type: application/octet-stream\r\n\r\n"
    body += bin_path.read_bytes()
    body += f"\r\n--{boundary}--\r\n".encode()

    redacted = url.replace(pwd, "***") if pwd else url
    print(f"target:    {redacted}")
    print(f"file:      {bin_path} ({bin_path.stat().st_size} bytes)")
    print(f"body size: {len(body)} bytes")
    if dry_run:
        print("--dry-run set, not actually uploading.")
        return 0

    print(f"uploading…")
    req = urllib.request.Request(
        url, data=bytes(body), method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            elapsed = time.time() - t0
            print(f"HTTP {resp.status} {resp.reason}  ({elapsed:.1f}s)")
            body_text = resp.read().decode("latin-1", "replace")
            print("--- response body ---")
            print(body_text)
            print("--- end ---")
    except urllib.error.HTTPError as e:
        elapsed = time.time() - t0
        print(f"HTTP error {e.code} {e.reason}  ({elapsed:.1f}s)")
        print(e.read().decode("latin-1", "replace"))
        return 1
    except Exception as e:
        elapsed = time.time() - t0
        print(f"upload failed after {elapsed:.1f}s: {type(e).__name__}: {e}")
        return 1

    # Liveness check
    print(f"\nchecking liveness via /get_status.cgi …")
    status_url = f"http://{host}/get_status.cgi?{qs}"
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(status_url, timeout=10) as r:
                text = r.read().decode("latin-1", "replace")
                if "var sys_ver=" in text or "var app_ver=" in text:
                    print(f"  attempt {attempt}: ALIVE")
                    return 0
                print(f"  attempt {attempt}: unexpected body")
        except Exception as e:
            print(f"  attempt {attempt}: unreachable ({type(e).__name__}: {e})")
        time.sleep(2)
    print("device unreachable after upload — investigate before further action")
    return 2


def main() -> int:
    p = argparse.ArgumentParser(prog="upload_firmware.py")
    p.add_argument("bin", type=Path)
    p.add_argument("--host", required=True)
    p.add_argument("--user", required=True)
    p.add_argument("--pass", dest="pwd", required=True)
    p.add_argument("--dry-run", action="store_true",
                   help="Print what would be sent without uploading")
    args = p.parse_args()
    if not args.bin.exists():
        print(f"no such file: {args.bin}", file=sys.stderr)
        return 1
    return upload(args.bin, args.host, args.user, args.pwd, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
