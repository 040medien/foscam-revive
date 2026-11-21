#!/usr/bin/env python3
"""Prepare the modern Web UI and rollback image locally. Never contacts a camera.

Run ./get-baseline.sh first. Only the pinned factory Web UI is accepted.
The output preserves every factory entry except /index.htm.
"""
import hashlib
import re
from pathlib import Path
import tempfile

import webui_pack as packer

HERE = Path(__file__).resolve().parent
EXPECTED_MD5 = "4e99b01949c4e1057973973c28a9b672"


def build_version():
    version = (HERE / "BUILD_VERSION").read_text().strip()
    if not re.fullmatch(r"[0-9]{4}\.(?:[1-9]|1[0-2])\.(?:0|[1-9][0-9]*)", version):
        raise ValueError("BUILD_VERSION must be YYYY.M.PATCH (month 1..12)")
    return version


def render_index(version):
    source = (HERE / "build_modern/index.htm").read_text()
    if source.count("__BUILD_VERSION__") != 1:
        raise ValueError("expected exactly one build version placeholder")
    return source.replace("__BUILD_VERSION__", version).encode("utf-8")


def main():
    factory = HERE / "factory-2.4.10.13.bin"
    original = factory.read_bytes()
    if hashlib.md5(original).hexdigest() != EXPECTED_MD5:
        raise ValueError("factory Web UI differs from pinned baseline")
    packer.validate(original)
    version = build_version()
    output = HERE / f"modern-2.4.10.13-{version}.bin"
    with tempfile.TemporaryDirectory(prefix="foscam-modern-") as tmp:
        root = Path(tmp)
        packer.cmd_unpack(factory, root)
        # Prove the parser/packer preserves this specific factory image exactly.
        roundtrip = root / "roundtrip.bin"
        packer.cmd_pack(root, roundtrip, None)
        if roundtrip.read_bytes() != original:
            raise ValueError("factory round-trip differs")
        (root / "index.htm").write_bytes(render_index(version))
        staged = root / "modern.bin"
        packer.cmd_pack(root, staged, None)
        result = staged.read_bytes()
        before = list(packer.iter_entries(original))
        after = list(packer.iter_entries(result))
        if len(before) != len(after):
            raise ValueError("entry count changed")
        changes = [a[0] for a, b in zip(before, after) if a != b]
        if changes != ["/index.htm"]:
            raise ValueError(f"unexpected changes: {changes}")
        packer.validate(result)
        output.write_bytes(result)
    print("Verified: factory round-trip byte-identical; only /index.htm changed.")
    for path in (factory, output):
        data = path.read_bytes()
        print(f"{path.name}: {len(data)} bytes; SHA256 {hashlib.sha256(data).hexdigest()}")
    print("No upload performed. Container validation does not prove flash capacity or device compatibility.")


if __name__ == "__main__":
    main()
