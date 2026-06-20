#!/usr/bin/env python3
"""Extract data from a uClinux BFLT v4 binary.

BFLT v4 layout:
  Offset  Size  Field
  0       4     magic "bFLT"
  4       4     version (big-endian; 4 here)
  8       4     entry point
  12      4     data_start
  16      4     data_end
  20      4     bss_end
  24      4     stack_size
  28      4     reloc_start
  32      4     reloc_count
  36      4     flags  (bit 0=ram, bit 1=gotpic, bit 2=gzip, bit 3=gzdata, bit 4=ktrace)
  ...
  64+     ...   text+data (possibly gzip-compressed if flags & FLAT_FLAG_GZIP)

If FLAT_FLAG_GZIP is set, everything past the 64-byte header is gzip stream.
"""

import gzip
import io
import struct
import sys


HEADER_LEN = 64
FLAG_GZIP = 0x4


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: bflt_extract.py <flat.bin> <out.bin>")
    src, dst = sys.argv[1], sys.argv[2]
    data = open(src, "rb").read()
    if data[:4] != b"bFLT":
        sys.exit(f"not a BFLT binary: {data[:4]!r}")
    version, entry, ds, de, bss_e, stack, rs, rc, flags = struct.unpack(
        ">9I", data[4:40]
    )
    print(
        f"BFLT v{version} entry=0x{entry:x} data=[0x{ds:x}-0x{de:x}] "
        f"bss_end=0x{bss_e:x} stack=0x{stack:x} relocs={rc}@0x{rs:x} "
        f"flags=0x{flags:x}{' GZIP' if flags & FLAG_GZIP else ''}"
    )
    body = data[HEADER_LEN:]
    if flags & FLAG_GZIP:
        try:
            payload = gzip.decompress(body)
        except OSError as e:
            sys.exit(f"gzip failed: {e}")
        print(f"gunzipped {len(body)} -> {len(payload)} bytes")
    else:
        payload = body
    with open(dst, "wb") as f:
        f.write(payload)
    print(f"wrote {dst} ({len(payload)} bytes)")


if __name__ == "__main__":
    main()
