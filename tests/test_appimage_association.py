"""SmartTar v1.1.0 file type setup, upgrade and rollback checks."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import smarttar


class AppImageAssociationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-appimage-mime-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "data"
        self.config = self.root / "config"
        self.config.mkdir()
        self.start_patch(patch.dict(os.environ, {
            "XDG_DATA_HOME": str(self.data),
            "XDG_CONFIG_HOME": str(self.config),
            "XDG_CURRENT_DESKTOP": "KDE:DEsk",
        }))
        self.start_patch(patch.object(smarttar.shutil, "which", return_value="/test/mock"))
        self.start_patch(patch.object(smarttar, "run_command", side_effect=self.command))

    def start_patch(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def command(self, *args):
        if args[:3] == ("xdg-mime", "query", "default"):
            mime_type = args[3]
            current = ""
            for name in ("kde-mimeapps.list", "mimeapps.list"):
                line = smarttar.default_line(self.config / name, mime_type)
                if line:
                    current = line.partition("=")[2].strip().split(";")[0]
                    break
            return subprocess.CompletedProcess(args, 0, current + "\n", "")
        if args[0] in ("kbuildsycoca6", "update-desktop-database", "update-mime-database"):
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(f"Unexpected association command: {args!r}")

    def initial_preferences(self):
        original = (
            "# Existing choices\n[Default Applications]\n"
            "text/plain=org.kde.kate.desktop;\n"
            f"{smarttar.MIME_TYPE}=org.kde.ark.desktop;\n"
            "application/vnd.appimage=appimagelauncher.desktop;\n"
            "application/x-iso9660-appimage=legacy-launcher.desktop;\n"
            "application/x-appimage=custom-launcher.desktop;fallback.desktop;\n"
        )
        (self.config / "mimeapps.list").write_text(original)
        return original

    def configure(self, **options):
        return smarttar.configure_association(self.root / "SmartTar path/smarttar.py", **options)

    def test_handler_advertises_only_download_types(self):
        self.initial_preferences()
        self.assertTrue(self.configure())
        handler = (self.data / "applications" / smarttar.DESKTOP_ID).read_text()
        mime_line = next(line for line in handler.splitlines() if line.startswith("MimeType="))
        declared = set(mime_line.partition("=")[2].split(";")) - {""}
        self.assertEqual(declared, {*smarttar.MIME_TYPES, *smarttar.OFFERED_MIME_TYPES})
        self.assertEqual(len(smarttar.MIME_TYPES), len(set(smarttar.MIME_TYPES)))
        self.assertFalse(set(smarttar.MIME_TYPES) & set(smarttar.OFFERED_MIME_TYPES))
        for mime_type in ("application/x-executable", "application/octet-stream", "application/x-sharedlib", "application/x-shellscript", "text/plain", "text/html"):
            self.assertNotIn(mime_type, declared)

    def test_only_types_that_hold_apps_become_the_default(self):
        original = self.initial_preferences()
        self.configure()
        changed = (self.config / "mimeapps.list").read_text()
        for mime_type in smarttar.EXTRA_MIME_TYPES:
            self.assertNotIn(mime_type + "=", changed)
        self.assertIn("text/plain=org.kde.kate.desktop;\n", changed)
        self.assertIn("application/zip", smarttar.MIME_TYPES)
        for mime_type in ("application/x-7z-compressed", "application/vnd.rar", "application/x-ms-dos-executable", "application/x-java-archive"):
            self.assertNotIn(mime_type, smarttar.MIME_TYPES)
        smarttar.restore_association()
        self.assertEqual((self.config / "mimeapps.list").read_text(), original)

    def test_switching_back_to_standard_restores_only_the_extra_types(self):
        generic = self.config / "mimeapps.list"
        kde = self.config / "kde-mimeapps.list"
        original = self.initial_preferences() + "application/x-7z-compressed=ark.desktop;fallback.desktop;\n"
        kde_original = "[Default Applications]\napplication/x-shellscript=org.kde.kate.desktop;\n"
        generic.write_text(original)
        kde.write_text(kde_original)
        self.assertTrue(self.configure())
        standard = {path: path.read_bytes() for path in self.config.glob("*mimeapps.list")}
        self.assertTrue(self.configure(all_types=True))
        self.assertEqual(smarttar.chosen_types(), set(smarttar.ALL_MIME_TYPES))
        for path in standard:
            for mime_type in smarttar.ALL_MIME_TYPES:
                with self.subTest(path=path.name, mime_type=mime_type):
                    self.assertEqual(smarttar.default_line(path, mime_type), f"{mime_type}={smarttar.DESKTOP_ID};\n")
        self.assertTrue(self.configure(all_types=False))
        self.assertEqual(smarttar.chosen_types(), set(smarttar.MIME_TYPES))
        for path, contents in standard.items():
            self.assertEqual(path.read_bytes(), contents)
        smarttar.restore_association()
        self.assertEqual(generic.read_text(), original)
        self.assertEqual(kde.read_text(), kde_original)
        self.assertFalse((self.config / "desk-mimeapps.list").exists())

    def test_extra_types_keep_later_user_choices_across_multiple_opt_ins(self):
        mimeapps = self.config / "mimeapps.list"
        original = self.initial_preferences()
        mimeapps.write_text(original + "application/java-archive=original.desktop;\n")
        self.assertTrue(self.configure(all_types=True))
        newer = "application/java-archive=newer.desktop;backup.desktop;\n"
        smarttar.write_default_line(mimeapps, newer, "application/java-archive")
        self.assertTrue(self.configure(all_types=False))
        self.assertEqual(smarttar.default_line(mimeapps, "application/java-archive"), newer)
        self.assertTrue(self.configure(all_types=True))
        self.assertTrue(self.configure())
        shell = "application/x-shellscript"
        smarttar.write_default_line(mimeapps, f"{shell}={smarttar.DESKTOP_ID};editor.desktop;\n", shell)
        smarttar.restore_association()
        self.assertEqual(mimeapps.read_text(), original + newer + f"{shell}=editor.desktop;\n")

    def test_new_types_after_an_update_remember_their_own_previous_app(self):
        original = "[Default Applications]\napplication/zip=org.kde.ark.desktop;\napplication/x-xz-compressed-tar=special.desktop;\n"
        (self.config / "mimeapps.list").write_text(original)
        with patch.object(smarttar, "MORE_MIME_TYPES", ()), patch.object(smarttar, "MIME_TYPES", (smarttar.MIME_TYPE, *smarttar.APPIMAGE_MIME_TYPES)):
            self.configure()
        settings = self.config / "smarttar/association.json"
        older = json.loads(settings.read_text())
        older.pop("types")
        settings.write_text(json.dumps(older))
        self.configure()
        self.assertEqual(json.loads(settings.read_text())["types"]["application/zip"]["previous_default"], "org.kde.ark.desktop")
        smarttar.restore_association()
        self.assertEqual((self.config / "mimeapps.list").read_text().strip(), original.strip())

    def test_reapply_remembers_the_latest_choice_in_system_settings(self):
        self.initial_preferences()
        self.assertTrue(self.configure())
        config = self.config / "kde-mimeapps.list"
        alternative = "application/zip=new.desktop;backup.desktop;\n"
        smarttar.write_default_line(config, alternative, "application/zip")
        self.assertTrue(self.configure(all_types=True))
        smarttar.restore_association()
        self.assertEqual(smarttar.default_line(config, "application/zip"), alternative)

    def test_answer_is_missing_only_for_types_the_desktop_does_not_know(self):
        nothing = subprocess.CompletedProcess([], 0, "\n", "")
        types = self.data / "mime/application"
        types.mkdir(parents=True)
        with patch.dict(os.environ, {"XDG_DATA_DIRS": str(self.root / "none")}):
            self.assertFalse(smarttar.default_confirmed("application/x-appimage", nothing), "Without a type list this must stay a warning")
            (types / "x-compressed-tar.xml").write_text("<mime-type/>")
            self.assertTrue(smarttar.default_confirmed("application/x-appimage", nothing))
            self.assertFalse(smarttar.default_confirmed(smarttar.MIME_TYPE, nothing))
            other = subprocess.CompletedProcess([], 0, "org.kde.ark.desktop\n", "")
            self.assertFalse(smarttar.default_confirmed("application/x-appimage", other))

    def test_each_desktop_gets_each_specific_association(self):
        self.initial_preferences()
        self.configure()
        for filename in ("mimeapps.list", "kde-mimeapps.list", "desk-mimeapps.list"):
            for mime_type in smarttar.MIME_TYPES:
                with self.subTest(filename=filename, mime_type=mime_type):
                    self.assertEqual(smarttar.default_line(self.config / filename, mime_type), f"{mime_type}={smarttar.DESKTOP_ID};\n")

    def test_restore_preserves_all_original_handlers_and_unrelated_preferences(self):
        original = self.initial_preferences()
        self.configure()
        smarttar.restore_association()
        self.assertEqual((self.config / "mimeapps.list").read_text(), original)
        self.assertFalse((self.config / "kde-mimeapps.list").exists())
        self.assertFalse((self.config / "desk-mimeapps.list").exists())

    def test_reinstall_retains_original_appimage_rollback_snapshot(self):
        original = self.initial_preferences()
        self.configure()
        self.configure()
        smarttar.restore_association()
        self.assertEqual((self.config / "mimeapps.list").read_text(), original)

    def test_upgrade_from_tar_only_snapshot_preserves_old_tar_and_appimage_choices(self):
        original = self.initial_preferences()
        mimeapps = self.config / "mimeapps.list"
        smarttar.write_default_line(mimeapps, f"{smarttar.MIME_TYPE}={smarttar.DESKTOP_ID};\n")
        settings = self.config / "smarttar/association.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({
            "previous_default": "org.kde.ark.desktop",
            "overrides": {
                "mimeapps.list": {
                    "previous_line": f"{smarttar.MIME_TYPE}=org.kde.ark.desktop;\n",
                    "file_existed": True,
                },
            },
        }))
        self.configure()
        smarttar.restore_association()
        self.assertEqual(mimeapps.read_text(), original)

    def test_later_user_appimage_choice_is_not_overwritten_on_uninstall(self):
        self.initial_preferences()
        self.configure()
        mimeapps = self.config / "kde-mimeapps.list"
        smarttar.write_default_line(mimeapps, "application/vnd.appimage=user-choice.desktop;\n", "application/vnd.appimage")
        smarttar.restore_association()
        self.assertEqual(smarttar.default_line(mimeapps, "application/vnd.appimage"), "application/vnd.appimage=user-choice.desktop;\n")

    def test_later_appimage_fallback_is_retained_on_uninstall(self):
        self.initial_preferences()
        self.configure()
        mimeapps = self.config / "desk-mimeapps.list"
        smarttar.write_default_line(mimeapps, f"application/vnd.appimage={smarttar.DESKTOP_ID};later-choice.desktop;\n", "application/vnd.appimage")
        smarttar.restore_association()
        self.assertEqual(smarttar.default_line(mimeapps, "application/vnd.appimage"), "application/vnd.appimage=later-choice.desktop;\n")

    def test_partial_activation_is_reported_instead_of_claiming_success(self):
        self.initial_preferences()
        real_command = self.command

        def unresolved(*args):
            result = real_command(*args)
            if args == ("xdg-mime", "query", "default", "application/vnd.appimage"):
                return subprocess.CompletedProcess(args, 0, "other.desktop\n", "")
            return result

        with patch.object(smarttar, "run_command", side_effect=unresolved):
            self.assertFalse(self.configure())


@unittest.skipUnless(shutil.which("xdg-mime"), "The real xdg-mime resolver is required")
class AppImageXdgTests(unittest.TestCase):
    def test_real_resolver_selects_and_restores_all_supported_types(self):
        with tempfile.TemporaryDirectory(prefix="smarttar-appimage-xdg-") as temporary:
            root = Path(temporary)
            config = root / "config"
            data = root / "data"
            apps = data / "applications"
            config.mkdir()
            apps.mkdir(parents=True)
            previous = "previous-appimage-handler.desktop"
            executable = shutil.which("true")
            self.assertIsNotNone(executable)
            (apps / previous).write_text(
                "[Desktop Entry]\nType=Application\nName=Previous test handler\n"
                f"Exec={executable} %f\nMimeType={';'.join(smarttar.ALL_MIME_TYPES)};\n"
            )
            original = "[Default Applications]\n" + "".join(f"{mime_type}={previous};\n" for mime_type in smarttar.ALL_MIME_TYPES)
            (config / "mimeapps.list").write_text(original)
            environment = {
                "XDG_CONFIG_HOME": str(config),
                "XDG_DATA_HOME": str(data),
                "XDG_CONFIG_DIRS": str(root / "system-config"),
                "XDG_DATA_DIRS": str(root / "system-data"),
                "XDG_CURRENT_DESKTOP": "DEsk",
                "DESKTOP_SESSION": "desk",
                "KDE_FULL_SESSION": "",
                "KDE_SESSION_VERSION": "",
                "GNOME_DESKTOP_SESSION_ID": "",
            }
            real_which = shutil.which

            def dependencies(command, *args, **kwargs):
                if command == "kdialog":
                    return "/test/unused-kdialog"
                if command == "kbuildsycoca6":
                    return None
                return real_which(command, *args, **kwargs)

            def query(mime_type):
                result = subprocess.run(
                    ["xdg-mime", "query", "default", mime_type],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.strip()

            with patch.dict(os.environ, environment):
                with patch.object(smarttar.shutil, "which", side_effect=dependencies):
                    for mime_type in smarttar.ALL_MIME_TYPES:
                        self.assertEqual(query(mime_type), previous)
                    script = Path(smarttar.__file__).resolve()
                    self.assertTrue(smarttar.configure_association(script))
                    for mime_type in smarttar.ALL_MIME_TYPES:
                        expected = smarttar.DESKTOP_ID if mime_type in smarttar.MIME_TYPES else previous
                        self.assertEqual(query(mime_type), expected, mime_type)
                    self.assertTrue(smarttar.configure_association(script, all_types=True))
                    for mime_type in smarttar.ALL_MIME_TYPES:
                        self.assertEqual(query(mime_type), smarttar.DESKTOP_ID)
                    smarttar.restore_association()
                    for mime_type in smarttar.ALL_MIME_TYPES:
                        self.assertEqual(query(mime_type), previous)
            self.assertEqual((config / "mimeapps.list").read_text(), original)


if __name__ == "__main__":
    unittest.main()
