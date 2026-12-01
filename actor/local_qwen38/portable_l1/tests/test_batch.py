"""Exercise the real batch shell boundary with a local stand-in supervisor."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

BATCH = Path(__file__).resolve().parents[1] / "batch.sh"


class BatchReceiptTest(unittest.TestCase):
    def launch(self, root, body):
        (root / "_env.sh").write_text('source "$1"\n')
        (root / "inference.py").write_text(body)
        site = root / "site.env"
        site.write_text(f"V2W_ROOT='{root}'\nV2W_PYTHON='{sys.executable}'\nV2W_CONFIG='{root}/config.json'\n")
        return subprocess.Popen(["bash", str(BATCH), str(site), str(root), str(root)],
                                env={**os.environ, "SLURM_JOB_ID": "1234"})

    def test_exit_codes_are_persisted_for_reconnecting_controller(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for code, expected in [(0, 0), (75, 75), (1, 2), (2, 2)]:
                with self.subTest(code=code):
                    proc = self.launch(root, f"raise SystemExit({code})\n")
                    self.assertEqual(proc.wait(timeout=5), expected)
                    receipt = root / "_control/submissions/1234.exit"
                    self.assertEqual(receipt.read_text(), f"{expected}\n")
                    self.assertFalse(receipt.with_suffix(".exit.tmp").exists())

    def test_slurm_advance_signal_reaches_supervisor_and_receipt(self):
        script = """import signal, sys, time
from pathlib import Path
signal.signal(signal.SIGUSR1, lambda *_: sys.exit(75))
Path('ready').touch()
time.sleep(10)
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = self.launch(root, script)
            try:
                until = time.monotonic() + 5
                while not (root / "ready").exists() and time.monotonic() < until:
                    time.sleep(0.02)
                self.assertTrue((root / "ready").exists())
                proc.send_signal(signal.SIGUSR1)
                self.assertEqual(proc.wait(timeout=5), 75)
                self.assertEqual((root / "_control/submissions/1234.exit").read_text(), "75\n")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    unittest.main()
