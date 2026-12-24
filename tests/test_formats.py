"""SmartTar v1.0.0 checks for every download format, including damaged and dangerous files."""

import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch
import zipfile

import smarttar
from tests import samples


HAS_ZSTD = smarttar.zstd is not None or shutil.which("zstd") is not None
CAN_MAKE_ZSTD = shutil.which("zstd") is not None
HAS_BSDTAR = shutil.which("bsdtar") is not None
FILES = [("Notebook/notebook", samples.program(), 0o755), ("Notebook/readme.txt", b"Read me\n", 0o644), ("Notebook/data/deep/file.bin", bytes(range(256)) * 20, 0o644)]


class FormatCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-formats-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        host = patch.object(smarttar.platform, "machine", return_value="x86_64")
        host.start()
        self.addCleanup(host.stop)

    def unpack(self, path):
        info = smarttar.inspect_archive(path)
        target = self.root / "unpacked"
        shutil.rmtree(target, ignore_errors=True)
        smarttar.unpack_checked(info, target)
        return info, target

    def assert_refused(self, path, pattern):
        with self.assertRaisesRegex(smarttar.SmartTarError, pattern):
            smarttar.inspect_archive(path)


class ArchiveFormatTests(FormatCase):
    def test_every_tar_ending_is_inspected_and_unpacked(self):
        endings = [".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tbz", ".tb2", ".tar.lzma"]
        if HAS_ZSTD and CAN_MAKE_ZSTD:
            endings.extend((".tar.zst", ".tzst"))
        for ending in endings:
            with self.subTest(ending=ending):
                info, target = self.unpack(samples.make_tar(self.root / f"notebook-2.1{ending}", FILES, [("Notebook/latest", "notebook")]))
                self.assertEqual(info.kind, "portable")
                self.assertEqual(info.binaries, ("Notebook/notebook",))
                self.assertEqual((target / "Notebook/data/deep/file.bin").read_bytes(), bytes(range(256)) * 20)
                self.assertEqual(stat.S_IMODE((target / "Notebook/notebook").stat().st_mode), 0o755)
                self.assertEqual(stat.S_IMODE((target / "Notebook/readme.txt").stat().st_mode), 0o644)
                self.assertEqual(os.readlink(target / "Notebook/latest"), "notebook")

    def test_contents_decide_the_format_when_the_name_is_wrong(self):
        mislabeled = self.root / "notebook.tar.gz"
        mislabeled.write_bytes(samples.pack(samples.tar_bytes(FILES), ".xz"))
        self.assertEqual(smarttar.inspect_archive(mislabeled).container, "xz")
        plain = self.root / "notebook-2.tgz"
        plain.write_bytes(samples.tar_bytes(FILES))
        self.assertEqual(smarttar.inspect_archive(plain).container, "tar")
        nameless = self.root / "download"
        nameless.write_bytes(samples.pack(samples.tar_bytes(FILES), ".gz"))
        self.assertEqual(smarttar.inspect_archive(nameless).binaries, ("Notebook/notebook",))

    def test_zip_keeps_permissions_and_links(self):
        info, target = self.unpack(samples.make_zip(self.root / "Notebook-linux.zip", FILES, [("Notebook/latest", "notebook")]))
        self.assertEqual((info.kind, info.container), ("portable", "zip"))
        self.assertTrue(os.access(target / "Notebook/notebook", os.X_OK))
        self.assertFalse(os.access(target / "Notebook/readme.txt", os.X_OK))
        self.assertEqual(os.readlink(target / "Notebook/latest"), "notebook")

    def test_zip_from_windows_gets_its_program_permission_back(self):
        files = [("Puzzle.x86_64", samples.program(), 0), ("UnityPlayer.so", samples.program(), 0), ("Puzzle_Data/level", b"level data", 0), ("start.sh", samples.script(), 0)]
        info, target = self.unpack(samples.make_zip(self.root / "Puzzle-linux.zip", files, system=0))
        self.assertEqual(info.binaries, ("Puzzle.x86_64",))
        self.assertTrue(os.access(target / "Puzzle.x86_64", os.X_OK))
        self.assertFalse(os.access(target / "Puzzle_Data/level", os.X_OK))

    def test_zip_with_windows_folder_separators(self):
        path = self.root / "Puzzle.zip"
        with zipfile.ZipFile(path, "w") as archive:
            item = zipfile.ZipInfo("placeholder")
            item.filename, item.create_system = "Puzzle\\Puzzle.x86_64", 0
            archive.writestr(item, samples.program())
        _, target = self.unpack(path)
        self.assertTrue((target / "Puzzle/Puzzle.x86_64").is_file())

    def test_single_compressed_program(self):
        path = self.root / "puzzle-1.2.gz"
        path.write_bytes(samples.pack(samples.program(), ".gz"))
        info, target = self.unpack(path)
        self.assertEqual((info.kind, info.binaries), ("portable", ("puzzle-1.2",)))
        self.assertTrue(os.access(target / "puzzle-1.2", os.X_OK))

    def test_single_compressed_text_is_only_unpacked(self):
        path = self.root / "notes.txt.xz"
        path.write_bytes(samples.pack(b"Just some notes\n", ".xz"))
        info, target = self.unpack(path)
        self.assertEqual((info.kind, info.binaries), ("files", ()))
        self.assertEqual((target / "notes.txt").read_bytes(), b"Just some notes\n")

    @unittest.skipUnless(HAS_BSDTAR, "bsdtar opens 7z files")
    def test_7z_archive(self):
        source = self.root / "source/Notebook"
        source.mkdir(parents=True)
        (source / "notebook").write_bytes(samples.program())
        (source / "notebook").chmod(0o755)
        path = self.root / "Notebook-3.0.7z"
        subprocess.run(["bsdtar", "--format=7zip", "-cf", str(path), "-C", str(source.parent), "Notebook"], check=True)
        info, target = self.unpack(path)
        self.assertEqual((info.container, info.binaries), ("7z", ("Notebook/notebook",)))
        self.assertEqual((target / "Notebook/notebook").read_bytes(), samples.program())

    def test_missing_unpacker_is_explained(self):
        path = self.root / "Notebook.7z"
        path.write_bytes(b"7z\xbc\xaf\x27\x1c" + bytes(100))
        with patch.object(smarttar.shutil, "which", return_value=None):
            with self.assertRaisesRegex(smarttar.SmartTarError, "bsdtar") as raised:
                smarttar.inspect_archive(path)
        self.assertIn("libarchive", raised.exception.hint)

    @unittest.skipUnless(CAN_MAKE_ZSTD, "The zstd program makes the sample")
    def test_zst_without_python_support_uses_the_zstd_program(self):
        path = samples.make_tar(self.root / "notebook.tar.zst", FILES)
        with patch.object(smarttar, "zstd", None):
            info, target = self.unpack(path)
        self.assertEqual(info.binaries, ("Notebook/notebook",))
        self.assertTrue((target / "Notebook/readme.txt").is_file())
        damaged = self.root / "damaged.tar.zst"
        damaged.write_bytes(path.read_bytes()[:-20])
        with patch.object(smarttar, "zstd", None):
            self.assert_refused(damaged, "Cannot read archive")

    def test_xz_made_of_several_parts(self):
        data = samples.tar_bytes(FILES)
        path = self.root / "notebook.tar.xz"
        path.write_bytes(samples.pack(data[:3000], ".xz") + samples.pack(data[3000:], ".xz") + b"\0" * 8)
        self.assertEqual(self.unpack(path)[0].binaries, ("Notebook/notebook",))


