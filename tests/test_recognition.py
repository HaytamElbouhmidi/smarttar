"""SmartTar v1.0.0 checks that the right program, name, version and icon are picked."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import smarttar
from tests import samples


APP = samples.program()
PIC = samples.PNG


class NameTests(unittest.TestCase):
    def test_names_and_versions_from_real_download_names(self):
        expected = {
            "Obsidian-1.8.10.AppImage": ("Obsidian", "1.8.10"),
            "UltiMaker-Cura-5.9.0-linux-X64.AppImage": ("UltiMaker Cura", "5.9.0"),
            "OrcaSlicer_Linux_AppImage_Ubuntu2404_V2.3.0.AppImage": ("OrcaSlicer", "2.3.0"),
            "FreeCAD_1.0.0-conda-Linux-x86_64-py311.AppImage": ("FreeCAD", "1.0.0"),
            "firefox-140.0.2.tar.xz": ("Firefox", "140.0.2"),
            "tor-browser-linux-x86_64-14.5.tar.xz": ("Tor Browser", "14.5"),
            "blender-4.5.1-linux-x64.tar.xz": ("Blender", "4.5.1"),
            "sublime_text_build_4200_x64.tar.xz": ("Sublime Text", "4200"),
            "Godot_v4.4-stable_linux.x86_64.zip": ("Godot", "4.4"),
            "arduino-ide_2.3.4_Linux_64bit.zip": ("Arduino IDE", "2.3.4"),
            "google-chrome-stable_current_amd64.deb": ("Google Chrome", ""),
            "code-stable-x64-1733888194.tar.gz": ("Code", ""),
            "zen.linux-x86_64.tar.xz": ("Zen", ""),
            "shotcut-linux-x86_64-250511.txz": ("Shotcut", ""),
            "MyGame.x86_64": ("MyGame", ""),
            "reaper786_linux_x86_64.tar.xz": ("Reaper786", "7.86"),
            "cdda-linux-with-graphics-x64-2026-09-19-2324.tar.gz": ("Cdda", "2026-09-19"),
            "eclipse-java-2026-09-R-linux-gtk-x86_64.tar.gz": ("Eclipse Java", "2026-09"),
            "yt-dlp_linux": ("yt-dlp", ""),
            "freetube-0.26.1-beta-linux-x64-portable.zip": ("FreeTube", "0.26.1-beta"),
            "app-2.0-rc1-linux.zip": ("App", "2.0-rc1"),
            "node-v26.15.1-linux-x64.tar.xz": ("Node.js", "26.15.1"),
            "rpcs3-v0.0.44-20783-127867be_linux64.AppImage": ("RPCS3", "0.0.44"),
            "2048-game-1.0.tar.gz": ("2048 Game", "1.0"),
        }
        for filename, wanted in expected.items():
            with self.subTest(filename=filename):
                self.assertEqual((smarttar.guess_name(filename), smarttar.guess_version(filename)), wanted)

    def test_versions_are_compared_as_numbers(self):
        self.assertEqual(smarttar.compare_versions("1.10.0", "1.9.9"), 1)
        self.assertEqual(smarttar.compare_versions("1.9", "1.10"), -1)
        self.assertEqual(smarttar.compare_versions("2.0", "2.0.0"), 0)
        self.assertEqual(smarttar.compare_versions("8f3ab2c", "1.0"), 0)
        self.assertEqual(smarttar.compare_versions("", "1.0"), 0)
        self.assertEqual(smarttar.compare_versions("2026-09-19", "2026-09-05"), 1)
        self.assertEqual(smarttar.compare_versions("2026-09", "2026-12"), -1)

    def test_versions_and_names_are_shown_without_technical_endings(self):
        for value, wanted in {
            "1.3.4.258.gc60b10b0946a": "1.3.4.258", "26.11.15.glibc2.35": "26.11.15", "autoUpdateMode.glibc2.17": "", "1.19.1+66": "1.19.1", "v0.13.0": "0.13.0",
            "3.4.13-linux1": "3.4.13-linux1", "2026.1223.1-lazer": "2026.1223.1-lazer", "5f3c2d1": "", "continuous": "", "000": "", "0.0.0": "", "12.21.6@162.0.1": "12.21.6", "1.0-beta2": "1.0-beta2", "": "",
        }.items():
            with self.subTest(value=value):
                self.assertEqual(smarttar.clean_version(value), wanted)
        self.assertEqual(smarttar.tidy_name("MuseScore Studio 4.7 Portable", "4.7.8.261202124"), "MuseScore Studio")
        self.assertEqual(smarttar.tidy_name("Audacity 4", "4.0.2"), "Audacity")
        self.assertEqual(smarttar.tidy_name("Portal 2", "1.0"), "Portal 2")
        self.assertEqual(smarttar.tidy_name("rustdesk", "1.5.5"), "RustDesk")
        self.assertEqual(smarttar.tidy_name("Notes 1.2", "3.0"), "Notes 1.2")

    def test_strange_names_stay_safe(self):
        self.assertEqual(smarttar.plain_text("One\nExec=evil\x1b[31m"), "One Exec=evil [31m")
        self.assertLessEqual(len(smarttar.plain_text("x" * 500)), 80)
        self.assertTrue(smarttar.guess_name("---.zip"))
        self.assertEqual(smarttar.slugify("C++ / Tools!"), "c-tools")


class LayoutTests(unittest.TestCase):
    """The layouts follow the way well-known apps are packed. The programs are only placeholders."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="smarttar-layouts-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        host = patch.object(smarttar.platform, "machine", return_value="x86_64")
        host.start()
        self.addCleanup(host.stop)

    def look(self, filename, files, links=()):
        make = samples.make_zip if filename.endswith(".zip") else samples.make_tar
        info = smarttar.inspect_archive(make(self.root / filename, files, links))
        self.assertEqual(info.kind, "portable")
        return info, smarttar.app_details(info, info.binaries[0])

    def check(self, found, program, name, version, icon):
        info, details = found
        self.assertEqual(info.binaries[0], program)
        self.assertTrue(info.certain, info.binaries)
        self.assertEqual((details.name, details.version, details.icon), (name, version, icon))
        return details

    def test_browser_with_helpers_and_application_ini(self):
        ini = b"[App]\nVendor=Mozilla\nName=Firefox\nRemotingName=firefox\nVersion=140.0.2\n[Gecko]\nMinVersion=140\n"
        files = [("firefox/" + name, APP, 0o755) for name in ("crashhelper", "crashreporter", "firefox-bin", "glxtest", "pingsender", "updater", "firefox")]
        files += [("firefox/application.ini", ini, 0o644), ("firefox/browser/chrome/icons/default/default16.png", PIC, 0o644), ("firefox/browser/chrome/icons/default/default128.png", PIC, 0o644)]
        details = self.check(self.look("firefox-140.0.2.tar.xz", files), "firefox/firefox", "Firefox", "140.0.2", "firefox/browser/chrome/icons/default/default128.png")
        self.assertEqual(details.wm_class, "firefox")

    def test_editor_with_product_json_and_start_script(self):
        product = json.dumps({"nameShort": "Code", "nameLong": "Visual Studio Code", "applicationName": "code", "version": "1.101.0"}).encode()
        base = "VSCode-linux-x64/"
        files = [(base + "bin/code", samples.script('exec "$(dirname "$0")/../code"\n'), 0o755), (base + "chrome-sandbox", APP, 0o755), (base + "chrome_crashpad_handler", APP, 0o755),
                 (base + "code", APP, 0o755), (base + "resources/app/product.json", product, 0o644), (base + "resources/app/resources/linux/code.png", PIC, 0o644),
                 (base + "resources/app/out/media/letterpress.svg", samples.SVG, 0o644), (base + "resources/app/node_modules/ripgrep/bin/rg", APP, 0o755)]
        self.check(self.look("code-stable-x64-1749000000.tar.gz", files), base + "code", "Visual Studio Code", "1.101.0", base + "resources/app/resources/linux/code.png")

    def test_messenger_whose_download_has_another_name(self):
        self.check(self.look("tsetup.5.2.3.tar.xz", [("Telegram/Telegram", APP, 0o755), ("Telegram/Updater", APP, 0o755)]), "Telegram/Telegram", "Telegram", "5.2.3", "")

    def test_privacy_browser_started_by_a_shell_command(self):
        command = "sh -c '\"$(dirname \"$*\")\"/Browser/start-tor-browser --detach || ([ !  -x \"$(dirname \"$*\")\"/Browser/start-tor-browser ] && \"$(dirname \"$*\")\"/start-tor-browser --detach)' dummy %k"
        base = "tor-browser/"
        files = [(base + "start-tor-browser.desktop", samples.desktop("Tor Browser Setup", command, "web-browser", Categories="Network;WebBrowser;Security;", StartupWMClass="Tor Browser"), 0o755),
                 (base + "Browser/start-tor-browser", samples.script(), 0o755), (base + "Browser/firefox", APP, 0o755), (base + "Browser/updater", APP, 0o755),
                 (base + "Browser/application.ini", b"[App]\nName=Firefox\nVersion=128.0\n", 0o644), (base + "Browser/browser/chrome/icons/default/default128.png", PIC, 0o644)]
        details = self.check(self.look("tor-browser-linux-x86_64-14.5.tar.xz", files), base + "Browser/start-tor-browser", "Tor Browser", "14.5", base + "Browser/browser/chrome/icons/default/default128.png")
        self.assertEqual((details.categories, details.wm_class, details.arguments, details.mime_types), ("Network;WebBrowser;Security;", "Tor Browser", (), ""))

    def test_ide_that_describes_its_own_start_file(self):
        product = {"name": "IntelliJ IDEA", "version": "2025.1.1", "productCode": "IU", "svgIconPath": "bin/idea.svg",
                   "launch": [{"os": "Linux", "arch": "amd64", "launcherPath": "bin/idea", "startupWmClass": "jetbrains-idea"}]}
        base = "idea-IU-251.25410.129/"
        files = [(base + "product-info.json", json.dumps(product).encode(), 0o644), (base + "bin/idea.svg", samples.SVG, 0o644), (base + "bin/idea.sh", samples.script(), 0o755),
                 (base + "bin/idea", APP, 0o755), (base + "bin/fsnotifier", APP, 0o755), (base + "jbr/bin/java", APP, 0o755)]
        details = self.check(self.look("ideaIU-2025.1.1.tar.gz", files), base + "bin/idea", "IntelliJ IDEA", "2025.1.1", base + "bin/idea.svg")
        self.assertEqual(details.wm_class, "jetbrains-idea")

    def test_3d_app_with_menu_file(self):
        base = "blender-4.5.1-linux-x64/"
        files = [(base + "blender-thumbnailer", APP, 0o755), (base + "blender", APP, 0o755), (base + "blender-symbolic.svg", samples.SVG, 0o644), (base + "blender.svg", samples.SVG, 0o644),
                 (base + "4.5/python/bin/python3.11", APP, 0o755), (base + "blender.desktop", samples.desktop("Blender", "blender %f", "blender", Categories="Graphics;3DGraphics;", MimeType="application/x-blender;"), 0o644)]
        details = self.check(self.look("blender-4.5.1-linux-x64.tar.xz", files), base + "blender", "Blender", "4.5.1", base + "blender.svg")
        self.assertEqual((details.arguments, details.mime_types, details.categories), (("%f",), "application/x-blender;", "Graphics;3DGraphics;"))

    def test_program_behind_a_link(self):
        files = [("Postman/app/Postman", APP, 0o755), ("Postman/app/chrome-sandbox", APP, 0o755), ("Postman/app/icons/icon_128x128.png", PIC, 0o644)]
        self.check(self.look("postman-linux-x64.tar.gz", files, [("Postman/Postman", "./app/Postman")]), "Postman/app/Postman", "Postman", "", "Postman/app/icons/icon_128x128.png")

    def test_start_script_is_preferred_over_the_program_it_prepares(self):
        files = [("Zotero_linux-x86_64/zotero-bin", APP, 0o755), ("Zotero_linux-x86_64/zotero", samples.script(), 0o755), ("Zotero_linux-x86_64/updater", APP, 0o755)]
        self.assertEqual(self.look("Zotero-7.0.15_linux-x86_64.tar.bz2", files)[0].binaries[0], "Zotero_linux-x86_64/zotero")
        files = [("zoom/zoom", APP, 0o755), ("zoom/ZoomLauncher", APP, 0o755), ("zoom/zopen", APP, 0o755)]
        info, details = self.look("zoom_x86_64.tar.xz", files)
        self.assertEqual((info.binaries[0], info.certain, details.name, details.wm_class), ("zoom/ZoomLauncher", True, "Zoom", "zoom"))

    def test_script_only_app_and_bundled_runtime(self):
        files = [("arduino-1.8.19/install.sh", samples.script(), 0o755), ("arduino-1.8.19/arduino", samples.script(), 0o755), ("arduino-1.8.19/arduino-builder", APP, 0o755),
                 ("arduino-1.8.19/java/bin/java", APP, 0o755), ("arduino-1.8.19/lib/arduino_icon.ico", PIC, 0o644)]
        self.check(self.look("arduino-1.8.19-linux64.tar.xz", files), "arduino-1.8.19/arduino", "Arduino", "1.8.19", "arduino-1.8.19/lib/arduino_icon.ico")

    def test_game_engine_and_exported_game(self):
        self.check(self.look("Godot_v4.4-stable_linux.x86_64.zip", [("Godot_v4.4-stable_linux.x86_64", APP, 0o755)]), "Godot_v4.4-stable_linux.x86_64", "Godot", "4.4", "")
        files = [("SpaceGame.x86_64", APP, 0o755), ("UnityPlayer.so", APP, 0o755), ("SpaceGame_Data/Resources/UnityPlayer.png", PIC, 0o644)]
        self.check(self.look("SpaceGame-linux.zip", files), "SpaceGame.x86_64", "SpaceGame", "", "")

    def test_more_well_known_layouts(self):
        """Download, program that has to win, name, version, and everything else in the download."""
        shooter = '"$ROOT/MyShooter/Binaries/Linux/MyShooter-Linux-Shipping" MyShooter "$@"\n'
        cases = [
            ("discord-0.0.98.tar.gz", "Discord/Discord", "Discord", "0.0.98", ["Discord/chrome-sandbox", "Discord/chrome_crashpad_handler"], {"Discord/postinst.sh": ""}),
            ("jetbrains-toolbox-2.5.2.tar.gz", "jetbrains-toolbox-2.5.2/jetbrains-toolbox", "JetBrains Toolbox", "2.5.2", [], {}),
            ("reaper729_linux_x86_64.tar.xz", "reaper_linux_x86_64/REAPER/reaper", "REAPER", "7.29", ["reaper_linux_x86_64/REAPER/reamote-server", "reaper_linux_x86_64/REAPER/Plugins/reaper_host_x86_64"], {"reaper_linux_x86_64/install-reaper.sh": ""}),
            ("ffmpeg-release-amd64-static.tar.xz", "ffmpeg-7.0.2-amd64-static/ffmpeg", "FFmpeg", "7.0.2", ["ffmpeg-7.0.2-amd64-static/ffprobe", "ffmpeg-7.0.2-amd64-static/qt-faststart"], {}),
            ("SummerStory-1.0-linux.tar.bz2", "SummerStory-1.0-linux/SummerStory.sh", "SummerStory", "1.0", ["SummerStory-1.0-linux/lib/py3-linux-x86_64/SummerStory"], {"SummerStory-1.0-linux/SummerStory.sh": ""}),
            ("MyShooter-Linux.zip", "LinuxNoEditor/MyShooter.sh", "MyShooter", "", ["LinuxNoEditor/MyShooter/Binaries/Linux/MyShooter-Linux-Shipping", "LinuxNoEditor/Engine/Binaries/Linux/CrashReportClient"], {"LinuxNoEditor/MyShooter.sh": shooter}),
            ("processing-4.3.4-linux-x64.tgz", "processing-4.3.4/processing", "Processing", "4.3.4", ["processing-4.3.4/java/bin/java"], {"processing-4.3.4/processing": "", "processing-4.3.4/processing-java": "", "processing-4.3.4/install.sh": ""}),
            ("eclipse-java-2025-06-R-linux-gtk-x86_64.tar.gz", "eclipse/eclipse", "Eclipse", "2025-06", [], {}),
            ("ripgrep-14.1.1-x86_64-unknown-linux-musl.tar.gz", "ripgrep-14.1.1-x86_64-unknown-linux-musl/rg", "Ripgrep", "14.1.1", [], {}),
        ]
        for filename, wanted, name, version, programs, scripts in cases:
            with self.subTest(filename=filename):
                files = [(path, samples.script(text), 0o755) for path, text in scripts.items()] + [(path, APP, 0o755) for path in programs]
                if wanted not in scripts:
                    files.append((wanted, APP, 0o755))
                self.check(self.look(filename, files), wanted, name, version, "")

    def test_downloads_that_only_look_like_apps(self):
        packages = [(f"LibreOffice_24.8_Linux_deb/DEBS/part{number}_amd64.deb", b"!<arch>\n", 0o644) for number in range(12)]
        cases = {
            "GE-Proton9-20.tar.gz": ("steam-tool", [("GE-Proton9-20/proton", samples.script(), 0o755), ("GE-Proton9-20/files/bin/wine", APP, 0o755), ("GE-Proton9-20/compatibilitytool.vdf", b"x", 0o644)]),
            "LibreOffice_24.8_Linux_deb.tar.gz": ("package-set", packages),
            "Papirus.tar.xz": ("theme", [("Papirus/index.theme", b"[Icon Theme]\n", 0o644), ("Papirus-Dark/index.theme", b"[Icon Theme]\n", 0o644), ("Papirus/48x48/apps/a.svg", samples.SVG, 0o644)]),
            "Sweet.tar.xz": ("theme", [("Sweet/metadata.json", b"{}", 0o644), ("Sweet/contents/defaults", b"x", 0o644)]),
            "letters.tar.xz": ("files", [("letters/metadata.json", b"{}", 0o644), ("letters/one.txt", b"x", 0o644)]),
            "JetBrainsMono.tar.xz": ("fonts", [("JetBrainsMono-Bold.ttf", b"\0\1\0\0", 0o644), ("JetBrainsMono-Regular.ttf", b"\0\1\0\0", 0o644), ("OFL.txt", b"x", 0o644), ("README.md", b"x", 0o644)]),
            "website.tar.xz": ("files", [("site/font.ttf", b"\0\1\0\0", 0o644), ("site/a.css", b"x", 0o644), ("site/b.css", b"x", 0o644), ("site/c.js", b"x", 0o644)]),
        }
        for filename, (kind, files) in cases.items():
            with self.subTest(filename=filename):
                info = smarttar.inspect_archive(samples.make_tar(self.root / filename, files))
                self.assertEqual((info.kind, info.binaries), (kind, ()))

    def test_two_equal_programs_are_left_to_the_person(self):
        info, details = self.look("toolbox-1.0.tar.gz", [("toolbox/first", APP, 0o755), ("toolbox/second", APP, 0o755)])
        self.assertFalse(info.certain)
        self.assertEqual((set(info.binaries), details.name), ({"toolbox/first", "toolbox/second"}, "Toolbox"))

    def test_main_program_without_permission_is_still_found(self):
        info, _ = self.look("editor-1.0.tar.gz", [("editor/editor", APP, 0o644), ("editor/tools/clean.sh", samples.script(), 0o755)])
        self.assertEqual(info.binaries, ("editor/editor",))
        self.assertEqual(info.make_executable, frozenset({"editor/editor"}))

    def test_personal_scripts_are_not_mistaken_for_apps(self):
        for name, files in {
            "dotfiles.tar.gz": [("dotfiles/backup.sh", samples.script(), 0o755), ("dotfiles/bashrc", b"alias ll=ls\n", 0o644)],
            "coolapp-1.0.tar.gz": [("coolapp-1.0/configure", samples.script(), 0o755), ("coolapp-1.0/Makefile", b"all:\n", 0o644), ("coolapp-1.0/coolapp.sh", samples.script(), 0o755)],
        }.items():
            with self.subTest(name=name):
                self.assertEqual(smarttar.inspect_archive(samples.make_tar(self.root / name, files)).binaries, ())


