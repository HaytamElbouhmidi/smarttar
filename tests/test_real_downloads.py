"""SmartTar v1.0.0 checks for problems that showed up with real downloads of popular apps in December 2026.

The files here are small placeholders. They keep the names, links and menu files of the real downloads.
"""

import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import smarttar
from tests import samples


APP = samples.program()
OLD_APP = bytearray(samples.program(machine=3))
OLD_APP[4] = 1
struct.pack_into("<H", OLD_APP, 40, 52)
OLD_APP = bytes(OLD_APP)
PIC = samples.PNG


class RealDownloadCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-real-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        host = patch.object(smarttar.platform, "machine", return_value="x86_64")
        host.start()
        self.addCleanup(host.stop)

    def look(self, filename, files, links=()):
        make = samples.make_zip if filename.endswith(".zip") else samples.make_deb if filename.endswith(".deb") else samples.make_tar
        info = smarttar.inspect_archive(make(self.root / filename, files, links))
        return info, smarttar.app_details(info, info.binaries[0]) if info.binaries else None

    def install(self, info):
        details = smarttar.app_details(info, info.binaries[0])
        folder = smarttar.install_portable(info, info.binaries[0], self.root / "apps", self.root / "menu", plan=smarttar.make_plan(details, []))
        return folder, (self.root / "menu" / f"smarttar-{folder.name}.desktop").read_text()