class DamagedAndDangerousTests(FormatCase):
    def test_damaged_files_are_reported_for_every_format(self):
        for ending in (".tar.gz", ".tar.xz", ".tar.bz2", ".zip"):
            with self.subTest(ending=ending):
                path = self.root / f"notebook{ending}"
                (samples.make_zip if ending == ".zip" else samples.make_tar)(path, FILES)
                path.write_bytes(path.read_bytes()[:-30])
                self.assert_refused(path, "Cannot read archive")

    def test_changed_zip_is_noticed_before_anything_is_kept(self):
        path = samples.make_zip(self.root / "notebook.zip", FILES)
        info = smarttar.inspect_archive(path)
        samples.make_zip(path, FILES)
        with self.assertRaisesRegex(smarttar.SmartTarError, "changed"):
            smarttar.unpack_checked(info, self.root / "output")
        self.assertFalse((self.root / "output").exists())

    def test_zip_paths_and_links_cannot_leave_the_folder(self):
        for name in ("../outside.txt", "/tmp/outside.txt", "folder/../../outside.txt"):
            with self.subTest(name=name):
                path = self.root / "bad.zip"
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr(zipfile.ZipInfo(name), b"escape")
                self.assert_refused(path, "traversal|Unsafe")
        for number, target in enumerate(("/etc/passwd", "../../outside", "missing")):
            with self.subTest(target=target):
                output = self.root / f"output-{number}"
                smarttar.unpack_checked(smarttar.inspect_archive(samples.make_zip(self.root / "link.zip", FILES, [("Notebook/link", target)])), output)
                self.assertFalse(os.path.lexists(output / "Notebook/link"))
                self.assertTrue(all((output / name).is_file() for name, _, _ in FILES))

    def test_zip_special_files_and_duplicates_are_refused(self):
        path = self.root / "device.zip"
        with zipfile.ZipFile(path, "w") as archive:
            item = zipfile.ZipInfo("device")
            item.create_system, item.external_attr = 3, (stat.S_IFCHR | 0o666) << 16
            archive.writestr(item, b"")
        self.assert_refused(path, "special")
        with self.assertWarns(UserWarning):
            samples.make_zip(path, [("one", b"1", 0o644), ("one", b"2", 0o644)])
        self.assert_refused(path, "Duplicate")

    def test_zip_with_password_is_recognized(self):
        path = samples.make_zip(self.root / "secret.zip", FILES)
        data = bytearray(path.read_bytes())
        at = data.find(b"PK\x01\x02")
        data[at + 8] |= 1
        path.write_bytes(data)
        with self.assertRaises(smarttar.PasswordNeeded):
            smarttar.inspect_archive(path)

    def test_oversized_zip_file_list_is_refused_before_it_is_loaded(self):
        path = samples.make_zip(self.root / "large.zip", FILES)
        with patch.object(smarttar, "MAX_ZIP_DIRECTORY_BYTES", 50), patch.object(smarttar.zipfile, "ZipFile") as opened:
            self.assert_refused(path, "entry limit")
        opened.assert_not_called()

    def test_expanded_size_limit_applies_to_zip_and_single_files(self):
        path = samples.make_zip(self.root / "large.zip", [("data", bytes(200_000), 0o644)])
        with patch.object(smarttar, "MAX_EXPANDED_BYTES", 100_000):
            self.assert_refused(path, "expanded size limit")
        single = self.root / "data.gz"
        single.write_bytes(samples.pack(bytes(300_000), ".gz"))
        with patch.object(smarttar, "MAX_FILE_BYTES", 100_000):
            self.assert_refused(single, "file limit")

    @unittest.skipUnless(HAS_BSDTAR, "bsdtar opens 7z files")
    def test_damaged_7z_is_reported_and_leaves_no_process(self):
        path = self.root / "damaged.7z"
        path.write_bytes(b"7z\xbc\xaf\x27\x1c\0\x04" + os.urandom(300))
        started = []
        real = subprocess.Popen

        def remember(*args, **kwargs):
            started.append(real(*args, **kwargs))
            return started[-1]

        with patch.object(smarttar.subprocess, "Popen", side_effect=remember):
            self.assert_refused(path, "Cannot read archive")
        self.assertTrue(all(process.poll() is not None for process in started))

    def test_nothing_is_kept_when_unpacking_is_cancelled(self):
        info = smarttar.inspect_archive(samples.make_tar(self.root / "notebook.tar.xz", FILES))

        def cancel(done, total):
            raise smarttar.Cancelled()

        with self.assertRaises(smarttar.Cancelled):
            smarttar.unpack_checked(info, self.root / "output", cancel)
        self.assertFalse((self.root / "output").exists())


