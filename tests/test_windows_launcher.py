"""Public Windows launcher acceptance checks. No game files and no network needed."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

CMD = Path(__file__).resolve().parents[1] / "INSTALL.cmd"
EMBED = "python-3.15.3-embed-amd64.zip"
SHA = "7a81e95e5d28752c0a22b3eb6511738ce22749c78d58785bcd41678477b1be50"

class LauncherContract(unittest.TestCase):
    def test_pinned_official_runtime(self):
        raw = CMD.read_bytes()
        s = raw.decode("utf-8")
        self.assertIn(EMBED, s)
        self.assertIn(SHA, s)
        self.assertIn("https://www.python.org/ftp/python/3.15.3/", s)
        self.assertIn("13724207", s)
        self.assertIn("DisableDelayedExpansion", s)
        self.assertNotIn("-ExecutionPolicy", s)
        self.assertNotIn("Invoke-Expression", s)
        self.assertIn('-I -S -B -X utf8 "%P5S_ROOT%wizard.py"', s)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))

@unittest.skipUnless(os.name == "nt", "requires native Windows cmd.exe")
class LauncherWindows(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Проверка 100% & игра!"
        self.root.mkdir()
        shutil.copyfile(CMD, self.root / "INSTALL.cmd")
        (self.root / "wizard.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            "assert sys.flags.isolated and sys.flags.no_site\n"
            "Path(__file__).with_name('invoked.txt').write_text('ok')\n", encoding="utf-8")
        self.env = os.environ.copy()
        self.env["PATH"] = str(Path(sys.executable).parent) + ";" + self.env.get("PATH", "")
        self.env["LOCALAPPDATA"] = str(self.root / "local")
        self.env["TEMP"] = str(Path(self.temp.name) / "Временные !")
        Path(self.env["TEMP"]).mkdir()

    def run_cmd(self, *args):
        return subprocess.run(
            [str(Path(os.environ["SystemRoot"]) / "System32/cmd.exe"), "/d", "/c",
             "INSTALL.cmd", *args], cwd=self.root, env=self.env, input="\r\n",
            capture_output=True, encoding="utf-8", errors="replace", timeout=90)

    def test_local_double_click(self):
        r = self.run_cmd()
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertEqual((self.root / "invoked.txt").read_text(), "ok")
        self.assertFalse(Path(self.env["LOCALAPPDATA"]).exists())

    def test_offline_runtime_check(self):
        r = self.run_cmd("--check-runtime")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertIn("OK: Python", r.stdout)
        self.assertFalse((self.root / "invoked.txt").exists())

    def test_missing_package(self):
        (self.root / "wizard.py").unlink()
        r = self.run_cmd("--check-runtime")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("wizard.py", r.stdout)
        self.assertFalse(Path(self.env["LOCALAPPDATA"]).exists())

    def test_corrupt_portable_zip_never_runs(self):
        (self.root / EMBED).write_bytes(b"PK rubbish")
        r = self.run_cmd("--check-embedded")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SHA-256", r.stdout)
        self.assertFalse((self.root / "invoked.txt").exists())
        self.assertEqual(list(Path(self.env["TEMP"]).iterdir()), [])

    @unittest.skipUnless(os.environ.get("P5S_TEST_EMBED_ZIP"),
                         "optional: provide official ZIP via P5S_TEST_EMBED_ZIP")
    def test_official_embeddable_interpreter(self):
        src = Path(os.environ["P5S_TEST_EMBED_ZIP"])
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), SHA)
        shutil.copyfile(src, self.root / EMBED)
        r = self.run_cmd("--check-embedded")
        self.assertEqual(r.returncode, 0, (r.stdout, r.stderr))
        self.assertIn("OK: Python", r.stdout)
        self.assertEqual(list(Path(self.env["TEMP"]).iterdir()), [])