class ProgramTests(RealDownloadCase):
    def assert_starts(self, info, program):
        self.assertEqual((info.kind, info.binaries[0], info.certain), ("portable", program, True), info.binaries)

    def test_modern_computers_get_the_64_bit_program(self):
        """Ventoy brings the same program for five kinds of computers."""
        base = "ventoy-1.1.19/"
        files = [(base + "VentoyGUI.i386", OLD_APP, 0o755), (base + "VentoyGUI.aarch64", samples.program(machine=183), 0o755), (base + "VentoyGUI.x86_64", APP, 0o755),
                 (base + "tool/x86_64/Ventoy2Disk.qt5", APP, 0o755), (base + "tool/i386/Ventoy2Disk.qt5", OLD_APP, 0o755), (base + "WebUI/static/img/VentoyLogo.png", PIC, 0o644),
                 (base + "Ventoy2Disk.sh", samples.script(), 0o755)]
        info, details = self.look("ventoy-1.1.19-linux.tar.gz", files)
        self.assert_starts(info, base + "VentoyGUI.x86_64")
        self.assertEqual((details.name, details.version, details.categories, details.icon), ("Ventoy", "1.1.19", "System;", base + "WebUI/static/img/VentoyLogo.png"))

    def test_link_in_the_main_folder_decides_between_two_programs(self):
        """Postman holds both Postman and postman. Its own link points to the right one."""
        files = [("Postman/app/postman", APP, 0o755), ("Postman/app/Postman", APP, 0o755), ("Postman/app/resources/app/assets/icon.png", PIC, 0o644)]
        info, details = self.look("postman-linux-x64.tar.gz", files, [("Postman/Postman", "app/Postman")])
        self.assert_starts(info, "Postman/app/Postman")
        self.assertEqual((details.name, details.categories), ("Postman", "Development;"))

    def test_second_name_of_a_program_is_started_with_that_name(self):
        """Prism Launcher uses one file with two names. The name decides what it does."""
        menu = samples.desktop("Prism Launcher", "prismlauncher %U", "org.prismlauncher.PrismLauncher", Categories="Game;", StartupWMClass="PrismLauncher")
        files = [("PrismLauncher", samples.script('exec "$DIR/bin/$NAME"\n', "/usr/bin/env bash"), 0o755), ("bin/prismlauncher_updater", APP, 0o755), ("shared/bin/prismlauncher", APP, 0o755),
                 ("shared/bin/prismlauncher_updater", APP, 0o755), ("share/applications/org.prismlauncher.PrismLauncher.desktop", menu, 0o644),
                 ("share/icons/hicolor/scalable/apps/org.prismlauncher.PrismLauncher.svg", samples.SVG, 0o644)]
        info, details = self.look("PrismLauncher-Linux-Qt6-Portable-12.0.0.tar.gz", files, [("bin/prismlauncher", "bin/prismlauncher_updater", "hard")])
        self.assert_starts(info, "bin/prismlauncher")
        self.assertEqual((details.name, details.icon), ("Prism Launcher", "share/icons/hicolor/scalable/apps/org.prismlauncher.PrismLauncher.svg"))
        folder, entry = self.install(info)
        self.assertEqual((folder / "payload/bin/prismlauncher").read_bytes(), APP)
        self.assertIn('payload/bin/prismlauncher" %U\n', entry)

    def test_start_file_that_is_not_marked_as_a_program(self):
        """Space Station 14 only finds its .NET files when its script starts it, but the script has no permission to run."""
        script = samples.script('export DOTNET_ROOT="$(pwd)/dotnet_x64"\nexec ./bin_x64/SS14.Launcher "$@"\n', "/usr/bin/env bash")
        files = [("SS14.Launcher", script, 0o644), ("SS14.desktop", samples.desktop("Space Station 14 Launcher", "SS14.Launcher %u", "SS14", Categories="Game"), 0o644),
                 ("SS14.ico", samples.windows_icon(16, 64), 0o644), ("bin_x64/SS14.Launcher", APP, 0o755), ("dotnet_x64/dotnet", APP, 0o755)]
        info, details = self.look("SS14.Launcher_Linux.zip", files)
        self.assert_starts(info, "SS14.Launcher")
        self.assertEqual((details.name, details.icon, details.arguments), ("Space Station 14 Launcher", "SS14.ico", ("%u",)))
        folder, entry = self.install(info)
        self.assertTrue(os.access(folder / "payload/SS14.Launcher", os.X_OK))
        self.assertIn(f"Icon={folder}/icon.png\n", entry)

    def test_script_that_prepares_the_libraries_is_started_first(self):
        """SuperTuxKart does not find its own libraries without run_game.sh."""
        base = "SuperTuxKart-1.5-linux-x86_64/"
        script = samples.script('export LD_LIBRARY_PATH="$DIRNAME/lib"\n"$DIRNAME/bin/supertuxkart" "$@"\n')
        files = [(base + "run_game.sh", script, 0o755), (base + "bin/supertuxkart", APP, 0o755), (base + "data/supertuxkart.desktop", samples.desktop("SuperTuxKart", "supertuxkart", "supertuxkart", Categories="Game;ArcadeGame;"), 0o644),
                 (base + "data/supertuxkart_32.png", PIC, 0o644), (base + "data/supertuxkart_512.png", PIC, 0o644), (base + "data/covers/supertuxkart.png", PIC, 0o644)]
        info, details = self.look("SuperTuxKart-1.5-linux-x86_64.tar.gz", files)
        self.assert_starts(info, base + "run_game.sh")
        self.assertEqual([smarttar.started_program(info, path) for path in info.binaries], [base + "bin/supertuxkart"] * 2)
        self.assertEqual((details.name, details.icon, details.categories, details.wm_class), ("SuperTuxKart", base + "data/supertuxkart_512.png", "Game;ArcadeGame;", "supertuxkart"))

    def test_script_next_to_the_program_is_started_first(self):
        """DevilutionX needs devilutionx.sh, which lies next to devilutionx."""
        script = samples.script('BASEDIR=$(dirname "$(realpath "$0")")\nLD_LIBRARY_PATH="$BASEDIR":"$LD_LIBRARY_PATH" "$BASEDIR"/devilutionx "$@"\n', "/bin/bash")
        info, details = self.look("devilutionx-linux-x86_64.tar.xz", [("devilutionx", APP, 0o755), ("devilutionx.sh", script, 0o755), ("discord_game_sdk.so", APP, 0o755)])
        self.assert_starts(info, "devilutionx.sh")
        self.assertEqual([smarttar.started_program(info, path) for path in (*info.binaries, "tools/editor")], ["devilutionx", "devilutionx", "tools/editor"])
        self.assertEqual((details.name, details.categories, details.wm_class), ("DevilutionX", "Game;", "devilutionx"))

    def test_browser_is_chosen_over_its_test_driver(self):
        base = "ungoogled-chromium-159.0.8154.112-1-x86_64_linux/"
        info, details = self.look("ungoogled-chromium-159.0.8154.112-1-x86_64_linux.tar.xz", [(base + "chromedriver", APP, 0o755), (base + "chrome", APP, 0o755), (base + "product_logo_48.png", PIC, 0o644)])
        self.assert_starts(info, base + "chrome")
        self.assertEqual((details.name, details.categories), ("Ungoogled Chromium", "Network;WebBrowser;"))
        files = [("thorium_shell", APP, 0o755), ("thorium", APP, 0o755), ("thorium-shell.desktop", samples.desktop("Thorium Shell", "thorium_shell %U", "thorium_shell"), 0o644), ("product_logo_48.png", PIC, 0o644)]
        info, details = self.look("thorium-browser_138.0.7204.303_AVX.zip", files)
        self.assert_starts(info, "thorium")
        self.assertEqual((details.name, details.categories), ("Thorium Browser", "Network;WebBrowser;"))

    def test_same_name_in_two_folders_is_one_choice(self):
        """calibre and bin/calibre, codium and bin/codium"""
        self.assert_starts(self.look("calibre-9.21.0-x86_64.txz", [("bin/calibre", APP, 0o755), ("calibre", APP, 0o755), ("calibredb", APP, 0o755)])[0], "calibre")
        product = b'{"nameLong": "VSCodium", "nameShort": "VSCodium", "applicationName": "codium", "version": "1.143.1"}'
        files = [("bin/codium", samples.script(), 0o755), ("bin/codium-tunnel", APP, 0o755), ("codium", APP, 0o755), ("resources/app/product.json", product, 0o644)]
        info, details = self.look("VSCodium-linux-x64-1.143.17232.tar.gz", files)
        self.assert_starts(info, "codium")
        self.assertEqual((details.name, details.version), ("VSCodium", "1.143.17232"))

    def test_other_scripts_do_not_replace_the_program(self):
        files = [("paint-2.0/bin/paint", APP, 0o755), ("paint-2.0/debug.sh", samples.script("gdb bin/paint\n"), 0o755), ("paint-2.0/safe-mode.sh", samples.script("bin/paint --safe\n"), 0o755)]
        self.assert_starts(self.look("paint-2.0-linux.tar.gz", files)[0], "paint-2.0/bin/paint")
        files = [("paint-2.0/paint", APP, 0o755), ("paint-2.0/run-software-mode.sh", samples.script("./paint --software\n"), 0o755)]
        self.assert_starts(self.look("paint-2.0-linux.tar.gz", files)[0], "paint-2.0/paint")

    def test_parts_for_another_computer_are_not_mistaken_for_the_app(self):
        """The ARM download of TIDAL Hi-Fi holds a small x86_64 module by accident."""
        files = [("tidal-hifi-9.1.0-arm64/tidal-hifi", samples.program(machine=183), 0o755), ("tidal-hifi-9.1.0-arm64/resources/watcher/build/Release/watcher.node", APP, 0o755)]
        info, _ = self.look("tidal-hifi-9.1.0-arm64.tar.gz", files)
        self.assertEqual((info.kind, info.architecture), ("other-computer", "aarch64"))

    def test_link_from_the_build_computer_does_not_block_the_app(self):
        """The official balenaEtcher download holds two links to /home/runner."""
        base = "Etcher-linux-x64/"
        info, details = self.look("Etcher-linux-x64-2.1.12.zip", [(base + "etcher", APP, 0o755), (base + "resources/etcher-util", APP, 0o755)], [(base + "balenaEtcher", "/home/runner/work/etcher/out/Etcher-linux-x64/etcher")])
        self.assert_starts(info, base + "etcher")
        self.assertEqual((details.name, details.version), ("Etcher", "2.1.12"))
        folder, _ = self.install(info)
        self.assertEqual(os.readlink(folder / "payload" / base / "balenaEtcher"), "etcher")