class MenuDetailTests(unittest.TestCase):
    def test_only_harmless_start_options_are_kept(self):
        self.assertEqual(smarttar.launch_arguments("AppRun --no-sandbox %U"), ("%U",))
        self.assertEqual(smarttar.launch_arguments("env BAMF=1 /usr/bin/code --unity-launch %F %F"), ("--unity-launch", "%F"))
        self.assertEqual(smarttar.launch_arguments("editor --new-window --class=Editor %f"), ("--new-window", "--class=Editor", "%f"))
        self.assertEqual(smarttar.launch_arguments('app --open "$(touch /tmp/x)" %u ; rm -rf ~'), ("%u",))
        self.assertEqual(smarttar.launch_arguments("/usr/bin/discord --url -- %u"), ("--url", "--", "%u"))
        self.assertEqual(smarttar.launch_arguments("app --open-url %U --quiet"), ("--open-url", "%U", "--quiet"))
        self.assertEqual(smarttar.launch_arguments("digikam -qwindowtitle %c %i %U"), ("%U",))
        self.assertEqual(smarttar.launch_arguments(""), ())

    def test_exec_lines_survive_a_round_trip(self):
        for path in ("/tmp/plain", "/tmp/My App/run", '/tmp/a"b`c$d\\e', "/tmp/100%"):
            with self.subTest(path=path):
                words = smarttar.split_exec(smarttar.desktop_quote(path) + " %U")
                self.assertEqual([word.replace("%%", "%") for word in words], [path, "%U"])

    def test_menu_sections_and_types_are_filtered(self):
        self.assertEqual(smarttar.clean_categories("Video;Player;KDE;"), "AudioVideo;Video;Player;")
        self.assertEqual(smarttar.clean_categories("Network;WebBrowser;Application;X-Suse;bad entry;"), "Network;WebBrowser;")
        self.assertEqual(smarttar.clean_categories("Nonsense"), "Utility;")
        self.assertEqual(smarttar.clean_mime_types("text/plain;x-scheme-handler/app;bad type;evil\n;"), "text/plain;x-scheme-handler/app;")

    def test_pictures_are_checked_before_they_are_used(self):
        self.assertEqual(smarttar.icon_suffix(samples.PNG), ".png")
        self.assertEqual(smarttar.icon_suffix(samples.SVG), ".svg")
        self.assertEqual(smarttar.icon_suffix(b"<svg xmlns='x'><script>alert(1)</script></svg>"), "")
        self.assertEqual(smarttar.icon_suffix(b"\x89PNG\r\n\x1a\n" + bytes(40)), "")
        self.assertEqual(smarttar.icon_suffix(b"MZ" + bytes(100)), "")

    def test_terminal_tools_are_noticed(self):
        with tempfile.TemporaryDirectory() as temporary:
            tool, app = Path(temporary) / "tool", Path(temporary) / "app"
            tool.write_bytes(samples.program(marks=b"usage: tool [options]"))
            app.write_bytes(samples.program() + b"\0" * 5_000_000)
            self.assertTrue(smarttar.looks_like_terminal_program(tool))
            self.assertFalse(smarttar.looks_like_terminal_program(app))


if __name__ == "__main__":
    unittest.main()
