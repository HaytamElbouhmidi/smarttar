#!/usr/bin/env python3
"""SmartTar v1.1.0 walk-through of the real windows by Haytam Elbouhmidi.

I set up SmartTar in a private virtual desktop with its own empty home folder, open
downloads the way a double-click does, press the same buttons that a person would press,
and check what ends up on the disk. A picture of each important window is saved on the way.

The downloads are made up for this check and none of them is ever started. The pictures
show real KDialog windows, but they do not replace a test on a real CachyOS computer.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import platform
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


VERSION = "1.1.0"
REPOSITORY = Path(__file__).resolve().parents[1]
REQUIRED_TOOLS = ("kdialog", "xdg-mime", "xvfb-run", "xauth", "import", "identify", "xdotool", "dbus-run-session")
WINDOW_MANAGERS = (("kwin_x11", "--no-kactivities"), ("openbox", "--sm-disable"))
WINDOW_TITLE = "^SmartTar($|[[:space:]])"
PROVENANCE = (
    "Real SmartTar and KDialog windows in a private virtual desktop. The downloads are harmless examples "
    "made for this check and none of them was started. Colors and window borders depend on the desktop theme."
)


class CaptureError(Exception):
    pass


@dataclass(frozen=True)
class Step:
    """One window: what it has to say, which button to press, and where to save its picture."""

    text: str
    press: str
    picture: str = ""
    caption: str = ""


def walk_through(downloads: Path) -> list[tuple[str, Path | None, list[Step]]]:
    """How each part starts, which file it opens, and the windows that have to appear."""
    return [
        ("right-click command", downloads / "Sketchpad-2.4.1-x86_64.AppImage", [
            Step("Install Sketchpad?", "main", "01-install.png", "SmartTar shows the name and version and asks before it installs anything."),
            Step("Sketchpad is installed", "cancel", "02-installed.png", "The app is in the menu and can be opened right away."),
        ]),
        ("double-click", downloads / "notebook-1.8.0-linux-x64.tar.xz", [
            Step("Install Notebook?", "second"),
            Step("What would you like to do with Notebook?", "cancel", "03-more-options.png", "More options for people who want to look inside first."),
            Step("Install Notebook?", "main"),
            Step("Notebook is installed", "cancel"),
        ]),
        ("double-click", downloads / "notebook-1.9.0-linux-x64.zip", [
            Step("Update Notebook?", "main", "04-update.png", "A newer download updates the installed app."),
            Step("Notebook is up to date", "cancel"),
        ]),
        ("double-click", downloads / "weather_3.2.1_amd64.deb", [
            Step("Install Weather?", "main"),
            Step("Weather is installed", "cancel"),
        ]),
        ("right-click command", downloads / "SetupWizard.exe", [
            Step("This is a Windows program", "cancel", "05-windows-download.png", "Downloads for other systems get a clear explanation."),
        ]),
        ("double-click", downloads / "holiday-letters.tar.gz", [
            Step("Unpack holiday-letters.tar.gz?", "main", "06-unpack.png", "Downloads without an app are unpacked into a new folder."),
            Step("Your files are ready", "cancel"),
        ]),
        ("app menu", None, [
            Step("What would you like to do?", "apps", "07-home.png", "The SmartTar window from the app menu."),
            Step("Your apps", "notebook", "08-my-apps.png", "Every app that was installed with SmartTar."),
            Step("Notebook Version 1.9.0", "remove", "09-one-app.png", "Open an app, put it on the desktop or remove it."),
            Step("Remove Notebook?", "main"),
            Step("Notebook was removed", "main"),
            Step("Your apps", "cancel"),
            Step("What would you like to do?", "setup"),
            Step("Default app for downloads", "all", "10-defaults.png", "Choose which downloads open with SmartTar for this account."),
            Step("SmartTar opens all supported file types", "main"),
            Step("What would you like to do?", "cancel"),
        ]),
    ]


def make_downloads(folder: Path) -> dict[Path, str]:
    """Create the example downloads and remember their checksums."""
    sys.path.insert(0, str(REPOSITORY))
    from tests import samples

    folder.mkdir(parents=True)
    (folder.parent / "Desktop").mkdir()
    image = samples.make_appimage(folder / "Sketchpad-2.4.1-x86_64.AppImage")
    os.truncate(image, 48 * 1024 * 1024)  # Empty space at the end gives the example a normal size.
    for version, make, ending in (("1.8.0", samples.make_tar, "tar.xz"), ("1.9.0", samples.make_zip, "zip")):
        make(folder / f"notebook-{version}-linux-x64.{ending}", [
            ("Notebook/notebook", samples.program(marks=b"libQt6Widgets.so.6 " + version.encode()) + bytes(36_000_000), 0o755),
            ("Notebook/notebook.png", samples.PNG, 0o644), ("Notebook/readme.txt", b"This example is never started.\n", 0o644),
        ])
    samples.make_deb(folder / "weather_3.2.1_amd64.deb", [
        ("opt/Weather/weather", samples.program(marks=b"libQt6Widgets.so.6"), 0o755),
        ("usr/share/applications/weather.desktop", samples.desktop("Weather", "/opt/Weather/weather %U", "weather"), 0o644),
    ])
    (folder / "SetupWizard.exe").write_bytes(b"MZ" + bytes(4096))
    samples.make_tar(folder / "holiday-letters.tar.gz", [(f"letters/letter-{number}.txt", b"Hello from the beach\n" * 900, 0o644) for number in range(1, 5)])
    return {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.iterdir()}


def command(*args: str, check: bool = True, timeout: float = 15) -> str:
    result = subprocess.run(args, text=True, capture_output=True, timeout=timeout, check=False)
    if check and result.returncode:
        raise CaptureError(f"{args[0]} failed: {result.stderr.strip() or result.stdout.strip() or result.returncode}")
    return result.stdout


def stop_process(process: subprocess.Popen) -> None:
    """End a process group that this tool started itself."""
    for attempt in (signal.SIGTERM, signal.SIGKILL):
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, attempt)
            process.wait(timeout=3)
        except (subprocess.TimeoutExpired, ProcessLookupError):
            continue


def dialog_words(owner: str) -> list[str]:
    """Read the options that KDialog was started with."""
    try:
        words = Path(f"/proc/{owner}/cmdline").read_bytes().decode("utf-8", "replace").split("\0")[:-1]
    except OSError:
        return []
    return words if words and Path(words[0]).name == "kdialog" else []


def plain(words: list[str]) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", " ".join(words))).split())


def visible_windows() -> list[tuple[str, str]]:
    """List SmartTar windows with their process. X11 reuses window numbers, so both are needed."""
    found = []
    for window in command("xdotool", "search", "--onlyvisible", "--name", WINDOW_TITLE, check=False).split():
        owner = command("xdotool", "getwindowpid", window, check=False).strip() if window.isdigit() else ""
        if owner.isdigit():
            found.append((window, owner))
    return found


def next_window(process: subprocess.Popen, text: str, earlier: set[tuple[str, str]]) -> tuple[tuple[str, str], list[str]]:
    deadline = time.monotonic() + (90 if text == "SmartTar opens all supported file types" else 25)
    seen = ""
    while time.monotonic() < deadline:
        for window in visible_windows():
            words = dialog_words(window[1])
            if window in earlier or not words or "--progressbar" in words:
                continue
            seen = plain(words)
            if text in seen:
                time.sleep(0.6)  # Let the window finish drawing.
                return window, words
            raise CaptureError(f"Expected a window with {text!r}, but SmartTar shows: {seen}")
        if process.poll():
            raise CaptureError(f"SmartTar ended with status {process.returncode} before the window {text!r}.")
        time.sleep(0.1)
    raise CaptureError(f"The window {text!r} did not appear. Last window: {seen or 'none'}")


def press(window: tuple[str, str], words: list[str], button: str) -> None:
    if button == "main":
        keys = ["Return"]
    elif button == "second":
        keys = ["Tab", "Return"]
    elif button == "cancel":
        keys = ["Escape"]
    else:
        tags = words[words.index("--menu") + 2::2] if "--menu" in words else []
        if button not in tags:
            raise CaptureError(f"The menu has no entry {button!r}: {tags}")
        keys = ["Home", *["Down"] * tags.index(button), "Return"]
    command("xdotool", "windowactivate", "--sync", window[0], check=False)
    command("xdotool", "key", "--clearmodifiers", "--delay", "80", *keys)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if window not in visible_windows():
            return
        time.sleep(0.1)
    raise CaptureError(f"A window stayed open after pressing {button!r}: {plain(words)}")


def save_picture(window: str, path: Path) -> dict[str, object]:
    # Keep the whole frame on screen even when Openbox places it near the pointer.
    command("xdotool", "windowmove", window, "32", "32")
    command("xdotool", "mousemove", "1365", "859")  # A line under the mouse pointer would look selected.
    time.sleep(0.3)
    command("import", "-window", window, "-frame", str(path))
    header = path.read_bytes()[:24]
    if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise CaptureError(f"The picture is not a PNG image: {path.name}")
    width, height = struct.unpack(">II", header[16:24])
    geometry = command("xdotool", "getwindowgeometry", "--shell", window)
    dimensions = dict(line.split("=", 1) for line in geometry.splitlines() if "=" in line)
    if width < int(dimensions["WIDTH"]) or height < int(dimensions["HEIGHT"]):
        raise CaptureError(f"The picture cuts off part of the window: {path.name}")
    colors = command("identify", "-format", "%k", str(path)).strip()
    if not 120 <= width <= 1300 or not 70 <= height <= 900 or not colors.isdigit() or int(colors) < 16:
        raise CaptureError(f"The picture looks empty or has an unexpected size: {path.name}, {width} x {height}")
    return {"file": path.name, "width": width, "height": height, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def start_window_manager(log) -> tuple[subprocess.Popen, str]:
    for words in WINDOW_MANAGERS:
        if shutil.which(words[0]) is None:
            continue
        process = subprocess.Popen(words, stdout=log, stderr=log, start_new_session=True, env={**os.environ, "KWIN_COMPOSE": "N"})
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and process.poll() is None:
            count = command("xdotool", "get_num_desktops", check=False).strip()
            if count.isdigit() and int(count) > 0:
                return process, words[0]
            time.sleep(0.2)
        stop_process(process)
    raise CaptureError("No window manager could be started. Install openbox or KWin.")


def check_results(home: Path, downloads: dict[Path, str]) -> None:
    apps = home / ".local/opt/smarttar"
    menu = home / ".local/share/applications"
    checks = {
        "Sketchpad is installed": (apps / "sketchpad/smarttar.json").is_file() and (menu / "smarttar-sketchpad.desktop").is_file(),
        "Sketchpad has its own icon": (apps / "sketchpad/icon.svg").is_file(),
        "Weather came out of its package": (apps / "weather/payload/opt/Weather/weather").is_file(),
        "Notebook is gone from the menu": not (apps / "notebook").exists() and not (menu / "smarttar-notebook.desktop").exists(),
        "Both old versions are in the Trash": len(list((home / ".local/share/Trash/files").glob("notebook*"))) == 2,
        "The letters are unpacked": len(list((home / "Downloads/holiday-letters/letters").glob("*.txt"))) == 4,
        "No hidden leftovers": not [path for path in apps.iterdir() if path.name.startswith(".")],
        "The downloads did not change": all(hashlib.sha256(path.read_bytes()).hexdigest() == digest for path, digest in downloads.items()),
    }
    for name, passed in checks.items():
        print(f"{'OK' if passed else 'FAILED'}: {name}", flush=True)
    if not all(checks.values()):
        raise CaptureError("The walk-through did not leave the expected files behind.")


def set_up(home: Path) -> dict[str, str]:
    """Run the real manual setup and make sure that the desktop opens every kind of download with SmartTar."""
    result = subprocess.run(["bash", str(REPOSITORY / "install.sh"), "--manual"], text=True, capture_output=True, timeout=90, check=False)
    if result.returncode:
        raise CaptureError(f"The setup ended with status {result.returncode}: {result.stdout}{result.stderr}")
    program = home / ".local/share/smarttar/smarttar.py"
    report = subprocess.run([sys.executable, str(program), "--doctor"], text=True, capture_output=True, timeout=90, check=False)
    if report.returncode:
        raise CaptureError(f"The setup check failed: {report.stdout}{report.stderr}")
    print("OK: The setup is active on this desktop", flush=True)
    sys.path.insert(0, str(REPOSITORY))
    from tests import samples

    folder = home / "types"
    folder.mkdir()
    for ending in ("tar.gz", "tgz", "tar.xz", "tar.bz2", "tar.zst", "tar"):
        samples.make_tar(folder / f"example.{ending}", [("example/readme.txt", b"x", 0o644)])
    samples.make_zip(folder / "example.zip", [("example/readme.txt", b"x", 0o644)])
    samples.make_deb(folder / "example.deb", [("opt/example/readme.txt", b"x", 0o644)])
    samples.make_rpm(folder / "example.rpm", [("opt/example/readme.txt", b"x", 0o644)])
    samples.make_appimage(folder / "example.AppImage")
    found = {}
    for path in sorted(folder.iterdir()):
        mime_type = command("xdg-mime", "query", "filetype", str(path)).strip()
        default = command("xdg-mime", "query", "default", mime_type, check=False).strip()
        print(f"{'OK' if default == 'smarttar-handler.desktop' else 'FAILED'}: {path.name} is {mime_type} and opens with {default or 'nothing'}", flush=True)
        found[path.name] = mime_type
        if default != "smarttar-handler.desktop":
            raise CaptureError(f"A double-click on {path.name} does not open SmartTar.")
    return found


def start(way: str, path: Path | None, home: Path) -> subprocess.Popen:
    """Open a download as the file manager does it, or start SmartTar from its menu entry."""
    program = [sys.executable, str(home / ".local/share/smarttar/smarttar.py")]
    opener = next((name for name in ("kioclient", "kioclient6", "kioclient5") if shutil.which(name)), None)
    if way == "double-click" and opener:
        words = [opener, "exec", str(path)]
    else:
        words = [*program, *([str(path)] if path else [])]
    return subprocess.Popen(words, start_new_session=True)


def smarttar_is_open(home: Path) -> bool:
    for folder in Path("/proc").iterdir():
        try:
            if folder.name.isdigit() and str(home / ".local/share/smarttar/smarttar.py").encode() in (folder / "cmdline").read_bytes():
                return True
        except OSError:
            continue
    return False


def capture_session(session: Path) -> None:
    output = session / "screenshots"
    output.mkdir()
    home = session / "home"
    downloads = make_downloads(home / "Downloads")
    pictures = []
    windows = 0
    file_types = set_up(home)
    with (session / "manager.log").open("w", encoding="utf-8") as log:
        manager, manager_name = start_window_manager(log)
        try:
            for way, path, steps in walk_through(home / "Downloads"):
                print(f"-- {way}: {path.name if path else 'SmartTar'}", flush=True)
                process = start(way, path, home)
                earlier: set[tuple[str, str]] = set()
                try:
                    for step in steps:
                        window, details = next_window(process, step.text, earlier)
                        if step.picture:
                            pictures.append({**save_picture(window[0], output / step.picture), "caption": step.caption})
                        command("xdotool", "mousemove", "683", "430")
                        press(window, details, step.press)
                        earlier.add(window)
                        windows += 1
                        print(f"OK: {step.text} -> {step.press}", flush=True)
                    status = process.wait(timeout=20)
                    if status:
                        raise CaptureError(f"{way} ended with status {status}.")
                    deadline = time.monotonic() + 10
                    while smarttar_is_open(home):
                        if time.monotonic() > deadline:
                            raise CaptureError("SmartTar did not end after its last window was closed.")
                        time.sleep(0.1)
                finally:
                    stop_process(process)
            check_results(home, downloads)
            report = command(sys.executable, str(home / ".local/share/smarttar/smarttar.py"), "--doctor", timeout=90)
            for kind in ("application/x-7z-compressed", "application/vnd.flatpak.ref", "application/java-archive", "application/x-shellscript"):
                if f"Default association ({kind}): 'smarttar-handler.desktop'" not in report:
                    raise CaptureError(f"KDE did not select SmartTar for {kind}.")
                print(f"OK: All supported file types includes {kind}", flush=True)
        finally:
            stop_process(manager)
    details = {
        "capture_helper_version": VERSION,
        "smarttar_version": command(sys.executable, str(REPOSITORY / "smarttar.py"), "--version").strip(),
        "captured_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_revision": os.environ.get("GITHUB_SHA") or command("git", "-C", str(REPOSITORY), "rev-parse", "HEAD", check=False).strip() or None,
        "operating_system": platform.freedesktop_os_release().get("PRETTY_NAME", "Linux"),
        "kdialog": command("kdialog", "--version").strip(),
        "window_manager": manager_name,
        "windows_answered": windows,
        "file_types_that_open_with_smarttar": file_types,
        "provenance": PROVENANCE,
        "tested_on_a_real_cachyos_computer": False,
        "screenshots": pictures,
    }
    (output / "capture.json").write_text(json.dumps(details, indent=2) + "\n", encoding="utf-8")


def isolated_environment(session: Path) -> dict[str, str]:
    keep = ("PATH", "GITHUB_SHA", "SSL_CERT_FILE")
    environment = {key: os.environ[key] for key in keep if key in os.environ}
    answer = subprocess.run(["kdialog", "--version"], env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, text=True, capture_output=True, timeout=30, check=False)
    version = re.search(r"(\d+)\.\d+", answer.stdout)
    for folder in ("home", "runtime", "tmp"):
        (session / folder).mkdir(mode=0o700)
    environment.update({
        "HOME": str(session / "home"),
        "XDG_RUNTIME_DIR": str(session / "runtime"),
        "TMPDIR": str(session / "tmp"),
        "XDG_CURRENT_DESKTOP": "KDE",
        "KDE_FULL_SESSION": "true",
        "KDE_SESSION_VERSION": "5" if version and int(version[1]) < 24 else "6",
        "QT_QPA_PLATFORM": "xcb",
        "QT_LOGGING_RULES": "*=false",
        "LIBGL_ALWAYS_SOFTWARE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    })
    return environment


def capture(output: Path) -> None:
    if os.geteuid() == 0:
        raise CaptureError("Run this as a normal user. SmartTar refuses to show windows for root.")
    missing = [name for name in REQUIRED_TOOLS if shutil.which(name) is None]
    if missing:
        raise CaptureError("Missing tools for the virtual desktop: " + ", ".join(missing))
    if output.exists() or output.is_symlink():
        raise CaptureError("Choose a new output folder. Existing pictures are not overwritten.")
    with tempfile.TemporaryDirectory(prefix="smarttar-windows-") as temporary:
        session = Path(temporary)
        with (session / "session.log").open("w+", encoding="utf-8", errors="replace") as log:
            process = subprocess.Popen(
                ["xvfb-run", "--auto-servernum", "--server-args=-screen 0 1366x860x24 -nolisten tcp",
                 "dbus-run-session", "--", sys.executable, str(Path(__file__).resolve()), "--worker", str(session)],
                env=isolated_environment(session), start_new_session=True, stderr=log,
            )
            try:
                if process.wait(timeout=300) != 0:
                    log.seek(0)
                    print("".join(log.readlines()[-40:]), file=sys.stderr)
                    raise CaptureError("The walk-through stopped early. No pictures were saved.")
            finally:
                stop_process(process)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(session / "screenshots", output)
    print(f"Saved {len(list(output.glob('*.png')))} pictures in {output}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Walk through the real SmartTar windows and save pictures of them.")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--output", type=Path, default=Path("artifacts/screenshots"), help="new output folder")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.worker:
            if not os.environ.get("DISPLAY") or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
                raise CaptureError("The virtual desktop is not available.")
            capture_session(args.worker)
        else:
            capture(args.output.expanduser().resolve())
    except (CaptureError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Window check failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
