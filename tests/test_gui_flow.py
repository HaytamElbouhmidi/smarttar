"""SmartTar v1.1.0 checks of every window and choice, without a live desktop session."""

import html
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import smarttar
from tests import samples


class ScriptedDesktop:
    """Answers KDialog windows in a fixed order and checks what each window says."""

    def __init__(self, testcase, steps):
        self.testcase = testcase
        self.steps = list(steps)
        self.windows = []

    def __call__(self, *args):
        self.testcase.assertEqual(args[0], "kdialog", f"Only windows may be opened here, not {args!r}")
        kind = next(arg for arg in args if arg in KINDS)
        text = html.unescape(re.sub(r"<[^>]+>", " ", args[args.index(kind) + 1]).replace("&#92;", "\\"))
        self.windows.append((kind, text, args))
        self.testcase.assertTrue(self.steps, f"Unexpected window: {text}")
        expected, answer = self.steps.pop(0)
        self.testcase.assertIn(expected, " ".join(text.split()))
        if isinstance(answer, int):
            return subprocess.CompletedProcess(args, answer, "", "KDialog test failure" if answer > 2 else "")
        if kind in ("--menu", "--getopenfilename", "--getexistingdirectory"):
            if answer == "cancel":
                return subprocess.CompletedProcess(args, 1, "", "")
            if kind == "--menu":
                self.testcase.assertIn(answer, args[args.index(kind) + 2::2])
            return subprocess.CompletedProcess(args, 0, answer + "\n", "")
        codes = {"yes": 0, "no": 1, "cancel": 2 if kind.endswith("cancel") else 1, "ok": 0}
        self.testcase.assertTrue(answer != "no" or kind.endswith("cancel"), "This window has no third button")
        return subprocess.CompletedProcess(args, codes[answer], "", "")

    def button(self, number, option="--yes-label"):
        args = self.windows[number][2]
        return args[args.index(option) + 1]


KINDS = {
    "--yesno", "--yesnocancel", "--warningyesno", "--warningyesnocancel", "--menu", "--msgbox", "--sorry", "--error",
    "--detailedsorry", "--textbox", "--getopenfilename", "--getexistingdirectory",
}
APP = [("Notebook/notebook", samples.program(), 0o755), ("Notebook/readme.txt", b"Read me\n", 0o644)]


class WindowCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-windows-")
        self.addCleanup(self.temporary.cleanup)
        self.home = Path(self.temporary.name) / "home"
        self.downloads = self.home / "Downloads"
        self.downloads.mkdir(parents=True)
        self.apps, self.menu = self.home / ".local/opt/smarttar", self.home / ".local/share/applications"
        self.tools = {"kdialog"}
        self.started = []
        for patcher in (
            patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": "", "XDG_CONFIG_HOME": "", "XDG_DATA_DIRS": str(self.home / "none"), "DISPLAY": ":smarttar-test"}),
            patch.object(smarttar.platform, "machine", return_value="x86_64"),
            patch.object(smarttar.shutil, "which", side_effect=lambda name, *args, **kwargs: f"/usr/bin/{name}" if name in self.tools else None),
            patch.object(smarttar, "refresh_kde_cache", return_value=[]),
            patch.object(smarttar, "system_libraries", return_value=None),
            patch.object(smarttar, "require_desktop_user"),
            patch.object(smarttar.os, "geteuid", return_value=1000),
            # Model a writable desktop system independently of the test host.
            patch.object(smarttar.os, "statvfs", return_value=os.statvfs(self.home)),
            patch.object(smarttar.subprocess, "Popen", side_effect=self.start),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def start(self, words, **options):
        self.started.append([str(word) for word in words])
        return subprocess.CompletedProcess(words, 0)

    def desktop(self, *steps):
        desktop = ScriptedDesktop(self, steps)
        patcher = patch.object(smarttar, "run_command", side_effect=desktop)
        patcher.start()
        self.addCleanup(patcher.stop)
        return desktop

    def open(self, path, *steps):
        desktop = self.desktop(*steps)
        smarttar.run_gui(path)
        self.assertEqual(desktop.steps, [], "Not all expected windows were shown")
        return desktop

    def tar(self, name="notebook-1.8.0-linux-x64.tar.gz", files=APP):
        return samples.make_tar(self.downloads / name, files)

    def titles(self):
        return [app.title for app in smarttar.installed_apps()]


class InstallWindowTests(WindowCase):
    def test_two_clicks_install_an_app_without_starting_it(self):
        desktop = self.open(self.tar(), ("Install Notebook?", "yes"), ("Notebook is installed", "cancel"))
        self.assertEqual((desktop.button(0), desktop.button(0, "--no-label"), desktop.button(0, "--cancel-label")), ("Install", "More options", "Cancel"))
        self.assertIn("Version 1.8.0", desktop.windows[0][1])
        self.assertIn("From notebook-1.8.0-linux-x64.tar.gz", desktop.windows[0][1])
        self.assertIn("website that you trust", desktop.windows[0][1])
        self.assertEqual((self.apps / "notebook/payload/Notebook/notebook").read_bytes(), samples.program())
        self.assertTrue((self.menu / "smarttar-notebook.desktop").is_file())
        self.assertTrue((self.downloads / "notebook-1.8.0-linux-x64.tar.gz").is_file())
        self.assertEqual(self.started, [])

    def test_open_button_starts_the_new_app(self):
        with patch.object(smarttar, "start_app", return_value="") as start:
            self.open(self.tar(), ("Install Notebook?", "yes"), ("Notebook is installed", "yes"))
        self.assertEqual(start.call_args.args[0].slug, "notebook")

    def test_problem_at_the_first_start_is_explained(self):
        with patch.object(smarttar, "start_app", return_value="./notebook: /lib/libc.so.6: version `GLIBC_2.99' not found"):
            desktop = self.open(self.tar(), ("Install Notebook?", "yes"), ("Notebook is installed", "yes"), ("Notebook did not start It needs a newer system", "ok"))
        self.assertIn("GLIBC_2.99", desktop.windows[-1][2][-1])

    def test_cancel_changes_nothing(self):
        self.open(self.tar(), ("Install Notebook?", "cancel"))
        self.assertFalse(self.apps.exists())
        self.assertFalse(self.menu.exists())

    def test_closing_a_window_is_the_same_as_cancel(self):
        """KDialog ends with 2 when somebody closes a window, whatever its buttons are."""
        path = self.tar()
        for steps in ([("Install Notebook?", 2)], [("Install Notebook?", 1), ("What would you like", 1), ("Install Notebook?", 2)]):
            self.desktop(*steps)
            with patch.object(sys, "argv", ["smarttar", str(path)]), patch.object(smarttar, "offer_setup"):
                self.assertEqual(smarttar.main(), 0)
            self.assertFalse(self.apps.exists())
        self.open(path, ("Install Notebook?", 0), ("Notebook is installed", 2))
        self.desktop(("message", 2), ("problem", 2))
        smarttar.notify("message")
        smarttar.notify("problem", "sorry", "details")

    def test_newer_download_offers_an_update(self):
        self.open(self.tar(), ("Install Notebook?", "yes"), ("Notebook is installed", "cancel"))
        desktop = self.open(self.tar("notebook-1.9.0-linux-x64.tar.xz"), ("Update Notebook? You have version 1.8.0. This download is version 1.9.0.", "yes"), ("Notebook is up to date", "cancel"))
        self.assertEqual(desktop.button(0), "Update")
        self.assertEqual(self.titles(), ["Notebook 1.9.0"])

    def test_same_and_older_downloads_do_not_change_the_app_by_accident(self):
        self.open(self.tar("notebook-1.9.0.tar.gz"), ("Install Notebook?", "yes"), ("installed", "cancel"))
        with patch.object(smarttar, "start_app", return_value="") as start:
            self.open(self.tar("notebook-1.9.0.tar.gz"), ("Notebook 1.9.0 is already installed", "yes"))
        start.assert_called_once()
        self.open(self.tar("notebook-1.8.0.tar.gz"), ("You already have a newer version of Notebook", "yes"))
        self.assertEqual(self.titles(), ["Notebook 1.9.0"])
        self.open(self.tar("notebook-1.8.0.tar.gz"), ("newer version", "no"), ("What would you like to do with Notebook?", "replace"), ("Notebook is installed", "cancel"))
        self.assertEqual(self.titles(), ["Notebook 1.8.0"])

    def test_both_versions_can_be_kept(self):
        self.open(self.tar(), ("Install", "yes"), ("installed", "cancel"))
        self.open(self.tar("notebook-1.9.0.tar.gz"), ("Update Notebook?", "no"), ("What would you like", "both"), ("Notebook 1.9.0 is installed", "cancel"))
        self.assertEqual(self.titles(), ["Notebook 1.8.0", "Notebook 1.9.0 1.9.0"])

    def test_running_app_must_be_closed_before_an_update(self):
        self.open(self.tar(), ("Install", "yes"), ("installed", "cancel"))
        with patch.object(smarttar, "app_is_running", side_effect=[True, False]):
            self.open(self.tar("notebook-1.9.0.tar.gz"), ("Update", "yes"), ("Notebook is open Close it first", "yes"), ("up to date", "cancel"))
        with patch.object(smarttar, "app_is_running", return_value=True):
            self.open(self.tar("notebook-2.0.tar.gz"), ("Update", "yes"), ("Notebook is open", "cancel"), ("Update Notebook?", "cancel"))
        self.assertEqual(self.titles(), ["Notebook 1.9.0"])

    def test_close_call_between_programs_is_decided_by_the_person(self):
        files = [("toolbox/first", samples.program(), 0o755), ("toolbox/second", samples.program(), 0o755)]
        self.open(self.tar("toolbox-1.0.tar.gz", files), ("Install Toolbox?", "yes"), ("Which program starts the app?", "toolbox/second"), ("Toolbox is installed", "cancel"))
        self.assertEqual(json.loads((self.apps / "toolbox/smarttar.json").read_text())["entry"], "toolbox/second")
        self.assertIn("toolbox/second", (self.menu / "smarttar-toolbox.desktop").read_text())

    def test_cancelled_program_choice_goes_back(self):
        files = [("toolbox/first", samples.program(), 0o755), ("toolbox/second", samples.program(), 0o755)]
        self.open(self.tar("toolbox-1.0.tar.gz", files), ("Install Toolbox?", "yes"), ("Which program", "cancel"), ("Install Toolbox?", "cancel"))
        self.assertEqual(self.titles(), [])

    def test_more_options_list_explains_and_shows_contents(self):
        desktop = self.open(self.tar(), ("Install Notebook?", "no"), ("What would you like to do with Notebook?", "explain"), ("What happens when you install Notebook", "ok"),
                            ("What would you like", "contents"), ("smarttar-", "ok"), ("What would you like", "cancel"), ("Install Notebook?", "cancel"))
        self.assertIn("--textbox", desktop.windows[4][2])
        self.assertFalse(Path(desktop.windows[4][1].strip()).exists(), "The temporary list is deleted again")

    def test_terminal_tool_is_announced(self):
        path = self.downloads / "tool_linux"
        path.write_bytes(samples.program(marks=b"usage: tool"))
        self.open(path, ("From tool_linux This looks like a tool for the terminal.", "yes"), ("Tool is installed", "cancel"))
        self.assertIn("\nTerminal=true\n", (self.menu / "smarttar-tool.desktop").read_text())

    def test_appimage_uses_its_own_name(self):
        path = samples.make_appimage(self.downloads / "sp-x86_64.AppImage")
        before = path.read_bytes(), path.stat().st_mode
        self.open(path, ("Install Sketchpad? Version 2.4.1", "yes"), ("Sketchpad is installed", "cancel"))
        self.assertEqual((path.read_bytes(), path.stat().st_mode), before)
        self.assertEqual(self.titles(), ["Sketchpad 2.4.1"])

    def test_missing_system_parts_are_named(self):
        with patch.object(smarttar, "missing_libraries", return_value=["libexample.so.1"]):
            self.open(self.tar(), ("Install", "yes"), ("Notebook may not open It needs libexample.so.1", "ok"), ("installed", "cancel"))

    def test_dialog_failure_is_reported_and_not_treated_as_cancel(self):
        path = self.tar()
        self.desktop(("Install", 3), ("KDE dialog failed", "ok"))
        errors = io.StringIO()
        with patch.object(sys, "argv", ["smarttar", str(path)]), redirect_stderr(errors):
            self.assertEqual(smarttar.main(), 1)
        self.assertIn("KDialog test failure", errors.getvalue())
        self.assertFalse(self.apps.exists())

    def test_file_names_cannot_add_formatting_to_windows(self):
        desktop = self.open(self.tar("a <b>bold <img src=x> &amp; \\n name.tar.gz", [("notes.txt", b"x", 0o644)]), ("Unpack", "cancel"))
        raw = desktop.windows[0][2][-1]
        self.assertNotIn("<img", raw)
        self.assertNotIn("\\", raw)
        self.assertIn("&lt;b&gt;bold", raw)


class OtherDownloadTests(WindowCase):
    def test_plain_files_are_unpacked_next_to_the_download(self):
        path = self.tar("letters.tar.gz", [("letters/one.txt", b"1", 0o644), ("letters/two.txt", b"2", 0o644)])
        self.open(path, ("Unpack letters.tar.gz? 2 files, 2 bytes There is no app to install", "yes"), ("Your files are ready They are in Downloads/letters", "yes"))
        self.assertEqual((self.downloads / "letters/letters/one.txt").read_bytes(), b"1")
        self.assertEqual(self.started, [["xdg-open", str(self.downloads / "letters")]])
        self.open(path, ("New folder: Downloads/letters (2)", "yes"), ("Downloads/letters (2)", "cancel"))
        self.assertEqual((self.downloads / "letters (2)/letters/two.txt").read_bytes(), b"2")

    def test_another_folder_can_be_chosen(self):
        path = self.tar("letters.tar.gz", [("one.txt", b"1", 0o644)])
        chosen = self.home / "Documents"
        chosen.mkdir()
        self.open(path, ("Unpack", "no"), ("What would you like", "unpack"), ("", "cancel"), ("What would you like", "unpack"), ("", str(chosen)), ("Your files are ready", "cancel"))
        self.assertEqual((chosen / "letters/one.txt").read_bytes(), b"1")

    def test_ordinary_zip_goes_straight_to_the_archive_app(self):
        self.tools.add("ark")
        path = samples.make_zip(self.downloads / "photos.zip", [(f"photos/{number}.jpg", b"\xff\xd8" + bytes(2000), 0o644) for number in range(5)])
        self.open(path)
        self.assertEqual(self.started, [["ark", str(path)]])

    def test_zip_with_an_app_is_offered_like_any_other(self):
        self.tools.add("ark")
        self.open(samples.make_zip(self.downloads / "Notebook-1.8.0.zip", APP), ("Install Notebook?", "no"), ("What would you like", "archive-app"))
        self.assertEqual(self.started[0][0], "ark")

    def test_previous_archive_app_is_remembered(self):
        (self.home / ".local/share/applications").mkdir(parents=True)
        (self.home / ".local/share/applications/special.desktop").write_text("[Desktop Entry]\nType=Application\nName=Special Zip\nExec=specialzip --open %U\n")
        settings = self.home / ".config/smarttar/association.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"types": {"application/zip": {"previous_default": "special.desktop"}}}))
        self.tools.update({"specialzip", "ark"})
        self.assertEqual(smarttar.archive_app(), ("Special Zip", ["specialzip", "--open", "%U"]))
        path = samples.make_zip(self.downloads / "letters.zip", [("one.txt", b"1", 0o644)])
        self.open(path)
        self.assertEqual(self.started, [["specialzip", "--open", str(path)]])

    def test_zip_without_an_archive_app_is_unpacked(self):
        self.open(samples.make_zip(self.downloads / "letters.zip", [("one.txt", b"1", 0o644)]), ("Unpack letters.zip?", "cancel"))

    def test_wrong_downloads_get_clear_advice(self):
        cases = {
            "Setup.exe": (b"MZ" + bytes(100), "This is a Windows program", "cancel"),
            "App.dmg": (bytes(600) + b"koly" + bytes(508), "This is a Mac app", "cancel"),
            "app.tar.gz": (b"<html>Sign in</html>", "This is a web page, not an app", "ok"),
            "app.zip": (b"", "This file is empty", "ok"),
            "app.snap": (b"hsqs" + bytes(600), "This is a Snap package", "cancel"),
            "app.AppImage": (b"<!DOCTYPE html><html></html>", "This is a web page, not an app", "ok"),
            "other.AppImage": (b"", "This file is empty", "ok"),
            "app.AppImage.sha256": (b"0f" * 32 + b"  app.AppImage", "This is only a small extra file", "ok"),
            "app.torrent": (b"d8:announce3:abce", "This is a torrent, not the app itself", "ok"),
            "thing.abc": (b"what is this" * 60, "SmartTar does not know this kind of file", "cancel"),
        }
        for name, (contents, title, answer) in cases.items():
            with self.subTest(name=name):
                path = self.downloads / name
                path.write_bytes(contents)
                self.open(path, (title, answer))
        self.assertEqual(self.started, [])

    def test_source_code_is_explained_and_can_still_be_unpacked(self):
        path = samples.make_zip(self.downloads / "coolapp-main.zip", [("coolapp-main/CMakeLists.txt", b"project()", 0o644), ("coolapp-main/README.md", b"# Cool", 0o644)])
        self.open(path, ("This is source code, not a ready-to-use app", "no"), ("What would you like", "cancel"), ("This is source code", "yes"))
        self.assertEqual(self.started, [["xdg-open", "https://flathub.org/apps/search?q=Coolapp"]])

    def test_windows_program_opens_with_wine_only_when_it_is_installed(self):
        path = self.downloads / "Setup.exe"
        path.write_bytes(b"MZ" + bytes(100))
        desktop = self.open(path, ("Windows program", "cancel"))
        self.assertNotIn("--cancel-label", desktop.windows[0][2])
        self.tools.add("wine")
        self.open(path, ("Windows program", "no"))
        self.assertEqual(self.started, [["/usr/bin/wine", "start", "/unix", str(path)]])

    def test_unfinished_and_unusual_downloads_are_explained_by_main(self):
        cases = {"app.AppImage.part": "This download is not finished yet.", "missing.tar.gz": "This file is not there any more"}
        (self.downloads / "app.AppImage.part").write_bytes(b"x")
        for name, title in cases.items():
            with self.subTest(name=name):
                self.desktop((title, "ok"))
                with patch.object(sys, "argv", ["smarttar", str(self.downloads / name)]), redirect_stderr(io.StringIO()):
                    self.assertEqual(smarttar.main(), 1)

    def test_damaged_and_suspicious_archives_get_a_plain_explanation(self):
        damaged = self.tar()
        damaged.write_bytes(damaged.read_bytes()[:-20])
        suspicious = self.tar("bad.tar.gz", [("../outside", b"x", 0o644)])
        for path, title in ((damaged, "This download is damaged or not complete"), (suspicious, "SmartTar stopped to protect your files")):
            desktop = self.desktop((title, "ok"))
            with patch.object(sys, "argv", ["smarttar", str(path)]), redirect_stderr(io.StringIO()):
                self.assertEqual(smarttar.main(), 1)
            self.assertEqual(desktop.windows[0][0], "--detailedsorry")

    def test_app_inside_another_archive_continues_from_there(self):
        inner = samples.make_deb(self.downloads / "inner.deb", [("opt/Weather/weather", samples.program(), 0o755), ("usr/share/applications/weather.desktop", samples.desktop("Weather", "/opt/Weather/weather"), 0o644)])
        path = samples.make_zip(self.downloads / "weather.zip", [("weather_amd64.deb", inner.read_bytes(), 0o644), ("readme.txt", b"hi", 0o644)])
        self.open(path, ("Open weather_amd64.deb?", "yes"), ("Install Weather?", "yes"), ("Weather is installed", "cancel"))
        self.assertEqual(self.titles(), ["Weather 3.2.1"])
        self.assertTrue((self.downloads / "weather/weather_amd64.deb").is_file())

    def test_package_for_the_whole_system_points_to_a_better_source(self):
        path = samples.make_deb(self.downloads / "weather.deb", [("usr/bin/weather", samples.program(), 0o755)])
        self.open(path, ("Weather App cannot be installed from this file", "cancel"))
        with patch.object(smarttar, "system_package_for", return_value=("weather", "Forecasts")), patch.object(smarttar, "install_packages", return_value=True) as install:
            self.open(path, ("your own system offers it as weather. Forecasts", "yes"), ("Weather App is installed", "ok"))
        self.assertEqual(install.call_args.args[0], ["weather"])

    def test_app_in_many_packages_points_to_the_system_version(self):
        path = self.tar("LibreOffice_24.8_Linux_x86-64_deb.tar.gz", [(f"LibreOffice/DEBS/part{number}.deb", b"!<arch>\n", 0o644) for number in range(9)])
        self.open(path, ("LibreOffice cannot be installed from this file The app is split into many packages here.", "cancel"))
        self.tools.update({"pacman", "pkexec"})
        with patch.object(smarttar, "system_package", side_effect=lambda name: "Office suite" if name == "libreoffice-fresh" else ""), patch.object(smarttar, "install_packages", return_value=True) as install:
            self.open(path, ("your own system offers it as libreoffice-fresh", "yes"), ("LibreOffice is installed", "ok"))
        self.assertEqual(install.call_args.args[0], ["libreoffice-fresh"])

    def test_steam_tools_and_themes_are_explained(self):
        path = self.tar("GE-Proton9-20.tar.gz", [("GE-Proton9-20/proton", samples.script(), 0o755), ("GE-Proton9-20/compatibilitytool.vdf", b"x", 0o644)])
        self.open(path, ("This is an add-on for Steam, not an app", "yes"))
        self.assertEqual(self.started.pop(), ["xdg-open", "https://flathub.org/apps/search?q=ProtonUp-Qt"])
        path = self.tar("Papirus.tar.xz", [("Papirus/index.theme", b"[Icon Theme]\n", 0o644)])
        self.open(path, ("This is a theme or icon set, not an app 1 file", "yes"), ("Your files are ready", "cancel"))
        self.tools.add("systemsettings")
        self.open(path, ("Look for the button Install from File there", "no"), ("What would you like", "cancel"), ("This is a theme", "yes"))
        self.assertEqual(self.started, [["/usr/bin/systemsettings"]])

    def test_fonts_are_unpacked_with_the_next_step(self):
        path = self.tar("JetBrainsMono.tar.xz", [("JetBrainsMono-Bold.ttf", b"font", 0o644), ("OFL.txt", b"text", 0o644)])
        self.open(path, ("These are fonts, not an app 2 files, 8 bytes SmartTar can put them in a new folder for you.", "yes"), ("Your files are ready", "cancel"))
        self.assertTrue((self.downloads / "JetBrainsMono/JetBrainsMono-Bold.ttf").is_file())

    def test_java_download_leads_to_the_java_of_the_system(self):
        path = self.tar("jdk-21_linux-x64_bin.tar.gz", [("jdk-21.0.13/bin/java", samples.program(), 0o755), ("jdk-21.0.13/bin/javac", samples.program(), 0o755), ("jdk-21.0.13/release", b"JAVA_VERSION", 0o644)])
        self.open(path, ("This is Java, not an app 3 files", "cancel"))
        self.tools.update({"pacman", "pkexec"})
        with patch.object(smarttar, "install_packages", return_value=True) as install:
            self.open(path, ("SmartTar can install that one now", "no"), ("What would you like", "cancel"), ("SmartTar can install that one now", "yes"), ("Java is installed", "ok"))
        self.assertEqual(install.call_args.args[0], ["jre-openjdk"])
        self.tools.add("java")
        self.open(path, ("Your computer already has Java", "cancel"))
        self.assertEqual(self.titles(), [])

    def test_app_with_system_parts_is_better_from_the_system(self):
        """The packages of Steam and Mullvad VPN bring services or device rules that belong into the system."""
        files = [("opt/VPN/vpn", samples.program(), 0o755), ("usr/lib/systemd/system/vpn.service", b"[Unit]\n", 0o644), ("usr/share/applications/vpn.desktop", samples.desktop("VPN", "/opt/VPN/vpn"), 0o644)]
        path = samples.make_deb(self.downloads / "vpn_1.0_amd64.deb", files, control={"Package": "vpn", "Version": "1.0"})
        self.open(path, ("Some of its parts need to be installed into the system", "cancel"))
        with patch.object(smarttar, "system_package_for", return_value=("vpn", "A VPN")), patch.object(smarttar, "install_packages", return_value=True) as install:
            desktop = self.open(path, ("Your system offers vpn itself and keeps it up to date, so that is the better choice.", "yes"), ("VPN is installed", "ok"))
            self.assertEqual(desktop.button(0), "Install it with your system")
            self.assertEqual(install.call_args.args[0], ["vpn"])
            self.open(path, ("the better choice", "no"), ("What would you like", "replace"), ("VPN is installed", "cancel"))
        self.assertEqual(self.titles(), ["VPN 1.0"])

    def test_minecraft_mod_is_not_installed(self):
        path = samples.make_zip(self.downloads / "trees-fabric.jar", [("META-INF/MANIFEST.MF", b"Manifest-Version: 1.0\r\n", 0o644), ("fabric.mod.json", b"{}", 0o644)], system=0)
        self.desktop(("This is a mod or plugin for Minecraft, not an app.", "ok"))
        with patch.object(sys, "argv", ["smarttar", str(path)]), redirect_stderr(io.StringIO()):
            self.assertEqual(smarttar.main(), 1)


class InstallerTests(WindowCase):
    def test_installer_only_starts_after_a_deliberate_choice(self):
        self.tools.update({"konsole", "bash"})
        path = self.downloads / "tool-installer.sh"
        path.write_bytes(samples.script("echo hello\n", "/bin/bash"))
        desktop = self.open(path, ("Start tool-installer.sh?", "yes"), ("smarttar-", "ok"), ("Start tool-installer.sh?", "cancel"))
        self.assertEqual(self.started, [])
        self.assertEqual((desktop.windows[0][0], desktop.button(0), desktop.button(0, "--no-label")), ("--warningyesnocancel", "Read it first", "Start it"))
        self.open(path, ("Start tool-installer.sh?", "no"))
        self.assertEqual(self.started, [["konsole", "--hold", "-e", "bash", str(path)]])
        self.assertFalse(os.access(path, os.X_OK))

    def test_program_installer_gets_permission_only_when_started(self):
        self.tools.add("konsole")
        path = self.downloads / "studio-setup.run"
        path.write_bytes(samples.program())
        self.open(path, ("Start studio-setup.run?", "cancel"))
        self.assertFalse(os.access(path, os.X_OK))
        self.open(path, ("Start studio-setup.run?", "no"))
        self.assertTrue(os.access(path, os.X_OK))
        self.assertEqual(self.started, [["konsole", "--hold", "-e", str(path)]])

    def test_archive_with_an_installer_is_unpacked_first(self):
        path = self.tar("tool-2.0.tar.gz", [("tool-2.0/install.sh", samples.script(), 0o755), ("tool-2.0/data.txt", b"x", 0o644)])
        self.open(path, ("This download has its own installer", "yes"), ("Start install.sh?", "cancel"))
        self.assertTrue((self.downloads / "tool-2.0/tool-2.0/install.sh").is_file())
        self.assertEqual(self.started, [])

    def test_graphics_driver_installer_is_not_offered(self):
        path = self.downloads / "NVIDIA-Linux-x86_64-580.10.run"
        path.write_bytes(samples.script())
        self.open(path, ("Your system already takes care of this", "ok"))


class SystemStepTests(WindowCase):
    """Steps that change the system always ask first and then use the normal system tools."""

    def test_arch_package_is_installed_with_pacman_after_asking(self):
        self.tools.update({"pacman", "pkexec"})
        path = self.tar("calendar-4.0-1-any.pkg.tar.gz", [(".PKGINFO", b"pkgname = calendar\npkgver = 4.0-1\narch = any\n", 0o644), (".MTREE", b"x", 0o644), ("usr/bin/calendar", samples.program(), 0o755)])
        with patch.object(smarttar, "run_with_progress", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            self.open(path, ("Install Calendar? Version 4.0-1", "cancel"))
            run.assert_not_called()
            self.open(path, ("becomes a part of your whole system", "yes"), ("Calendar is installed", "ok"))
        self.assertEqual(run.call_args.args[0], ["pkexec", "/usr/bin/pacman", "-U", "--noconfirm", str(path)])
        self.assertFalse(run.call_args.kwargs["can_cancel"])
        with patch.object(smarttar.os.statvfs, "return_value") as system:
            system.f_flag = os.ST_RDONLY
            self.open(path, ("This package is for Arch Linux and CachyOS", "cancel"))
        self.tools.remove("pacman")
        self.open(path, ("This package is for Arch Linux and CachyOS", "cancel"))

    def test_refused_password_and_failed_steps_are_explained(self):
        for code, output, title in ((126, "", "Nothing was installed"), (1, "error: failed retrieving file: 404", "Install your normal system updates first"), (1, "error: something else", "Your system could not finish this step")):
            self.desktop((title, "ok"))
            self.assertFalse(smarttar.report_system_step(subprocess.CompletedProcess([], code, output, "")))

    def test_flathub_download_uses_flatpak_for_this_person_only(self):
        path = self.downloads / "org.example.Paint.flatpakref"
        path.write_text("[Flatpak Ref]\nName=org.example.Paint\nUrl=https://example.org/repo\n")
        self.tools.add("flatpak")
        with patch.object(smarttar, "run_with_progress", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            self.open(path, ("Install Paint?", "yes"), ("Paint is installed", "yes"))
        self.assertEqual(run.call_args.args[0], ["flatpak", "install", "--user", "--noninteractive", "--or-update", "--from", str(path)])
        self.assertEqual(self.started, [["flatpak", "run", "org.example.Paint"]])

    def test_missing_flatpak_and_java_are_offered_first(self):
        path = self.downloads / "org.example.Paint.flatpakref"
        path.write_text("[Flatpak Ref]\nName=org.example.Paint\n")
        with self.assertRaisesRegex(smarttar.SmartTarError, "needs Flatpak"):
            self.open(path)
        self.tools.update({"pacman", "pkexec"})
        with patch.object(smarttar, "install_packages", return_value=False) as install, patch.object(smarttar, "system_package", return_value=""):
            self.open(path, ("Paint needs Flatpak", "cancel"))
            install.assert_not_called()
            self.open(path, ("Paint needs Flatpak", "yes"))
            self.assertEqual(install.call_args.args[0], ["flatpak"])
            jar = samples.make_zip(self.downloads / "blocks-2.0.jar", [("META-INF/MANIFEST.MF", b"Main-Class: Blocks\r\n", 0o644), ("Blocks.class", b"\xca\xfe\xba\xbe", 0o644)], system=0)
            self.open(jar, ("Install Blocks?", "yes"), ("Blocks needs Java", "yes"), ("Install Blocks?", "cancel"))
            self.assertEqual(install.call_args.args[0], ["jre-openjdk"])
        self.tools.add("java")
        with patch.object(smarttar, "system_package", return_value=""):
            self.open(jar, ("Install Blocks?", "yes"), ("Blocks is installed", "cancel"))
        self.assertIn('\nExec=java -jar "', (self.menu / "smarttar-blocks.desktop").read_text())

    def test_tip_about_the_system_version_is_only_a_tip(self):
        self.tools.update({"pacman", "pkexec"})
        with patch.object(smarttar, "system_package", side_effect=lambda name: "Take notes" if name == "notebook" else ""), patch.object(smarttar, "install_packages", return_value=True) as install:
            self.open(self.tar(), ("Tip: your system also offers notebook (Take notes)", "no"), ("What would you like", "system"), ("Notebook is installed", "ok"))
        self.assertEqual(install.call_args.args[0], ["notebook"])
        self.assertEqual(self.titles(), [])

    def test_missing_libraries_are_looked_up_and_installed_after_a_question(self):
        self.tools.update({"pacman", "pkexec"})
        nothing = subprocess.CompletedProcess([], 1, "", "error: target not found")
        with patch.object(smarttar, "system_package", return_value="A library"), patch.object(smarttar, "run_command", return_value=nothing):
            self.assertEqual(smarttar.packages_for(["libgtk-3.so.0", "libnss3.so", "libsmime3.so"]), (["gtk3", "nss"], []))
            self.assertEqual(smarttar.packages_for(["libgtk-3.so.0", "libunknown.so.9"]), (["gtk3"], ["libunknown.so.9"]))
            expected = {"libXcursor.so.1": "libxcursor", "libQt5Svg.so.5": "qt5-svg", "libQt6Widgets.so.6": "qt6-base", "libQt6QuickControls2.so.6": "qt6-declarative", "libSDL2_ttf-2.0.so.0": "sdl2_ttf"}
            self.assertEqual({library: smarttar.package_with(library) for library in expected}, expected)
        with patch.object(smarttar, "system_package", return_value=""), patch.object(smarttar, "run_command", return_value=subprocess.CompletedProcess([], 0, "openssl-3\n", "")) as asked:
            self.assertEqual(smarttar.package_with("libssl.so.3"), "openssl-3")
            self.assertEqual(asked.call_args.args, ("pacman", "-Spdd", "--print-format", "%n", "libssl.so=3-64"))
            asked.reset_mock()
            self.assertEqual([smarttar.package_with(name) for name in ("--root.so.1", "lib a.so.1", "libplain.so")], ["", "", ""])
            asked.assert_not_called()
        with patch.object(smarttar, "missing_libraries", return_value=["libnss3.so"]), patch.object(smarttar, "system_package", side_effect=lambda name: "x" if name == "nss" else ""), \
                patch.object(smarttar, "install_packages", return_value=True) as install:
            self.open(self.tar(), ("Install", "yes"), ("Notebook needs one more system part It uses libnss3.so", "yes"), ("installed", "cancel"))
        self.assertEqual(install.call_args.args[0], ["nss"])

    def test_parts_that_the_system_does_not_offer_are_named(self):
        self.tools.update({"pacman", "pkexec"})
        with patch.object(smarttar, "missing_libraries", return_value=["libnss3.so", "libold.so.1"]), patch.object(smarttar, "packages_for", return_value=(["nss"], ["libold.so.1"])), \
                patch.object(smarttar, "system_package", return_value=""), patch.object(smarttar, "install_packages") as install:
            self.open(self.tar(), ("Install", "yes"), ("Your system does not offer libold.so.1, so the app may still not open", "cancel"), ("installed", "cancel"))
        install.assert_not_called()


class HomeWindowTests(WindowCase):
    def home_window(self, *steps):
        desktop = self.desktop(*steps)
        with patch.object(sys, "argv", ["smarttar"]):
            self.assertEqual(smarttar.main(), 0)
        self.assertEqual(desktop.steps, [])
        return desktop

    def test_first_start_offers_double_click_once(self):
        with patch.object(smarttar, "turn_on_double_click") as turn_on:
            self.home_window(("Should SmartTar open your downloads?", "cancel"), ("What would you like to do?", "cancel"))
            self.home_window(("What would you like to do?", "cancel"))
            turn_on.assert_not_called()

    def test_update_from_an_earlier_version_asks_about_new_types(self):
        settings = self.home / ".config/smarttar/association.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"previous_default": "ark.desktop", "overrides": {}, "appimage": {mime: {} for mime in smarttar.APPIMAGE_MIME_TYPES}}))
        with patch.object(smarttar, "turn_on_double_click") as turn_on:
            self.home_window(("SmartTar can open more kinds of downloads now", "yes"), ("What would you like to do?", "cancel"))
        turn_on.assert_called_once_with()

    def test_file_can_be_chosen_from_the_window(self):
        smarttar.remember_choice()
        self.home_window(("What would you like to do?", "open"), (str(self.downloads), "cancel"), ("What would you like to do?", "open"), (str(self.downloads), str(self.tar())),
                         ("Install Notebook?", "yes"), ("Notebook is installed", "cancel"))

    def test_problem_with_a_chosen_file_returns_to_the_window(self):
        smarttar.remember_choice()
        self.home_window(("What would you like to do?", "open"), ("", str(self.downloads)), ("This is a folder.", "ok"), ("What would you like to do?", "which"), ("Which file should I download?", "ok"), ("What would", "cancel"))

    def test_apps_can_be_opened_and_removed(self):
        smarttar.remember_choice()
        self.home_window(("What would you like to do?", "apps"), ("You have not installed any apps with SmartTar yet", "ok"), ("What would", "cancel"))
        self.open(self.tar(), ("Install", "yes"), ("installed", "cancel"))
        (self.home / "Desktop").mkdir()
        with patch.object(smarttar, "start_app", return_value="") as start:
            self.home_window(("What would you like to do?", "apps"), ("Your apps", "notebook"), ("Notebook Version 1.8.0, installed on", "open"), ("Your apps", "notebook"),
                             ("Notebook", "shortcut"), ("Notebook is on your desktop now", "ok"), ("Your apps", "cancel"), ("What would", "cancel"))
        start.assert_called_once()
        self.assertTrue((self.home / "Desktop/smarttar-notebook.desktop").is_symlink())
        self.home_window(("What would", "apps"), ("Your apps", "notebook"), ("Notebook", "remove"), ("Remove Notebook? The app goes to the Trash.", "cancel"), ("Your apps", "notebook"),
                         ("Notebook", "remove"), ("Remove Notebook?", "yes"), ("Notebook was removed", "ok"), ("You have not installed any apps", "ok"), ("What would", "cancel"))
        self.assertEqual((self.titles(), os.path.lexists(self.home / "Desktop/smarttar-notebook.desktop")), ([], False))

    def test_remove_from_the_app_menu_asks_first(self):
        self.open(self.tar(), ("Install", "yes"), ("installed", "cancel"))
        for answers, remaining in (((("Remove Notebook?", "cancel"),), 1), ((("Remove Notebook?", "yes"), ("was removed", "ok")), 0)):
            self.desktop(*answers)
            with patch.object(sys, "argv", ["smarttar", "--remove", "notebook"]):
                self.assertEqual(smarttar.main(), 0)
            self.assertEqual(len(self.titles()), remaining)

    def test_permanent_deletion_needs_the_second_button(self):
        self.open(self.tar(), ("Install", "yes"), ("installed", "cancel"))
        app = smarttar.installed_apps()[0]
        with patch.object(smarttar, "move_to_trash", side_effect=OSError("No Trash")):
            for answer, removed in (("cancel", False), ("yes", False), ("no", True)):
                steps = [("Remove Notebook?", "yes"), ("could not be moved to the Trash", answer)] + ([("was removed", "ok")] if removed else [])
                self.desktop(*steps)
                self.assertEqual(smarttar.ask_to_remove(app), removed)
                self.assertEqual(app.folder.exists(), not removed)

    def test_flatpak_apps_are_listed_too(self):
        smarttar.remember_choice()
        with patch.object(smarttar, "flatpak_apps", return_value=[("org.example.Paint", "Paint")]), patch.object(smarttar, "run_with_progress", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            self.home_window(("What would", "apps"), ("Your apps", "flatpak:org.example.Paint"), ("Paint", "remove"), ("Remove Paint?", "yes"), ("Paint was removed", "ok"), ("Your apps", "cancel"), ("What would", "cancel"))
        self.assertEqual(run.call_args.args[0], ["flatpak", "uninstall", "--user", "--noninteractive", "org.example.Paint"])

    def test_double_click_can_be_turned_off_and_on(self):
        settings = self.home / ".config/smarttar/association.json"
        settings.parent.mkdir(parents=True)
        settings.write_text("{}")
        with patch.object(smarttar, "restore_association", side_effect=lambda **options: settings.unlink()) as restore:
            self.desktop(("Common downloads", "restore"), ("Previous defaults restored", "ok"))
            smarttar.double_click_settings()
        restore.assert_called_once_with(keep_menu_entry=True)
        with patch.object(smarttar, "configure_association", return_value=True) as configure:
            self.desktop(("SmartTar is off", "common"), ("SmartTar opens common downloads", "ok"))
            smarttar.double_click_settings()
        self.assertIs(configure.call_args.kwargs["all_types"], False)

    def test_all_types_requires_an_explicit_menu_selection(self):
        smarttar.remember_choice()
        with patch.object(smarttar, "configure_association", return_value=True) as configure:
            menu = self.home_window(
                ("What would", "setup"), ("programs and shell scripts", "cancel"),
                ("What would", "setup"), ("Default app for downloads", "all"),
                ("SmartTar opens all supported file types", "ok"), ("What would", "cancel"),
            )
        self.assertIn("Default app for downloads", menu.windows[0][2])
        self.assertIn("All supported file types", menu.windows[1][2])
        self.assertNotIn("restore", menu.windows[1][2])
        configure.assert_called_once()
        self.assertIs(configure.call_args.kwargs["all_types"], True)

    def test_all_types_can_be_cancelled_without_rewriting_defaults(self):
        settings = smarttar.association_settings()
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"extra": {"application/java-archive": {"previous_default": "java.desktop"}}}))
        with patch.object(smarttar, "configure_association") as configure, patch.object(smarttar, "restore_association") as restore:
            menu = self.desktop(("Current setting is All supported file types", "cancel"))
            smarttar.double_click_settings()
        self.assertIn("restore", menu.windows[0][2])
        configure.assert_not_called()
        restore.assert_not_called()


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.cancelled = "b false\n"
        self.tool = "busctl"
        for patcher in (
            patch.object(smarttar.Progress, "delay", 0.0),
            patch.object(smarttar.shutil, "which", side_effect=lambda name: name if name == self.tool else None),
            patch.object(smarttar, "run_command", side_effect=self.command),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def command(self, *args):
        self.calls.append(args)
        if args[0] == "kdialog":
            return subprocess.CompletedProcess(args, 0, "org.kde.kdialog-42 /ProgressDialog\n", "")
        return subprocess.CompletedProcess(args, 0, self.cancelled if "wasCancelled" in str(args) else "", "")

    def test_quick_work_never_shows_a_window(self):
        with patch.object(smarttar.Progress, "delay", 60):
            with smarttar.Progress("Checking") as progress:
                progress(1, 10)
        self.assertEqual(self.calls, [])

    def test_window_follows_the_work_and_closes(self):
        with smarttar.Progress("Installing Notebook") as progress:
            progress(25, 100)
        self.assertIn(("kdialog", "--title", "SmartTar", "--progressbar", "Installing Notebook", "100"), self.calls)
        self.assertIn(("busctl", "--user", "set-property", "org.kde.kdialog-42", "/ProgressDialog", "org.kde.kdialog.ProgressDialog", "value", "i", "25"), self.calls)
        self.assertEqual(self.calls[-1][-1], "close")

    def test_cancel_button_stops_the_work_and_closes_the_window(self):
        self.cancelled = "b true\n"
        with self.assertRaises(smarttar.Cancelled):
            with smarttar.Progress("Installing") as progress:
                progress(1, 100)
        self.assertEqual(self.calls[-1][-1], "close")
        with smarttar.Progress("Installing a system part", can_cancel=False) as progress:
            progress(1, 100)

    def test_other_dbus_tool_and_missing_window_are_fine(self):
        self.tool = "dbus-send"
        with smarttar.Progress("Installing") as progress:
            progress(50, 100)
        self.assertTrue(any("variant:int32:50" in args for args in self.calls))
        with patch.object(smarttar, "run_command", return_value=subprocess.CompletedProcess([], 1, "", "no display")) as run:
            with smarttar.Progress("Installing") as progress:
                for number in range(5):
                    progress.next_update = 0
                    progress(number, 100)
        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
