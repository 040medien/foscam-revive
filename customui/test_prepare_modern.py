import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import prepare_modern as prepare


class BuildVersionTests(unittest.TestCase):
    def test_release_stamp(self):
        version = prepare.build_version()
        index = prepare.render_index(version)
        self.assertNotIn(b"__BUILD_VERSION__", index)
        self.assertIn(f'const BUILD_VERSION = "{version}";'.encode(), index)

    def test_calendar_version_validation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(prepare, "HERE", Path(tmp)):
            path = Path(tmp) / "BUILD_VERSION"
            for value in ("2026.11.0", "2026.12.12", "2027.1.0"):
                path.write_text(value)
                self.assertEqual(prepare.build_version(), value)
            for value in ("2026.13.0", "2026.0.0", "2026.11", "2026.11.01", '2026.11.0";'):
                path.write_text(value)
                with self.assertRaises(ValueError):
                    prepare.build_version()


if __name__ == "__main__":
    unittest.main()