class PackageTests(RealDownloadCase):
    def test_arch_packages_with_system_links_are_accepted(self):
        """Zoom and RustDesk offer packages for Arch Linux. Links to /opt are normal in them."""
        files = [(".PKGINFO", b"pkgname = zoom\npkgver = 7.3.0.7663-1\narch = x86_64\n", 0o644), (".MTREE", b"x", 0o644), ("opt/zoom/ZoomLauncher", APP, 0o755)]
        info, _ = self.look("zoom_x86_64.pkg.tar.xz", files, [("usr/bin/zoom", "/opt/zoom/ZoomLauncher")])
        self.assertEqual((info.kind, info.facts["name"], info.facts["version"]), ("arch-package", "Zoom", "7.3.0.7663-1"))
        smarttar.unpack_checked(info, self.root / "output")
        self.assertEqual(os.readlink(self.root / "output/usr/bin/zoom"), "../../opt/zoom/ZoomLauncher")

    def test_folder_kept_in_a_variable_is_understood(self):
        """ONLYOFFICE starts with APP_PATH=/opt/... and later $APP_PATH/DesktopEditors."""
        script = samples.script('APP_PATH=/opt/onlyoffice/desktopeditors\nexport LD_LIBRARY_PATH=$APP_PATH\nexec ${APP_PATH}/DesktopEditors "$@"\n')
        menu = samples.desktop("ONLYOFFICE", "/usr/bin/onlyoffice-desktopeditors %U", "onlyoffice-desktopeditors", Categories="Office;WordProcessor;", MimeType="application/msword;")
        files = [("opt/onlyoffice/desktopeditors/DesktopEditors", APP, 0o755), ("opt/onlyoffice/desktopeditors/converter/x2t", APP, 0o755), ("usr/bin/onlyoffice-desktopeditors", script, 0o755),
                 ("usr/share/applications/onlyoffice-desktopeditors.desktop", menu, 0o644), ("usr/share/icons/hicolor/256x256/apps/onlyoffice-desktopeditors.png", PIC, 0o644)]
        for filename, kind in (("onlyoffice-desktopeditors_amd64.deb", "deb"), ("onlyoffice-desktopeditors-x64.tar.xz", "portable")):
            with self.subTest(filename=filename):
                info, details = self.look(filename, files)
                self.assertEqual((info.kind, info.binaries[0]), (kind, "opt/onlyoffice/desktopeditors/DesktopEditors"))
                self.assertEqual((details.name, details.categories, details.mime_types, details.arguments), ("ONLYOFFICE", "Office;WordProcessor;", "application/msword;", ("%U",)))


