"""SmartTar setup v1.0.1 checks, including the one-line setup."""

import os
import pty
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import smarttar
from tools.configure_repository import DEPENDENCY_CONFLICT


PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("xdg-mime") and shutil.which("bash"), "Requires bash and xdg-mime")
class InstallScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="smarttar-script-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / "config"
        self.data = self.root / "data"
        self.bin = self.root / "bin"
        for path in (self.config, self.data / "applications", self.bin, self.root / "config-system", self.root / "data-system"):
            path.mkdir(parents=True)
        self.stub("kdialog", "#!/bin/sh\nexit 0\n")
        self.env = os.environ.copy()
        self.env.update({
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_DATA_HOME": str(self.data),
            "XDG_CACHE_HOME": str(self.root / "cache"),
            "XDG_CONFIG_DIRS": str(self.root / "config-system"),
            "XDG_DATA_DIRS": str(self.root / "data-system"),
            "XDG_CURRENT_DESKTOP": "DEsk",
            "DESKTOP_SESSION": "desk",
            "PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", ""),
            "WAYLAND_DISPLAY": "smarttar-test-only",
        })
        self.env.pop("KDE_FULL_SESSION", None)
        self.env.pop("KDE_SESSION_VERSION", None)
        self.original = "[Default Applications]\napplication/x-compressed-tar=org.kde.ark.desktop;\ntext/plain=editor.desktop;\n"
        (self.config / "mimeapps.list").write_text(self.original, encoding="utf-8")
        (self.data / "applications/org.kde.ark.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Archive fixture\nExec=true %f\nMimeType=application/x-compressed-tar;\n",
            encoding="utf-8",
        )

    def stub(self, name, content):
        path = self.bin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, name):
        arguments = ["bash", str(PROJECT / name)]
        if name == "install.sh":
            arguments.append("--manual")
        return subprocess.run(arguments, env=self.env, capture_output=True, text=True, timeout=30)

    def test_install_doctor_and_uninstall_use_real_xdg_lookup(self):
        installed = self.run_script("install.sh")
        self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
        program = self.data / "smarttar/smarttar.py"
        self.assertTrue(program.is_file())
        diagnosis = subprocess.run(["python3", str(program), "--doctor"], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(diagnosis.returncode, 0, diagnosis.stdout + diagnosis.stderr)
        self.assertIn("not verified", diagnosis.stdout)
        removed = self.run_script("uninstall.sh")
        self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
        self.assertFalse(program.exists())
        self.assertFalse((self.data / "applications/smarttar-handler.desktop").exists())
        self.assertEqual((self.config / "mimeapps.list").read_text(), self.original)

    def test_unconfirmed_setup_is_not_reported_as_success(self):
        self.stub("xdg-mime", "#!/bin/sh\nprintf 'fixture resolver failure\\n' >&2\nexit 1\n")
        installed = self.run_script("install.sh")
        self.assertEqual(installed.returncode, 2, installed.stdout + installed.stderr)
        self.assertNotIn("is installed for your account", installed.stdout)


@unittest.skipUnless(all(shutil.which(tool) for tool in ("bash", "tar", "curl")) and os.geteuid() != 0, "Requires bash, tar, curl and a normal account")
class OneLineSetupTests(unittest.TestCase):
    """The setup script is read from a pipe here, exactly as with the short setup line."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="smarttar-one-line-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin, self.data, self.log = self.root / "bin", self.root / "data", self.root / "calls.log"
        (self.root / "tmp").mkdir()
        self.bin.mkdir()
        source = self.root / "smarttar-main"
        for name in ("install.sh", "smarttar.py", "tools/configure_repository.py", "packaging/keys/smarttar.asc"):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / name, source / name)
        self.system = self.root / "system"
        for name in ("lib/smarttar", "bin"):
            (self.system / name).mkdir(parents=True)
        script = (PROJECT / "install.sh").read_text()
        script = script.replace("/usr/lib/smarttar/smarttar.py", str(self.system / "lib/smarttar/smarttar.py")).replace("/usr/bin/smarttar'", str(self.system / "bin/smarttar") + "'")
        self.script = script.replace("/etc/os-release", str(self.root / "os-release"))
        (source / "install.sh").write_text(self.script)
        self.archive = self.root / "main.tar.gz"
        subprocess.run(["tar", "-czf", str(self.archive), "-C", str(self.root), "smarttar-main"], check=True)
        (self.root / "os-release").write_text("ID=cachyos\n")
        for tool in ("bash", "tar", "curl", "mktemp", "rm", "mkdir", "install", "dirname", "grep", "sed", "python3", "cat", "gzip", "chmod"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.stub("kdialog", "exit 0")
        self.stub("xdg-mime", "printf 'smarttar-handler.desktop\\n'")
        self.stub("pacman", "exit 0")
        self.stub("sudo", f"printf 'sudo %s\\n' \"$2\" >> '{self.log}'\nprintf x > '{self.system}/lib/smarttar/smarttar.py'")
        (self.system / "bin/smarttar").write_text(f"#!/bin/sh\nprintf 'smarttar %s\\n' \"$1\" >> '{self.log}'\n")
        (self.system / "bin/smarttar").chmod(0o755)
        self.env = {
            "PATH": str(self.bin), "HOME": str(self.root / "home"), "XDG_DATA_HOME": str(self.data), "XDG_CONFIG_HOME": str(self.root / "config"),
            "TMPDIR": str(self.root / "tmp"), "SMARTTAR_SOURCE_URL": self.archive.as_uri(), "XDG_CURRENT_DESKTOP": "KDE", "DISPLAY": ":none",
        }

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def pipe(self, *arguments, script=None):
        extra = ["-s", "--", *arguments] if arguments else []
        result = subprocess.run([str(self.bin / "bash"), *extra], input=script or self.script, env=self.env, capture_output=True, text=True, timeout=30, start_new_session=True)
        self.assertEqual(list((self.root / "tmp").iterdir()), [], "Temporary setup files must be removed")
        return result

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_one_line_sets_up_the_signed_package(self):
        result = self.pipe()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([line.split("/")[-1] for line in self.calls()], ["configure_repository.py", "smarttar --migrate", "smarttar --version"])
        self.assertIn("SmartTar is ready. You find it in your app menu.", result.stdout)

    def test_package_that_is_older_than_the_source_is_named(self):
        command = self.system / "bin/smarttar"
        for version, older in (("0.4.0", True), (smarttar.VERSION, False)):
            command.write_text(f"#!/bin/sh\n[ \"$1\" = --version ] && echo {version}\nexit 0\n")
            result = self.pipe()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(f"SmartTar 0.4.0 is ready. Version {smarttar.VERSION} is not in the update source yet." in result.stdout, older)
            self.assertEqual("You find it in your app menu" in result.stdout, not older)

    def test_failed_step_is_passed_on(self):
        self.stub("sudo", "exit 27")
        result = self.pipe()
        self.assertEqual(result.returncode, 27)
        self.assertNotIn("SmartTar is ready", result.stdout)

    def run_blocked_setup(self, answer, status=DEPENDENCY_CONFLICT):
        self.stub("sudo", f"exit {status}")
        master, slave = pty.openpty()
        try:
            os.write(master, (answer + "\n").encode())
            return subprocess.run(
                ["bash", str(self.root / "smarttar-main/install.sh")],
                stdin=slave, env=self.env, capture_output=True, text=True, timeout=10,
            )
        finally:
            os.close(master)
            os.close(slave)

    def test_blocked_setup_offers_personal_install_only_with_consent(self):
        (self.system / "bin/smarttar").unlink()
        program = self.data / "smarttar/smarttar.py"
        for answer in ("", "n", "maybe"):
            with self.subTest(answer=answer):
                result = self.run_blocked_setup(answer)
                self.assertEqual(result.returncode, DEPENDENCY_CONFLICT)
                self.assertIn("for your account only? [y/N]", result.stderr)
                self.assertFalse(program.exists())
        result = self.run_blocked_setup("YES")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("update it manually", result.stdout)
        self.assertIn("normal setup again", result.stdout)
        self.assertEqual(program.read_bytes(), (PROJECT / "smarttar.py").read_bytes())
        self.assertTrue((self.data / "applications/smarttar-handler.desktop").is_file())
        self.assertEqual(self.calls(), [])

    def test_no_offer_for_existing_install_missing_tools_or_unrelated_failure(self):
        def check_no_offer(status=DEPENDENCY_CONFLICT):
            result = self.run_blocked_setup("y", status)
            self.assertEqual(result.returncode, status)
            self.assertNotIn("[y/N]", result.stderr)
            self.assertFalse((self.data / "smarttar/smarttar.py").exists())
            self.assertEqual(self.calls(), [])

        check_no_offer()
        (self.system / "bin/smarttar").unlink()
        check_no_offer(1)
        (self.bin / "kdialog").unlink()
        check_no_offer()

    def test_blocked_pipe_without_a_terminal_cannot_switch_install_modes(self):
        (self.system / "bin/smarttar").unlink()
        self.stub("sudo", f"exit {DEPENDENCY_CONFLICT}")
        result = self.pipe()
        self.assertEqual(result.returncode, DEPENDENCY_CONFLICT)
        self.assertNotIn("[y/N]", result.stderr)
        self.assertFalse(self.data.exists())

    def test_interrupted_script_does_nothing(self):
        for size in (len(self.script) - 12, len(self.script) // 2):
            result = self.pipe(script=self.script[:size])
            self.assertEqual((self.calls(), result.stdout), ([], ""))

    def test_failed_download_is_explained(self):
        self.env["SMARTTAR_SOURCE_URL"] = (self.root / "missing.tar.gz").as_uri()
        result = self.pipe()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Check your internet connection", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_download_without_the_setup_files_stops_instead_of_repeating(self):
        source = self.root / "smarttar-main"
        (source / "packaging/keys/smarttar.asc").unlink()
        subprocess.run(["tar", "-czf", str(self.archive), "-C", str(self.root), "smarttar-main"], check=True)
        result = self.pipe()
        self.assertEqual(result.returncode, 1)
        self.assertIn("setup files are missing", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_steam_deck_gets_an_installation_for_one_account(self):
        (self.root / "os-release").write_text("NAME=SteamOS\nID=steamos\nID_LIKE=arch\n")
        (self.system / "bin/smarttar").unlink()
        result = self.pipe()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("installed for your account only", result.stdout)
        self.assertEqual((self.data / "smarttar/smarttar.py").read_bytes(), (PROJECT / "smarttar.py").read_bytes())
        self.assertEqual(self.calls(), [])

    def test_other_systems_are_told_about_the_manual_installation(self):
        (self.bin / "pacman").unlink()
        (self.system / "bin/smarttar").unlink()
        result = self.pipe()
        self.assertEqual(result.returncode, 1)
        self.assertIn("bash -s -- --manual", result.stderr)
        self.assertEqual((self.calls(), self.data.exists()), ([], False))
        result = self.pipe("--manual")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.data / "applications/smarttar-handler.desktop").is_file())
        (self.bin / "kdialog").unlink()
        result = self.pipe("--manual")
        self.assertIn("Missing dependency: kdialog", result.stderr)

    def test_setup_line_in_the_guides_matches_the_script(self):
        line = "curl -fsSL https://raw.githubusercontent.com/HaytamElbouhmidi/smarttar/main/install.sh | bash"
        for name in ("install.sh", "README.md"):
            self.assertTrue(line in (PROJECT / name).read_text(), f"The setup line is missing in {name}")


if __name__ == "__main__":
    unittest.main()
