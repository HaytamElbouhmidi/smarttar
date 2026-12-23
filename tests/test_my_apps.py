"""SmartTar v1.0.0 checks for updating, listing, opening and removing installed apps."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
import io
from unittest.mock import patch

import smarttar
from tests import samples


class MyAppsCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-my-apps-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.home = self.root / "home"
        self.apps, self.menu = self.home / ".local/opt/smarttar", self.home / ".local/share/applications"
        (self.home / "Downloads").mkdir(parents=True)
        for patcher in (
            patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": "", "XDG_CONFIG_HOME": "", "XDG_CURRENT_DESKTOP": "KDE"}),
            patch.object(smarttar.platform, "machine", return_value="x86_64"),
            patch.object(smarttar, "package_installed", return_value=True),
            patch.object(smarttar, "refresh_kde_cache", return_value=[]),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def download(self, version, contents=None, name="notebook"):
        files = contents or [("Notebook/notebook", samples.program() + version.encode(), 0o755), ("Notebook/resources/icon.png", samples.PNG, 0o644)]
        return samples.make_tar(self.home / "Downloads" / f"{name}-{version}-linux-x64.tar.xz", files)

    def install(self, path, keep_both=False):
        info = smarttar.inspect_archive(path)
        plan = smarttar.make_plan(smarttar.app_details(info, info.binaries[0]), smarttar.installed_apps(), keep_both=keep_both)
        return smarttar.install_portable(info, info.binaries[0], plan=plan)

    def titles(self):
        return [app.title for app in smarttar.installed_apps()]

    def trash(self):
        folder = self.home / ".local/share/Trash/files"
        return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []

    def leftovers(self):
        return [path.name for path in self.apps.iterdir() if path.name.startswith(".")]


class UpdateTests(MyAppsCase):
    def test_update_keeps_one_app_and_one_menu_entry(self):
        folder = self.install(self.download("1.8.0"))
        entry = (self.menu / "smarttar-notebook.desktop").read_text()
        self.assertEqual(self.install(self.download("1.9.0")), folder)
        self.assertEqual(self.titles(), ["Notebook 1.9.0"])
        self.assertTrue((folder / "payload/Notebook/notebook").read_bytes().endswith(b"1.9.0"))
        self.assertEqual((self.menu / "smarttar-notebook.desktop").read_text(), entry, "Pinned shortcuts must keep working")
        self.assertEqual((self.trash(), self.leftovers()), (["notebook"], []))
        trashed = self.home / ".local/share/Trash/files/notebook"
        self.assertTrue((trashed / "payload/Notebook/notebook").read_bytes().endswith(b"1.8.0"))
        self.assertIn(f"\nPath={self.apps}/notebook-1.8.0\n", (self.home / ".local/share/Trash/info/notebook.trashinfo").read_text())
        trashed.rename(self.apps / "notebook-1.8.0")  # This is what Restore in the Trash does.
        self.assertEqual(self.titles(), ["Notebook 1.8.0", "Notebook 1.9.0"])

    def test_app_from_an_earlier_smarttar_is_listed_and_replaced(self):
        old = self.apps / "notebook-1.7.0-linux-x64"
        (old / "payload/Notebook").mkdir(parents=True)
        (old / "payload/Notebook/notebook").write_bytes(samples.program())
        (old / "smarttar.json").write_text(json.dumps({"smarttar_version": "0.4.0", "archive": "notebook-1.7.0-linux-x64.tar.gz", "entry": "Notebook/notebook"}))
        self.menu.mkdir(parents=True)
        launcher = self.menu / "smarttar-notebook-1.7.0-linux-x64.desktop"
        launcher.write_text(f'[Desktop Entry]\nType=Application\nName=notebook-1.7.0-linux-x64\nExec="{old}/payload/Notebook/notebook"\n')
        self.assertEqual(self.titles(), ["Notebook 1.7.0"])
        self.assertEqual(self.install(self.download("1.8.0")).name, "notebook")
        self.assertEqual(self.titles(), ["Notebook 1.8.0"])
        self.assertFalse(launcher.exists())
        self.assertEqual(self.trash(), ["notebook-1.7.0-linux-x64"])

    def test_both_versions_can_stay(self):
        self.install(self.download("1.8.0"))
        folder = self.install(self.download("1.9.0"), keep_both=True)
        self.assertEqual(folder.name, "notebook-1.9.0")
        self.assertEqual([app.name for app in smarttar.installed_apps()], ["Notebook", "Notebook 1.9.0"])
        self.assertEqual(self.trash(), [])

    def test_different_apps_never_share_a_folder(self):
        installed = [smarttar.InstalledApp("c", self.apps / "c", self.menu / "smarttar-c.desktop", "C++")]
        self.assertEqual(smarttar.make_plan(smarttar.AppDetails(name="C#"), installed).slug, "c-2")
        self.assertEqual(smarttar.make_plan(smarttar.AppDetails(name="日本"), []).slug, "app")

    def test_names_in_any_language_can_be_installed_and_updated(self):
        for version in ("1.0", "2.0"):
            self.install(samples.make_tar(self.home / "Downloads" / f"記事本-{version}.tar.xz", [("記事本/記事本", samples.program(), 0o755)]))
        image = samples.make_appimage(self.home / "Downloads/приложение.AppImage", "blocks")
        info = smarttar.inspect_appimage(image)
        smarttar.install_appimage(info, plan=smarttar.make_plan(info.details, smarttar.installed_apps()))
        self.assertEqual(self.titles(), ["Big Picture", "記事本 2.0"])
        self.assertIn("\nName=記事本\n", (self.menu / "smarttar-app.desktop").read_text())

    def test_failed_update_brings_the_old_version_back(self):
        folder = self.install(self.download("1.8.0"))
        entry = (self.menu / "smarttar-notebook.desktop").read_bytes()
        newer = self.download("1.9.0")
        for broken in ("write_launcher", "write_desktop_file"):
            with self.subTest(broken=broken), patch.object(smarttar, broken, side_effect=OSError("Synthetic failure")):
                with self.assertRaises(OSError):
                    self.install(newer)
            self.assertEqual(self.titles(), ["Notebook 1.8.0"])
            self.assertTrue((folder / "payload/Notebook/notebook").read_bytes().endswith(b"1.8.0"))
            self.assertEqual((self.menu / "smarttar-notebook.desktop").read_bytes(), entry)
            self.assertEqual((self.trash(), self.leftovers()), ([], []))

    def test_old_version_is_kept_when_there_is_no_usable_trash(self):
        self.install(self.download("1.8.0"))
        with patch.object(smarttar, "move_to_trash", side_effect=OSError("No Trash")):
            self.install(self.download("1.9.0"))
        self.assertEqual(self.titles(), ["Notebook 1.9.0"])
        kept = [name for name in self.leftovers() if name.startswith(".previous-notebook-")]
        self.assertEqual(len(kept), 1)

    def test_files_that_an_app_saved_in_its_folder_are_noticed(self):
        folder = self.install(self.download("1.8.0"))
        app = smarttar.installed_apps()[0]
        self.assertFalse(smarttar.keeps_own_files(app))
        settings = folder / "payload/Notebook/settings.ini"
        settings.write_text("theme=dark\n")
        os.utime(settings, (folder.stat().st_mtime + 60,) * 2)
        self.assertTrue(smarttar.keeps_own_files(app))


class RemoveTests(MyAppsCase):
    def test_removed_app_can_be_restored_from_the_trash(self):
        folder = self.install(self.download("1.8.0"))
        app = smarttar.installed_apps()[0]
        (self.home / "Desktop").mkdir()
        smarttar.desktop_shortcut(app).symlink_to(app.launcher)
        smarttar.remove_app(app)
        self.assertEqual((smarttar.installed_apps(), self.trash()), ([], ["notebook"]))
        self.assertFalse(app.launcher.exists())
        self.assertFalse(os.path.lexists(smarttar.desktop_shortcut(app)))
        note = (self.home / ".local/share/Trash/info/notebook.trashinfo").read_text()
        self.assertTrue(note.startswith("[Trash Info]\nPath=" + str(folder).replace(" ", "%20")))
        self.assertIn("\nDeletionDate=20", note)
        (self.home / ".local/share/Trash/files/notebook").rename(folder)
        restored = smarttar.installed_apps()[0]
        with patch.object(smarttar, "start_app", return_value=""):
            smarttar.open_installed(restored)
        self.assertTrue(restored.launcher.is_file(), "Opening a restored app puts it back into the menu")

    def test_trash_never_overwrites_an_earlier_item(self):
        for _ in range(3):
            self.install(self.download("1.8.0"))
            smarttar.remove_app(smarttar.installed_apps()[0])
        self.assertEqual(self.trash(), ["notebook", "notebook.2", "notebook.3"])

    def test_app_stays_complete_when_the_trash_does_not_work(self):
        folder = self.install(self.download("1.8.0"))
        app = smarttar.installed_apps()[0]
        real = Path.rename

        def refuse(path, target):
            if "Trash" in str(target):
                raise OSError(18, "Invalid cross-device link")
            return real(path, target)

        with patch.object(Path, "rename", refuse), self.assertRaises(OSError):
            smarttar.remove_app(app)
        self.assertTrue(folder.is_dir() and app.launcher.is_file())
        self.assertEqual(list((self.home / ".local/share/Trash/info").iterdir()), [])

    def test_list_and_remove_from_the_command_line(self):
        self.install(self.download("1.8.0"))
        output = io.StringIO()
        with redirect_stdout(output), patch.object(smarttar.os, "geteuid", return_value=1000):
            for arguments in (["--list"], ["--remove", "Notebook", "--yes"], ["--list"]):
                with patch.object(sys, "argv", ["smarttar", *arguments]):
                    self.assertEqual(smarttar.main(), 0)
        self.assertEqual(output.getvalue(), "notebook\tNotebook 1.8.0\nMoved Notebook 1.8.0 to the Trash.\n")

    def test_install_from_the_command_line_and_unknown_names(self):
        path = self.download("1.8.0")
        output = io.StringIO()
        with redirect_stdout(output), patch.object(smarttar.os, "geteuid", return_value=1000), patch.object(sys, "argv", ["smarttar", "--install", str(path)]):
            self.assertEqual(smarttar.main(), 0)
        self.assertIn("Installed Notebook 1.8.0 in", output.getvalue())
        with self.assertRaisesRegex(smarttar.SmartTarError, "No installed app"):
            smarttar.find_installed("something-else")

    def test_damaged_notes_do_not_break_the_list(self):
        self.install(self.download("1.8.0"))
        for name, text in {"broken": "{", "list": "[]", "empty": "{}"}.items():
            (self.apps / name).mkdir()
            (self.apps / name / "smarttar.json").write_text(text)
        (self.apps / "no-notes").mkdir()
        self.assertEqual(self.titles(), ["Notebook 1.8.0"])


@unittest.skipUnless(shutil.which("cc"), "A C compiler makes a program that can really run")
class OpenTests(MyAppsCase):
    def build(self, source, *flags):
        folder = self.root / "build"
        folder.mkdir(exist_ok=True)
        (folder / "app.c").write_text(source)
        subprocess.run(["cc", "-O1", "-o", str(folder / "app"), str(folder / "app.c"), *flags], check=True, capture_output=True)
        return (folder / "app").read_bytes()

    def test_app_opens_in_its_own_folder_and_problems_are_explained(self):
        good = self.build('#include <stdio.h>\nint main(void) { return fopen("data.txt", "r") ? 0 : 7; }\n')
        self.install(self.download("1.0", [("Notebook/notebook", good, 0o755), ("Notebook/data.txt", b"x", 0o644), ("Notebook/libX11.so", b"x", 0o644)]))
        self.assertEqual(smarttar.start_app(smarttar.installed_apps()[0]), "")
        bad = self.build('#include <stdio.h>\nint main(void) { fputs("error while loading shared libraries: libexample.so.4: cannot open shared object file\\n", stderr); return 127; }\n')
        self.install(self.download("2.0", [("Notebook/notebook", bad, 0o755), ("Notebook/libX11.so", b"x", 0o644)]))
        problem = smarttar.start_app(smarttar.installed_apps()[0])
        self.assertIn("libexample.so.4", problem)
        self.assertIn("It needs the system part libexample.so.4", smarttar.why_it_stopped(problem))

    def test_running_app_is_noticed(self):
        program = self.build("#include <unistd.h>\nint main(void) { sleep(30); return 0; }\n")
        folder = self.install(self.download("1.0", [("Notebook/notebook", program, 0o755), ("Notebook/libX11.so", b"x", 0o644)]))
        app = smarttar.installed_apps()[0]
        self.assertFalse(smarttar.app_is_running(app))
        process = subprocess.Popen([str(folder / "payload/Notebook/notebook")])
        try:
            self.assertTrue(smarttar.app_is_running(app))
        finally:
            process.kill()
            process.wait()
        self.assertFalse(smarttar.app_is_running(app))

    def test_libraries_are_listed_without_starting_the_program(self):
        folder = self.root / "app"
        folder.mkdir()
        (folder / "app").write_bytes(self.build('#include <math.h>\n#include <stdlib.h>\nint main(int c, char **v) { return (int)cos(atof(v[c - 1])); }\n', "-lm"))
        with patch.object(smarttar.subprocess, "run", side_effect=AssertionError("The program may not run")):
            needed = smarttar.needed_libraries(folder / "app")
        self.assertIn("libc.so.6", needed)
        with patch.object(smarttar, "system_libraries", return_value={"libm.so.6"}):
            self.assertEqual(smarttar.missing_libraries(folder / "app", folder), ["libc.so.6"])
            (folder / "libc.so.6").write_bytes(b"bundled")
            self.assertEqual(smarttar.missing_libraries(folder / "app", folder), [])
        self.assertEqual(smarttar.needed_libraries(Path(__file__)), [])


if __name__ == "__main__":
    unittest.main()
