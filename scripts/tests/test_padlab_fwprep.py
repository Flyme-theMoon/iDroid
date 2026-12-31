# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-side checks for the payload integrity guard (synthetic ELF and APK only)."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
import warnings
import zipfile

spec = importlib.util.spec_from_file_location("padlab_build", Path(__file__).resolve().parents[1] / "build-padlab.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class PayloadTest(unittest.TestCase):
    def test_fwprep_must_match_target_and_signed_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            helper, apk = Path(tmp) / "fwprep", Path(tmp) / "app.apk"
            raw = bytearray(64)
            raw[:6] = b"\x7fELF\x02\x01"
            raw[18:20] = (183).to_bytes(2, "little")
            helper.write_bytes(raw)
            with self.assertRaises(ValueError):  # stale baseline
                build.fwprep_digest(helper)
            raw.extend(b"padlab-ws-v1")
            helper.write_bytes(raw)
            with self.assertRaises(ValueError):  # two-mode standalone helper
                build.fwprep_digest(helper)
            raw.extend(b"linear|compressed|original")
            helper.write_bytes(raw)
            sha = build.fwprep_digest(helper)
            with zipfile.ZipFile(apk, "w") as z:
                z.write(helper, build.FWPREP)
            build.check_packaged_fwprep(apk, sha)
            raw[18:20] = (62).to_bytes(2, "little")
            helper.write_bytes(raw)
            with self.assertRaises(ValueError):  # wrong CPU
                build.fwprep_digest(helper)
            with self.assertRaises(ValueError):
                build.check_packaged_fwprep(apk, "incorrect")
            with warnings.catch_warnings(), zipfile.ZipFile(apk, "a") as z:
                warnings.simplefilter("ignore", UserWarning)
                z.write(helper, build.FWPREP)
            with self.assertRaises(ValueError):  # ambiguous duplicate
                build.check_packaged_fwprep(apk, sha)


if __name__ == "__main__":
    unittest.main()
