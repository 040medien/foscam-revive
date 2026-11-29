"""Security regression checks. No camera access and no real credentials."""
import contextlib
import io
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import webui_pack as ui


def container(entries):
    body = bytes([2, 4, 10, 13]) + entries
    return ui.MAGIC + struct.pack("<II", ui.checksum(body), 12 + len(body)) + body


def entry(name=b"/index.htm", data=b"hello"):
    return struct.pack("<I", len(name)) + name + b"\x01" + struct.pack("<I", len(data)) + data


class ValidationTests(unittest.TestCase):
    def test_valid_and_legacy_size(self):
        buf = container(entry())
        ui.validate(buf)
        ui.validate(buf[:8] + struct.pack("<I", len(buf) - 12) + buf[12:])

    def test_truncation_even_with_valid_checksum(self):
        raw = entry()
        for size in range(1, len(raw)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                ui.validate(container(raw[:size]))

    def test_unsafe_paths(self):
        for name in (b"/../outside", b"relative", b"//abs", b"/x/./y", b"/a\\b", b"/a\0b", b"/"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ui.validate(container(entry(name)))

    def test_duplicate_and_file_directory_collision(self):
        for raw in (entry() + entry(), entry(b"/a") + entry(b"/a/b")):
            with self.assertRaises(ValueError):
                ui.validate(container(raw))

    def test_header_checksum_and_size(self):
        buf = container(entry())
        for bad in (b"", buf[:15], buf[:-1], buf[:8] + b"\0" * 4 + buf[12:], container(b"")):
            with self.assertRaises(ValueError):
                ui.validate(bad)

    def test_invalid_upload_never_contacts_camera(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.bin"
            path.write_bytes(container(entry()[:-1]))
            with patch("urllib.request.urlopen") as network:
                with self.assertRaises(ValueError):
                    ui.cmd_upload(path, "example.invalid", "test", "synthetic-test-password")
                network.assert_not_called()

    def test_upload_output_hides_password_and_rejects_error_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "valid.bin"
            path.write_bytes(container(entry()))
            with patch("urllib.request.urlopen") as network:
                response = network.return_value.__enter__.return_value
                response.status = 200
                response.read.return_value = b"error synthetic-test-password"
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(ui.cmd_upload(path, "example.invalid", "test", "synthetic-test-password"), 1)
                self.assertNotIn("synthetic-test-password", output.getvalue())


if __name__ == "__main__":
    unittest.main()
