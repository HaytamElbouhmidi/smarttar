"""SmartTar v1.0.0 checks for reading names and icons from AppImages without running them."""

import hashlib
import os
from pathlib import Path
import random
import shutil
import tempfile
import unittest
from unittest.mock import patch

import smarttar
from tests import samples


class AppImageDetailTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-image-details-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        host = patch.object(smarttar.platform, "machine", return_value="x86_64")
        host.start()
        self.addCleanup(host.stop)

    def inspect(self, compression="gzip", name="Sketchpad-1.0.AppImage", **options):
        return smarttar.inspect_appimage(samples.make_appimage(self.root / name, compression, **options))

    def test_name_version_and_icon_come_from_inside_the_app(self):
        for compression in ("gzip", "xz", "zstd"):
            if compression == "zstd" and smarttar.zstd is None and shutil.which("zstd") is None:
                continue
            with self.subTest(compression=compression):
                info = self.inspect(compression)
                details = info.details
                self.assertEqual((details.name, details.version, details.comment), ("Sketchpad", "2.4.1", "Draw quick sketches"))
                self.assertEqual((details.categories, details.wm_class), ("Graphics;", "Sketchpad"))
                self.assertEqual((details.mime_types, details.arguments), ("image/svg+xml;x-scheme-handler/sketchpad;", ("%U",)))
                self.assertIn(b"#167c80", info.icon_data)
                self.assertEqual(smarttar.icon_suffix(info.icon_data), ".svg")

    def test_picture_made_of_several_blocks_is_complete(self):
        info = self.inspect("blocks")
        self.assertEqual((info.details.name, info.details.categories), ("Big Picture", "AudioVideo;"))
        self.assertEqual(hashlib.sha256(info.icon_data).hexdigest(), "ad7f2b1597d4d6203ecb81cf0fbca151d88ffd6588b1e78c89a7970731fcffd5")

    def test_folder_with_many_files_is_read_completely(self):
        path = self.root / "many.AppImage"
        samples.make_appimage(path, "blocks")
        with path.open("rb") as source:
            image = smarttar._Squashfs(source, path.stat().st_size - 20480, path.stat().st_size)
            image.budget = 5000
            self.assertEqual(len(image.folder(image.find("many"))), 700)
            self.assertEqual(image.read_file("many/file-with-a-rather-long-name-0699.txt"), b"x")
            self.assertEqual(image.read_file("many/missing.txt"), b"")
            self.assertEqual(image.read_file("many"), b"")

    def test_unknown_or_damaged_image_only_means_a_plain_menu_entry(self):
        path = samples.make_appimage(self.root / "Sketchpad-1.0.AppImage")
        original = path.read_bytes()
        start = original.rindex(b"hsqs")
        generator = random.Random(7)
        for round_number in range(120):
            data = bytearray(original)
            if round_number < 20:
                del data[start + 96 + round_number * 40:]
            else:
                for _ in range(12):
                    data[generator.randrange(start, start + 1400)] = generator.randrange(256)
            path.write_bytes(data)
            info = smarttar.inspect_appimage(path)
            self.assertEqual(info.kind, "appimage")
            self.assertIn(smarttar.icon_suffix(info.icon_data), ("", ".svg", ".png", ".xpm"))

    def test_nothing_is_started_while_looking_inside(self):
        path = samples.make_appimage(self.root / "Sketchpad.AppImage")
        with patch.object(smarttar.subprocess, "Popen", side_effect=AssertionError("Nothing may be started")), \
                patch.object(smarttar.os, "system", side_effect=AssertionError("Nothing may be started")):
            self.assertEqual(smarttar.inspect_appimage(path).details.name, "Sketchpad")
        self.assertFalse(os.access(path, os.X_OK))

    def test_installed_menu_entry_uses_the_real_name_and_icon(self):
        info = self.inspect()
        folder = smarttar.install_appimage(info, self.root / "apps", self.root / "menu", plan=smarttar.make_plan(info.details, []))
        self.assertEqual(folder.name, "sketchpad")
        entry = (self.root / "menu/smarttar-sketchpad.desktop").read_text()
        self.assertIn("\nName=Sketchpad\n", entry)
        self.assertIn(f"\nIcon={folder}/icon.svg\n", entry)
        self.assertIn('Sketchpad-1.0.AppImage" %U\n', entry)
        self.assertNotIn("--no-sandbox", entry)
        self.assertEqual((folder / "icon.svg").read_bytes(), info.icon_data)

    def test_older_appimages_get_a_fallback_when_fuse_2_is_missing(self):
        info = self.inspect(extra=b"dlopen libfuse.so.2")
        self.assertTrue(info.needs_fuse2)
        for available, expected in ((True, False), (False, True)):
            with self.subTest(available=available), patch.object(smarttar, "fuse2_available", return_value=available):
                name = f"menu-{available}"
                smarttar.install_appimage(info, self.root / f"apps-{available}", self.root / name)
                entry = (self.root / name / "smarttar-sketchpad-1.0.desktop").read_text()
                self.assertEqual("Exec=env APPIMAGE_EXTRACT_AND_RUN=1 " in entry, expected)
        self.assertFalse(self.inspect(name="Newer.AppImage").needs_fuse2)

    def test_wrong_computer_type_says_what_to_download(self):
        with self.assertRaisesRegex(smarttar.SmartTarError, "aarch64, but this computer is x86_64") as raised:
            self.inspect(machine=183)
        self.assertIn("amd64 or x64", raised.exception.hint)


if __name__ == "__main__":
    unittest.main()