class RecognizedFileTests(FormatCase):
    def describe(self, name, contents):
        path = self.root / name
        path.write_bytes(contents)
        return smarttar.describe_download(path)["kind"]

    def test_other_downloads_are_named_instead_of_failing(self):
        cases = {
            "setup.exe": (b"MZ" + bytes(500), "windows"), "setup.msi": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(500), "windows"),
            "app.dmg": (bytes(1000) + b"koly" + bytes(508), "mac"), "app.pkg": (b"xar!" + bytes(600), "mac"),
            "app.snap": (b"hsqs" + bytes(600), "snap"), "empty.tar.gz": (b"", "empty"),
            "app.tar.gz": (b"\n<!DOCTYPE html><html><body>Sign in</body></html>", "web-page"),
            "app.AppImage.part": (b"\x7fELF", "unfinished"), "system.iso": (bytes(32769) + b"CD001" + bytes(3000), "disc-image"),
            "install.sh": (samples.script(), "script"), "org.example.App.flatpakref": (b"[Flatpak Ref]\nName=org.example.App\n", "flatpakref"),
            "picture.xyz": (b"nothing special" * 50, "unknown"),
            "app.tar.gz.sha256": (b"0f" * 32 + b"  app.tar.gz\n", "extra-file"), "app.AppImage.zsync": (b"zsync: 0.6.2\nFilename: app.AppImage\n", "extra-file"),
            "app.tar.xz.asc": (b"-----BEGIN PGP SIGNATURE-----\n", "extra-file"), "app.torrent": (b"d8:announce30:http://tracker.example.org:80/e", "torrent"),
        }
        for name, (contents, kind) in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.describe(name, contents), kind)

    def test_archives_for_other_systems_are_recognized(self):
        cases = {
            "tool-win.zip": ([("Tool/tool.exe", b"MZ" + bytes(99), 0o644), ("Tool/readme.txt", b"hi", 0o644)], "windows"),
            "tool-mac.zip": ([("Tool.app/Contents/MacOS/Tool", b"\xcf\xfa\xed\xfe" + bytes(99), 0o755), ("Tool.app/Contents/Info.plist", b"plist", 0o644)], "mac"),
            "game.apk": ([("AndroidManifest.xml", b"manifest", 0o644), ("META-INF/MANIFEST.MF", b"Main-Class: x\n", 0o644)], "android"),
            "tool-main.zip": ([("tool-main/CMakeLists.txt", b"project", 0o644), ("tool-main/src/main.cpp", b"int main", 0o644), ("tool-main/tests/bin/sample", samples.program(), 0o755)], "source"),
            "tool-arm64.zip": ([("tool", samples.program(machine=183), 0o755)], "other-computer"),
            "recipe.zip": ([("tool/PKGBUILD", b"pkgname=tool", 0o644)], "pkgbuild"),
        }
        for name, (files, kind) in cases.items():
            with self.subTest(name=name):
                self.assertEqual(smarttar.inspect_archive(samples.make_zip(self.root / name, files)).kind, kind)

    def test_installers_are_not_offered_as_apps(self):
        info = smarttar.inspect_archive(samples.make_zip(self.root / "studio.zip", [("Studio_19_Linux.run", samples.program(), 0o755), ("Readme.pdf", b"%PDF", 0o644)]))
        self.assertEqual((info.kind, info.binaries, info.nested), ("install-script", (), ("Studio_19_Linux.run",)))

    def test_download_inside_another_archive_is_found_for_this_computer(self):
        files = [("app_amd64.deb", b"!<arch>\n", 0o644), ("app_arm64.deb", b"!<arch>\n", 0o644), ("alarm.txt", b"hi", 0o644)]
        info = smarttar.inspect_archive(samples.make_zip(self.root / "app.zip", files))
        self.assertEqual((info.kind, info.nested), ("nested", ("app_amd64.deb",)))

    def test_inspect_command_prints_json_and_a_checksum(self):
        import hashlib
        path = samples.make_zip(self.root / "Notebook-2.1.zip", FILES)
        output = io.StringIO()
        with patch.object(sys, "argv", ["smarttar", "--inspect", str(path)]), redirect_stdout(output):
            self.assertEqual(smarttar.main(), 0)
        result = json.loads(output.getvalue())
        self.assertEqual((result["kind"], result["app_name"], result["app_version"]), ("portable", "Notebook", "2.1"))
        self.assertEqual(result["archive_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())

    def test_command_line_names_a_missing_file(self):
        errors = io.StringIO()
        with patch.object(sys, "argv", ["smarttar", "--inspect", str(self.root / "missing.zip")]), redirect_stderr(errors):
            self.assertEqual(smarttar.main(), 1)
        self.assertIn("missing.zip", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
