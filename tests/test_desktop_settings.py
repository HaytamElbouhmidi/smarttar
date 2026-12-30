"""SmartTar v1.1.0 checks for menu entries, the right-click action and what happens after an update."""

import ast
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import smarttar
from tests import samples


class DesktopSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-settings-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data, self.config = self.root / "data", self.root / "config"
        self.script = self.data / "smarttar/smarttar.py"
        self.handler = self.data / "applications" / smarttar.DESKTOP_ID
        self.icon = self.data / "icons/hicolor/scalable/apps/smarttar.svg"
        self.action = self.data / "kio/servicemenus/smarttar.desktop"
        self.packaged = False
        for patcher in (
            patch.dict(os.environ, {"HOME": str(self.root / "home"), "XDG_DATA_HOME": str(self.data), "XDG_CONFIG_HOME": str(self.config), "XDG_CURRENT_DESKTOP": "KDE"}),
            patch.object(smarttar, "require_desktop_user"),
            patch.object(smarttar.platform, "machine", return_value="x86_64"),
            patch.object(smarttar, "package_installed", side_effect=lambda: self.packaged),
            patch.object(smarttar.shutil, "which", side_effect=lambda name: name if name in ("kdialog", "xdg-mime") else None),
            patch.object(smarttar, "run_command", side_effect=self.command),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def command(self, *args):
        self.assertEqual(args[:3], ("xdg-mime", "query", "default"))
        line = smarttar.default_line(self.config / "mimeapps.list", args[3])
        return subprocess.CompletedProcess(args, 0, (line.partition("=")[2].split(";")[0] if line else "") + "\n", "")

    def validate(self, path):
        if shutil._access_check("/usr/bin/desktop-file-validate", os.F_OK | os.X_OK):
            result = subprocess.run(["/usr/bin/desktop-file-validate", str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def install(self, version="1.0"):
        path = samples.make_tar(self.root / f"notebook-{version}.tar.gz", [("Notebook/notebook", samples.program(), 0o755), ("Notebook/icon.png", samples.PNG, 0o644)])
        info = smarttar.inspect_archive(path)
        smarttar.install_portable(info, info.binaries[0], plan=smarttar.make_plan(smarttar.app_details(info, info.binaries[0]), smarttar.installed_apps()))
        return self.data / "applications/smarttar-notebook.desktop"

    def test_manual_setup_adds_icon_and_right_click_action(self):
        self.assertTrue(smarttar.configure_association(self.script))
        self.assertEqual(self.icon.read_text(), smarttar.SMARTTAR_ICON)
        self.assertEqual(self.action.read_text(), smarttar.right_click_action(f'python3 "{self.script}"'))
        self.assertTrue(os.access(self.action, os.X_OK), "KDE ignores personal right-click actions without this permission")
        self.validate(self.handler)
        smarttar.restore_association()
        self.assertEqual([path for path in (self.handler, self.icon, self.action) if path.exists()], [])

    def test_turning_double_click_off_keeps_smarttar_in_the_menu(self):
        self.assertTrue(smarttar.configure_association(Path(smarttar.__file__).resolve(), all_types=True))
        smarttar.restore_association(keep_menu_entry=True)
        self.assertTrue(self.handler.is_file() and self.icon.is_file() and self.action.is_file())
        self.assertFalse(smarttar.association_settings().exists())
        for mime_type in smarttar.ALL_MIME_TYPES:
            self.assertIsNone(smarttar.default_line(self.config / "mimeapps.list", mime_type))
        self.assertNotIn("application/x-shellscript", self.handler.read_text())
        self.assertIn("application/x-shellscript", self.action.read_text())

    def test_all_types_survive_repeat_setup_migration_and_menu_refresh(self):
        self.script.parent.mkdir(parents=True)
        self.script.write_text("# SmartTar v1.1.0\n")
        self.assertTrue(smarttar.configure_association(self.script, all_types=True))
        self.assertTrue(smarttar.configure_association(self.script))
        expected = {*smarttar.MIME_TYPES, *smarttar.OFFERED_MIME_TYPES, *smarttar.RIGHT_CLICK_MIME_TYPES}
        self.assertEqual(smarttar.chosen_types(), expected)
        fields, _ = smarttar.desktop_fields(self.handler)
        self.assertEqual(set(fields["MimeType"].rstrip(";").split(";")), expected)
        self.validate(self.handler)

        self.packaged = True
        with patch.object(smarttar, "SYSTEM_DESKTOP", self.script), redirect_stdout(io.StringIO()):
            self.assertTrue(smarttar.migrate_to_package())
        after_migration = self.handler.read_text()
        self.assertIn("\nExec=/usr/bin/smarttar %f\n", after_migration)
        self.assertIn("application/x-shellscript;", after_migration)
        self.handler.write_text(after_migration.replace("Name=SmartTar\n", "Name=Old SmartTar\n"))
        smarttar.refresh_handler()
        self.assertEqual(self.handler.read_text(), after_migration)
        self.assertEqual(smarttar.chosen_types(), expected)
        self.assertTrue(smarttar.configure_association(smarttar.SYSTEM_SCRIPT, all_types=False))
        self.assertNotIn("application/x-shellscript", self.handler.read_text())
        self.assertIn("application/x-7z-compressed;", self.handler.read_text())

    def test_package_uses_its_own_icon_and_right_click_action(self):
        self.packaged = True
        smarttar.configure_association(self.script)
        self.assertIn("\nExec=/usr/bin/smarttar %f\n", self.handler.read_text())
        self.assertFalse(self.icon.exists() or self.action.exists())

    def test_menu_entry_from_an_older_version_is_brought_up_to_date(self):
        self.packaged = True
        self.handler.parent.mkdir(parents=True)
        older = "[Desktop Entry]\nType=Application\nName=SmartTar\nExec=/usr/bin/smarttar %f\nNoDisplay=true\nMimeType=application/x-compressed-tar;\n"
        self.handler.write_text(older)
        smarttar.refresh_handler()
        self.assertEqual(self.handler.read_text(), "\n".join(smarttar.handler_fields("/usr/bin/smarttar %f")) + "\n")
        for custom in (older.replace("/usr/bin/smarttar", "/usr/bin/other"), older + "Exec=second\n"):
            self.handler.write_text(custom)
            smarttar.refresh_handler()
            self.assertEqual(self.handler.read_text(), custom)
        self.handler.unlink()
        smarttar.refresh_handler()
        self.assertFalse(self.handler.exists())

    def test_app_menu_entries_are_valid_and_follow_the_switch_to_the_package(self):
        launcher = self.install()
        self.validate(launcher)
        self.assertIn("\nActions=smarttar-remove;\n", launcher.read_text())
        self.assertIn(" --remove notebook\n", launcher.read_text())
        old_command = smarttar.smarttar_command()
        self.packaged = True
        smarttar.refresh_launchers("something else")
        self.assertIn(old_command, launcher.read_text())
        smarttar.refresh_launchers(old_command)
        self.assertIn("\nExec=/usr/bin/smarttar --remove notebook\n", launcher.read_text())
        self.validate(launcher)

    def test_switch_to_the_package_removes_the_personal_copies(self):
        self.script.parent.mkdir(parents=True)
        self.script.write_text("# SmartTar\n")
        smarttar.configure_association(self.script)
        self.packaged = True
        with patch.object(smarttar, "SYSTEM_DESKTOP", self.script), redirect_stdout(io.StringIO()):
            self.assertTrue(smarttar.migrate_to_package())
        self.assertFalse(self.icon.exists() or self.action.exists() or self.script.exists())
        self.assertIn("\nExec=/usr/bin/smarttar %f\n", self.handler.read_text())

    def test_unusual_settings_files_are_never_followed(self):
        settings = smarttar.association_settings()
        settings.parent.mkdir(parents=True)
        victim = self.root / "victim.list"
        victim.write_text(f"[Default Applications]\n{smarttar.MIME_TYPE}={smarttar.DESKTOP_ID};\n")
        settings.write_text(json.dumps({"overrides": {"../victim.list": {"previous_line": "changed", "file_existed": True}}}))
        smarttar.restore_association()
        self.assertIn(smarttar.DESKTOP_ID, victim.read_text())

    def test_setup_question_appears_once_and_only_for_new_types(self):
        with patch.object(smarttar, "ask", return_value="cancel") as ask:
            smarttar.offer_setup()
            smarttar.offer_setup()
            self.assertEqual(ask.call_count, 1)
            with patch.object(smarttar, "MIME_TYPES", (*smarttar.MIME_TYPES, "application/x-future")):
                smarttar.offer_setup()
            self.assertEqual(ask.call_count, 2)
        smarttar.choices_file().write_text("not json")
        with patch.object(smarttar, "ask") as ask:
            smarttar.offer_setup()
        ask.assert_not_called()


class ErrorTextTests(unittest.TestCase):
    def test_every_problem_has_a_plain_title(self):
        cases = {
            smarttar.SmartTarError("Not enough free disk space. This needs about 2 GB, but only 1 GB is free.", "Empty the Trash."): "needs about 2 gb, but only 1 gb is free. empty the trash.",
            smarttar.SmartTarError("Unsafe archive path: '../x'"): "protect",
            smarttar.SmartTarError("Cannot read archive: Error -3"): "damaged",
            PermissionError(13, "Permission denied"): "not allowed",
            FileNotFoundError(2, "No such file"): "not there any more",
            OSError(28, "No space left on device"): "not enough free space",
            OSError(5, "Input/output error"): "could not finish",
            ValueError("strange"): "strange",
        }
        for problem, word in cases.items():
            with self.subTest(problem=str(problem)):
                text, details = smarttar.explain_error(problem)
                self.assertTrue(text.startswith("<b>"))
                self.assertNotIn("Errno", text)
                self.assertIn(word, text.lower().replace("<br><br>", " "))
                self.assertIn(details, ("", str(problem)))

    def test_no_technical_words_in_any_problem_window(self):
        """Read every message from the program itself and check the text that people would see."""
        setup_only = {"migrate_to_package", "desktop_fields", "configure_association", "restore_association", "require_desktop_user", "find_installed", "main", "run_command", "_write_file"}
        tree = ast.parse(Path(smarttar.__file__).read_text(encoding="utf-8"))
        checked = 0
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef) or function.name in setup_only:
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call) or getattr(node.exc.func, "id", "") != "SmartTarError":
                    continue
                texts = []
                for argument in node.exc.args:
                    parts = argument.values if isinstance(argument, ast.JoinedStr) else [argument]
                    texts.append("".join(part.value if isinstance(part, ast.Constant) else "example" for part in parts if isinstance(part, (ast.Constant, ast.FormattedValue))))
                if not texts or not texts[0]:
                    continue
                shown = smarttar.explain_error(smarttar.SmartTarError(*texts))[0]
                checked += 1
                with self.subTest(function=function.name, message=texts[0]):
                    self.assertNotRegex(shown, r"(?i)\b(?:header|metadata|member|traversal|components?|payload|manifest|elf|regular file|inspection|symlink|hardlink|sparse|stream|bytes|entries|entry limit)\b")
        self.assertGreater(checked, 80)

    def test_error_window_keeps_the_technical_text_out_of_sight(self):
        with patch.object(smarttar, "run_command", return_value=subprocess.CompletedProcess([], 0, "", "")) as run, patch.object(smarttar.shutil, "which", return_value="kdialog"), redirect_stderr(io.StringIO()):
            smarttar.show_problem(smarttar.SmartTarError("Cannot read archive: Error -3 while decompressing data"))
        self.assertIn("--detailedsorry", run.call_args.args)
        self.assertNotIn("Error -3", run.call_args.args[-2])
        self.assertIn("Error -3", run.call_args.args[-1])


if __name__ == "__main__":
    unittest.main()