class DetailTests(RealDownloadCase):
    def test_large_product_file_is_read(self):
        """The product-info.json of PyCharm 2026.3 has 500 KB."""
        product = {"name": "PyCharm", "version": "2026.3.2", "productCode": "PY", "svgIconPath": "bin/pycharm.svg", "modules": ["module" * 10] * 9000,
                   "launch": [{"os": "Linux", "arch": "amd64", "launcherPath": "bin/pycharm", "startupWmClass": "jetbrains-pycharm"}]}
        base = "pycharm-2026.3.2/"
        files = [(base + "product-info.json", json.dumps(product).encode(), 0o644), (base + "bin/pycharm", APP, 0o755), (base + "bin/pycharm.sh", samples.script(), 0o755), (base + "bin/pycharm.svg", samples.SVG, 0o644)]
        self.assertGreater(len(files[0][1]), 500_000)
        info, details = self.look("pycharm-2026.3.2.tar.gz", files)
        self.assertEqual((info.binaries, info.certain), ((base + "bin/pycharm",), True))
        self.assertEqual((details.name, details.version, details.wm_class, details.categories), ("PyCharm", "2026.3.2", "jetbrains-pycharm", "Development;IDE;"))

    def test_android_studio_shows_its_version_and_groups_its_windows(self):
        product = {"name": "Android Studio", "version": "AI-262.10968.63.2623.17261753", "productCode": "AI", "dataDirectoryName": "AndroidStudio2026.2.3", "svgIconPath": "bin/studio.svg",
                   "launch": [{"os": "Linux", "arch": "amd64", "launcherPath": "bin/studio", "startupWmClass": "jetbrains-studio"}]}
        files = [("android-studio/product-info.json", json.dumps(product).encode(), 0o644), ("android-studio/bin/studio", APP, 0o755), ("android-studio/bin/studio.svg", samples.SVG, 0o644),
                 ("android-studio/jbr/bin/java", APP, 0o755), ("android-studio/lib/app.jar", b"PK", 0o644)]
        info, details = self.look("android-studio-rabbit3-patch1-linux.tar.gz", files)
        self.assertEqual((info.kind, info.binaries), ("android-studio", ("android-studio/bin/studio",)))
        self.assertEqual((details.name, details.version, details.wm_class, details.categories, details.icon), ("Android Studio", "2026.2.3", "jetbrains-studio", "Development;IDE;", "android-studio/bin/studio.svg"))

    def test_browsers_and_mail_can_become_the_default_app(self):
        """The downloads of Firefox, Zen, Brave and Thunderbird have no menu file. KDE needs these details to offer them."""
        def ini(name, remote):
            return f"[App]\nName={name}\nRemotingName={remote}\nVersion=162.0\n[Gecko]\n".encode()

        web = "text/html;application/xhtml+xml;x-scheme-handler/http;x-scheme-handler/https;"
        cases = (
            ("firefox-162.0.tar.xz", [("firefox/firefox", APP, 0o755), ("firefox/application.ini", ini("Firefox", "firefox"), 0o644), ("firefox/browser/omni.ja", b"data", 0o644)], "Firefox", "Network;WebBrowser;", web),
            ("firefox-163.0b5.tar.xz", [("firefox/firefox", APP, 0o755), ("firefox/application.ini", ini("Firefox", "firefox-aurora"), 0o644), ("firefox/browser/omni.ja", b"data", 0o644)], "Firefox Developer Edition", "Network;WebBrowser;", web),
            ("zen.linux-x86_64.tar.xz", [("zen/zen", APP, 0o755), ("zen/application.ini", ini("Zen", "zen"), 0o644), ("zen/browser/omni.ja", b"data", 0o644)], "Zen Browser", "Network;WebBrowser;", web),
            ("brave-browser-1.101.68-linux-amd64.zip", [("brave-browser", samples.script(), 0o755), ("brave", APP, 0o755), ("product_logo_48.png", PIC, 0o644), ("product_logo_256.png", PIC, 0o644)], "Brave Browser", "Network;WebBrowser;", web),
            ("thunderbird-162.0.tar.xz", [("thunderbird/thunderbird", APP, 0o755), ("thunderbird/application.ini", ini("Thunderbird", "thunderbird"), 0o644)], "Thunderbird", "Network;Email;", "x-scheme-handler/mailto;message/rfc822;text/calendar;"),
        )
        for filename, files, name, categories, types in cases:
            with self.subTest(filename=filename):
                _, details = self.look(filename, files)
                self.assertEqual((details.name, details.categories, details.mime_types), (name, categories, types))
                self.assertIn(details.arguments, (("%U",), ("%u",)))

    def test_apps_get_the_right_menu_section_without_a_menu_file(self):
        for filename, program, name, section in (
            ("telegram-7.5.3.tar.xz", "Telegram/Telegram", "Telegram", "Network;InstantMessaging;"), ("Minecraft.tar.gz", "minecraft-launcher/minecraft-launcher", "Minecraft Launcher", "Game;"),
            ("Godot_v4.8-stable_linux.x86_64.zip", "Godot_v4.8-stable_linux.x86_64", "Godot", "Development;"), ("handy-tool-1.0.tar.gz", "handy-tool/handy-tool", "Handy Tool", "Utility;"),
        ):
            with self.subTest(filename=filename):
                _, details = self.look(filename, [(program, APP, 0o755)])
                self.assertEqual((details.name, details.categories), (name, section))
        _, details = self.look("SpaceGame-linux.zip", [("SpaceGame.x86_64", APP, 0o755), ("UnityPlayer.so", APP, 0o755), ("SpaceGame_Data/Managed/a.dll", b"x", 0o644)])
        self.assertEqual(details.categories, "Game;")
        files = [("zoom/zoom", APP, 0o755), ("zoom/ZoomLauncher", APP, 0o755)]
        self.assertEqual(self.look("zoom_x86_64.tar.xz", files)[1].mime_types, "x-scheme-handler/zoommtg;x-scheme-handler/zoomus;")

    def test_version_on_the_website_counts(self):
        """Waterfox 6.7.10 holds the version of its engine inside."""
        ini = b"[App]\nName=Waterfox\nRemotingName=waterfox\nVersion=153.9.0\n[Gecko]\n"
        files = [("waterfox/waterfox", APP, 0o755), ("waterfox/application.ini", ini, 0o644)]
        self.assertEqual(self.look("waterfox-6.7.10.tar.bz2", files)[1].version, "6.7.10")
        self.assertEqual(self.look("waterfox.tar.bz2", files)[1].version, "153.9.0")

    def test_java_itself_is_explained(self):
        for filename, files in (
            ("OpenJDK21U-jdk_x64_linux_hotspot_21.0.13.1_2.tar.gz", [("jdk-21.0.13.1+2/bin/java", APP, 0o755), ("jdk-21.0.13.1+2/bin/javac", APP, 0o755), ("jdk-21.0.13.1+2/release", b"JAVA_VERSION", 0o644)]),
            ("jre-8u471-linux-x64.tar.gz", [("jre1.8.0_471/bin/java", APP, 0o755), ("jre1.8.0_471/lib/rt.jar", b"PK", 0o644)]),
        ):
            with self.subTest(filename=filename):
                self.assertEqual(self.look(filename, files)[0].kind, "java-itself")
        # An app that brings its own Java is still an app.
        files = [("board-games/bin/java", APP, 0o755), ("board-games/bin/board-games", samples.script(), 0o755), ("board-games/release", b"JAVA_VERSION", 0o644)]
        self.assertEqual(self.look("board-games-1.0.tar.gz", files)[0].binaries[0], "board-games/bin/board-games")

    def test_options_after_a_shell_command_are_kept(self):
        command = "bash -c \"$(dirname $(realpath $(echo %k | sed -e 's/^file:\\\\/\\\\///')))/zotero -url %U\""
        base = "Zotero_linux-x86_64/"
        files = [(base + "zotero", samples.script(), 0o755), (base + "zotero-bin", APP, 0o755), (base + "zotero.desktop", samples.desktop("Zotero", command, "zotero.ico", Categories="Office;", MimeType="text/x-bibtex;"), 0o644),
                 *((base + f"icons/{name}.png", PIC, 0o644) for name in ("icon32", "icon64", "icon128", "updater"))]
        _, details = self.look("Zotero-11.0_linux-x86_64.tar.xz", files)
        self.assertEqual((details.arguments, details.icon, details.version), (("-url", "%U"), base + "icons/icon128.png", "11.0"))

    def test_windows_get_the_right_icon_in_the_taskbar(self):
        files = [("JetBrains/bin/jetbrains-toolbox", APP, 0o755), ("JetBrains/bin/toolbox.svg", samples.SVG, 0o644), ("JetBrains/bin/toolbox-tray-color.png", PIC, 0o644),
                 ("JetBrains/bin/jetbrains-toolbox.desktop", samples.desktop("JetBrains Toolbox", "jetbrains-toolbox", "jetbrains-toolbox"), 0o644)]
        _, details = self.look("jetbrains-toolbox-3.10.1.tar.gz", files)
        self.assertEqual((details.wm_class, details.icon, details.categories), ("jetbrains-toolbox", "JetBrains/bin/toolbox.svg", "Development;"))
        self.assertEqual(smarttar.window_name("usr/share/applications/org.example.App.desktop", "opt/App/start.sh"), "org.example.App")
        self.assertEqual(smarttar.window_name("", "Game.x86_64"), "Game")
        self.assertEqual(smarttar.window_name("", "Godot_v4.8-stable_linux.x86_64"), "Godot")
        self.assertEqual(smarttar.window_name("", "strange name"), "")

    def test_tools_for_the_terminal_open_in_a_terminal(self):
        path = self.root / "yt-dlp_linux"
        path.write_bytes(samples.program(marks=b"_MEIPASS"))
        details = smarttar.inspect_program(path).details
        self.assertEqual((details.name, details.terminal), ("yt-dlp", True))
        self.assertTrue(self.look("node-v26.15.1-linux-x64.tar.xz", [("node-v26.15.1-linux-x64/bin/node", APP, 0o755)])[1].terminal)

    def test_java_app_brings_its_icon(self):
        path = self.root / "RuneLite.jar"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\nMain-Class: net.runelite.launcher.Launcher\r\n")
            archive.writestr("net/runelite/launcher/runelite_128.png", PIC)
            archive.writestr("net/runelite/launcher/runelite_splash.png", PIC + b"splash")
        app = smarttar.inspect_java(smarttar.inspect_archive(path))
        self.assertEqual((app.details.name, app.details.categories, app.details.wm_class, app.icon_data), ("RuneLite", "Game;", "net-runelite-launcher-Launcher", PIC))

    def test_appimage_without_readable_details_still_gets_a_good_name(self):
        """The AppImage of RPCS3 is packed with DwarFS, which SmartTar cannot look into."""
        path = samples.make_appimage(self.root / "rpcs3-v0.0.44-20783-127867be_linux64.AppImage")
        path.write_bytes(path.read_bytes().replace(b"hsqs", b"DWAR"))
        details = smarttar.inspect_appimage(path).details
        self.assertEqual((details.name, details.version, details.categories, details.wm_class), ("RPCS3", "0.0.44", "Game;", "rpcs3"))


class PictureTests(unittest.TestCase):
    def test_largest_picture_of_a_windows_icon_becomes_a_png(self):
        picture = smarttar.usable_picture(samples.windows_icon(16, 48, 32))
        self.assertEqual(struct.unpack(">II", picture[16:24]), (48, 48))
        self.assertEqual(smarttar.icon_suffix(picture), ".png")
        self.assertEqual(smarttar.usable_picture(samples.windows_icon(16, PIC)), PIC)

    def test_damaged_or_unusual_icons_are_ignored(self):
        good = samples.windows_icon(48)
        for number, data in enumerate((good[:40], good[:200], b"\0\0\1\0", b"\0\0\1\0" + b"\xff" * 60, good.replace(struct.pack("<HH", 1, 32), struct.pack("<HH", 1, 24)), good.replace(b"\xff", b"\0"), b"", b"text")):
            with self.subTest(number=number):
                self.assertEqual(smarttar.usable_picture(data), b"")


if __name__ == "__main__":
    unittest.main()
