"""SmartTar v1.0.0 checks for DEB, RPM and Arch packages."""

import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import smarttar
from tests import samples


APP = samples.program()
MENU = samples.desktop("Weather", "/usr/bin/weather %U", "weather", Categories="Utility;", Comment="See the forecast")
ICON = "usr/share/icons/hicolor/128x128/apps/weather.png"
FILES = [("opt/Weather/weather", APP, 0o755), ("opt/Weather/chrome-sandbox", APP, 0o4755), ("usr/share/applications/weather.desktop", MENU, 0o644), (ICON, samples.PNG, 0o644)]
LINKS = [("usr/bin/weather", "/opt/Weather/weather")]


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-packages-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        host = patch.object(smarttar.platform, "machine", return_value="x86_64")
        host.start()
        self.addCleanup(host.stop)

    def deb(self, files=FILES, links=LINKS, name="weather_3.2.1_amd64.deb", **options):
        return smarttar.inspect_archive(samples.make_deb(self.root / name, files, links, **options))

    def install(self, info):
        return smarttar.install_portable(info, info.binaries[0], self.root / "apps", self.root / "menu", plan=smarttar.make_plan(smarttar.app_details(info, info.binaries[0]), []))

    def test_deb_details_and_program_for_every_compression(self):
        for compression in ("xz", "gz", "bz2", "") + (("zst",) if shutil.which("zstd") else ()):
            with self.subTest(compression=compression):
                info = self.deb(compression=compression)
                details = smarttar.app_details(info, info.binaries[0])
                self.assertEqual((info.kind, info.binaries), ("deb", ("opt/Weather/weather",)))
                self.assertEqual((details.name, details.version, details.comment, details.icon), ("Weather", "3.2.1", "See the forecast", ICON))
                self.assertEqual(details.arguments, ("%U",))

    @unittest.skipUnless(shutil.which("bsdtar"), "bsdtar opens RPM packages")
    def test_rpm_details_and_installation(self):
        info = smarttar.inspect_archive(samples.make_rpm(self.root / "weather-app-3.2.1.x86_64.rpm", [item for item in FILES if "sandbox" not in item[0]], LINKS))
        details = smarttar.app_details(info, info.binaries[0])
        self.assertEqual((info.kind, info.binaries, details.name, details.version), ("rpm", ("opt/Weather/weather",), "Weather", "3.2.1"))
        folder = self.install(info)
        self.assertEqual((folder / "payload/opt/Weather/weather").read_bytes(), APP)

    def new_rpm(self, files=FILES, links=LINKS, name="weather-app-3.2.1.x86_64.rpm", **options):
        return smarttar.inspect_archive(samples.make_new_rpm(self.root / name, files, links, **options))

    def test_new_rpm_packages_open_without_other_programs(self):
        """RPM 6 leaves the names out of the compressed part, which bsdtar cannot read."""
        for number, compression in enumerate(("gzip", "xz", "bzip2", "") + (("zstd",) if shutil.which("zstd") else ())):
            with self.subTest(compression=compression), patch.object(smarttar.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}" if name == "zstd" else None):
                info = self.new_rpm(compression=compression)
                details = smarttar.app_details(info, info.binaries[0])
                self.assertEqual((info.kind, info.binaries, info.certain), ("rpm", ("opt/Weather/weather",), True))
                self.assertEqual((details.name, details.version, details.comment, details.icon, details.arguments), ("Weather", "3.2.1", "See the forecast", ICON, ("%U",)))
                payload = smarttar.install_portable(info, info.binaries[0], self.root / f"apps{number}", self.root / f"menu{number}", plan=smarttar.make_plan(details, [])) / "payload"
                self.assertEqual({name: (payload / name).read_bytes() for name, *_ in FILES}, {name: contents for name, contents, _ in FILES})
                self.assertEqual((os.readlink(payload / "usr/bin/weather"), (payload / "usr/bin/weather").read_bytes()), ("../../opt/Weather/weather", APP))
                self.assertEqual((payload / "opt/Weather/chrome-sandbox").stat().st_mode & 0o7777, 0o755)

    def test_new_rpm_with_shared_and_announced_files_in_any_order(self):
        info = self.new_rpm(same=["opt/Weather/weather-gui", "opt/Weather/weather-tray"], announced=["var/log/weather.log"])
        payload = self.install(info) / "payload"
        for name in ("weather-gui", "weather-tray"):
            self.assertTrue(os.path.samefile(payload / "opt/Weather" / name, payload / "opt/Weather/weather"), name)
        self.assertEqual((payload / "opt/Weather/weather").read_bytes(), APP)
        self.assertFalse((payload / "var/log/weather.log").exists())
        backwards = self.new_rpm(order=range(len(FILES) + len(LINKS))[::-1], name="backwards.rpm")
        self.assertEqual({entry.path: entry.size for entry in backwards.entries if not entry.directory}, {**{name: len(contents) for name, contents, _ in FILES}, "usr/bin/weather": 0})

    def test_unusual_new_rpm_packages_are_refused(self):
        path = samples.make_new_rpm(self.root / "weather.rpm", FILES, LINKS)
        original = path.read_bytes()
        for size in (90, 120, 400, len(original) - 200, len(original) - 9):
            path.write_bytes(original[:size])
            with self.subTest(size=size), self.assertRaisesRegex(smarttar.SmartTarError, "Cannot read archive"):
                smarttar.inspect_archive(path)
        count = len(FILES) + len(LINKS) + 4  # The four folders are listed as well.
        for problem, options in {
            "a number without a file": {"order": [0, 4000]}, "too few names": {"tags": {1117: ["weather"]}}, "no folders": {"tags": {1118: None}},
            "a folder that is not listed": {"tags": {1116: (4, [99] * count)}}, "no permissions": {"tags": {1030: None}}, "other sizes": {"tags": {5008: (5, [3] * count)}},
            "a kind of compression that does not fit": {"tags": {1125: "xz"}},
        }.items():
            with self.subTest(problem), self.assertRaisesRegex(smarttar.SmartTarError, "Cannot read archive"):
                self.new_rpm(name="unusual.rpm", **options)
        for problem, options, message in (
            ("leaves its folder", {"files": [("../../evil", b"bad", 0o644)]}, "Parent traversal"),
            ("too many files", {"tags": {5008: (5, [1] * 100_001)}}, "100,000"),
            ("a device", {"tags": {1030: (3, [0o020644] * count)}}, "special"),
            ("the same file twice", {"order": [0, 0]}, "Duplicate"),
        ):
            with self.subTest(problem), self.assertRaisesRegex(smarttar.SmartTarError, message):
                self.new_rpm(name="unusual.rpm", **options)

    def test_installed_deb_never_runs_its_scripts_or_keeps_special_permissions(self):
        with patch.object(smarttar.subprocess, "run", side_effect=AssertionError("Nothing may run")):
            folder = self.install(self.deb(compression="xz"))
        self.assertFalse(Path("/tmp/smarttar-never-run").exists())
        self.assertEqual((folder / "payload/opt/Weather/chrome-sandbox").stat().st_mode & 0o7777, 0o755)
        self.assertFalse((folder / "payload/postinst").exists())
        entry = (self.root / "menu/smarttar-weather.desktop").read_text()
        self.assertIn(f'\nExec="{folder}/payload/opt/Weather/weather" %U\n', entry)
        self.assertIn(f"\nIcon={folder}/icon.png\n", entry)

    def test_system_links_are_translated_and_unusable_ones_are_left_out(self):
        links = [*LINKS, ("usr/share/doc/weather/changelog", "/etc/nowhere"), ("opt/Weather/up", ".."), ("opt/Weather/loop", "loop"),
                 ("opt/Weather/escape", "../../../etc/passwd"), ("opt/Weather/current", "weather"), ("opt/Weather/chain", "/usr/bin/weather")]
        folder = self.install(self.deb(links=links))
        payload = folder / "payload"
        self.assertEqual(os.readlink(payload / "usr/bin/weather"), "../../opt/Weather/weather")
        self.assertEqual((payload / "opt/Weather/chain").read_bytes(), APP)
        self.assertEqual(os.readlink(payload / "opt/Weather/current"), "weather")
        for name in ("usr/share/doc/weather/changelog", "opt/Weather/up", "opt/Weather/loop", "opt/Weather/escape"):
            self.assertFalse(os.path.lexists(payload / name), name)
        for link in (path for path in payload.rglob("*") if path.is_symlink()):
            self.assertTrue(link.resolve().is_relative_to(payload.resolve()))

    def test_files_can_never_be_written_through_a_package_link(self):
        files = [*FILES, ("opt/shortcut/evil", b"bad", 0o644)]
        with self.assertRaisesRegex(smarttar.SmartTarError, "link parent"):
            self.deb(files=files, links=[("opt/shortcut", "/opt/Weather"), *LINKS])
        # A link to a place outside the package is never made, so the file lands in a normal folder.
        folder = self.install(self.deb(files=files, links=[("opt/shortcut", "/tmp"), *LINKS]))
        self.assertTrue((folder / "payload/opt/shortcut").is_dir() and not (folder / "payload/opt/shortcut").is_symlink())
        self.assertFalse(Path("/tmp/evil").exists())

    def test_links_that_multiply_are_refused_quickly(self):
        """Each link names the next one many times, which would take forever without a limit."""
        links = [(f"opt/Weather/l{number}", "/".join([f"l{number + 1}", ".."] * 30) + f"/l{number + 1}") for number in range(18)]
        with patch.object(smarttar, "MAX_LINK_STEPS", 200_000), self.assertRaisesRegex(smarttar.SmartTarError, "link chain"):
            self.deb(files=[*FILES, ("opt/Weather/sub/data", b"x", 0o644)], links=[*LINKS, *links, ("opt/Weather/l18", "sub")])

    def test_start_scripts_lead_to_the_real_program(self):
        script = samples.script('exec /usr/share/weather/weather "$@"\n')
        files = [("usr/bin/weather", script, 0o755), ("usr/share/weather/weather", APP, 0o755), ("usr/share/applications/weather.desktop", MENU, 0o644)]
        self.assertEqual(self.deb(files=files, links=()).binaries, ("usr/share/weather/weather",))
        movable = samples.script('HERE="`dirname "$(readlink -f "$0")"`"\nexec "$HERE/weather" "$@"\n', "/bin/bash")
        files = [("opt/weather/start-weather", movable, 0o755), ("opt/weather/weather", APP, 0o755), ("usr/share/applications/weather.desktop", MENU, 0o644)]
        self.assertEqual(self.deb(files=files, links=[("usr/bin/weather", "/opt/weather/start-weather")]).binaries, ("opt/weather/start-weather",))

    def test_packages_that_belong_to_the_system_are_not_offered(self):
        files = [("usr/bin/weather", APP, 0o755), ("usr/share/applications/weather.desktop", MENU, 0o644)]
        parts = [*files, ("usr/share/weather/maps.dat", b"x", 0o644)]
        self.assertEqual((self.deb(files=parts, links=()).kind, self.deb(files=parts, links=()).binaries), ("deb", ()))
        self.assertEqual(self.deb(files=files, links=()).binaries, ("usr/bin/weather",), "One complete program can live anywhere")
        self.assertEqual(self.deb(files=[("usr/bin/weather-tool", APP, 0o755)], links=()).binaries, ())
        service = [*FILES, ("lib/systemd/system/weather.service", b"[Unit]\n", 0o644)]
        self.assertEqual(self.deb(files=service).facts["system"], "yes")
        self.assertEqual(self.deb().facts["system"], "")

    def test_browser_package_starts_with_its_own_script(self):
        wrapper = samples.script('export CHROME_WRAPPER="`readlink -f "$0"`"\nHERE="`dirname "$CHROME_WRAPPER"`"\nexec -a "$0" "$HERE/chrome" "$@"\n', "/bin/bash")
        base = "opt/google/chrome/"
        files = [(base + "chrome", APP, 0o755), (base + "chrome-sandbox", APP, 0o4755), (base + "google-chrome", wrapper, 0o755), (base + "product_logo_32.png", samples.PNG, 0o644), (base + "product_logo_256.png", samples.PNG, 0o644),
                 ("usr/share/applications/google-chrome.desktop", samples.desktop("Google Chrome", "/usr/bin/google-chrome-stable %U", "google-chrome", Categories="Network;WebBrowser;"), 0o644)]
        info = self.deb(files=files, links=[("usr/bin/google-chrome-stable", "/opt/google/chrome/google-chrome")], name="google-chrome-stable_current_amd64.deb")
        details = smarttar.app_details(info, info.binaries[0])
        self.assertEqual((info.binaries, details.name, details.icon, details.categories), ((base + "google-chrome",), "Google Chrome", base + "product_logo_256.png", "Network;WebBrowser;"))

    def test_package_for_another_computer_type(self):
        info = self.deb(control={"Architecture": "arm64"})
        self.assertEqual((info.kind, info.architecture), ("other-computer", "aarch64"))

    def test_damaged_packages_are_reported(self):
        path = samples.make_deb(self.root / "weather.deb", FILES, LINKS)
        original = path.read_bytes()
        for data in (original[:200], original[:-40], original[:70] + b"broken" + original[76:], b"!<arch>\ndebian-binary   " + bytes(80)):
            path.write_bytes(data)
            with self.subTest(size=len(data)), self.assertRaisesRegex(smarttar.SmartTarError, "Cannot read archive"):
                smarttar.inspect_archive(path)
        path = samples.make_rpm(self.root / "weather.rpm", FILES)
        path.write_bytes(path.read_bytes()[:120])
        with self.assertRaises(smarttar.SmartTarError):
            smarttar.inspect_archive(path)

    @unittest.skipUnless(shutil.which("zstd"), "The zstd program makes the sample")
    def test_arch_packages_are_recognized_with_their_details(self):
        notes = b"pkgname = calendar-tool\npkgver = 4.0-1\npkgdesc = A small calendar\narch = x86_64\n"
        files = [(".PKGINFO", notes, 0o644), (".MTREE", b"tree", 0o644), ("usr/bin/calendar-tool", APP, 0o755)]
        for name in ("calendar-tool-4.0-1-x86_64.pkg.tar.zst", "calendar-tool-4.0.pacman", "renamed.tar.zst"):
            with self.subTest(name=name):
                info = smarttar.inspect_archive(samples.make_tar(self.root / name, files))
                self.assertEqual((info.kind, info.binaries), ("arch-package", ()))
                self.assertEqual((info.facts["name"], info.facts["version"], info.facts["comment"]), ("Calendar Tool", "4.0-1", "A small calendar"))


if __name__ == "__main__":
    unittest.main()
