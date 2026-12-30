#!/usr/bin/env python3
"""SmartTar v1.1.0, an easy installer for downloaded Linux apps on KDE."""

# Copyright (c) 2026 Haytam Elbouhmidi
# SPDX-License-Identifier: MIT

from __future__ import annotations

import argparse
import bz2
import dataclasses
import errno
import fcntl
import gzip
import hashlib
import html
import json
import lzma
import os
import platform
import posixpath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import threading
import time
import urllib.parse
import zipfile
import zlib
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

try:
    from compression import zstd
except ImportError:  # Python 3.13 and older use the zstd program instead.
    zstd = None


VERSION = "1.1.0"
DESKTOP_ID = "smarttar-handler.desktop"
ICON_NAME = "smarttar"
SYSTEM_SCRIPT = Path("/usr/lib/smarttar/smarttar.py")
SYSTEM_COMMAND = Path("/usr/bin/smarttar")
SYSTEM_DESKTOP = Path("/usr/share/applications/smarttar-handler.desktop")

# SmartTar opens these file types when they are double-clicked.
MIME_TYPE = "application/x-compressed-tar"
APPIMAGE_MIME_TYPES = (
    "application/vnd.appimage",
    "application/x-iso9660-appimage",
    "application/x-appimage",
)
ZIP_MIME_TYPE = "application/zip"
MORE_MIME_TYPES = (
    "application/x-xz-compressed-tar",
    "application/x-bzip2-compressed-tar",
    "application/x-bzip-compressed-tar",
    "application/x-bzip1-compressed-tar",
    "application/x-zstd-compressed-tar",
    "application/x-lzma-compressed-tar",
    "application/x-tar",
    ZIP_MIME_TYPE,
    "application/vnd.debian.binary-package",
    "application/x-rpm",
)
MIME_TYPES = (MIME_TYPE, *APPIMAGE_MIME_TYPES, *MORE_MIME_TYPES)

# Available through Open With, or as defaults when the user selects all types.
OFFERED_MIME_TYPES = (
    "application/x-7z-compressed",
    "application/vnd.rar",
    "application/vnd.ms-cab-compressed",
    "application/x-ustar",
    "application/x-lzip-compressed-tar",
    "application/x-lz4-compressed-tar",
    "application/x-tarz",
    "application/gzip",
    "application/x-xz",
    "application/x-lzma",
    "application/x-bzip2",
    "application/zstd",
    "application/vnd.flatpak.ref",
    "application/vnd.flatpak",
    "application/vnd.flatpak.repo",
    "application/java-archive",
    "application/vnd.snap",
    "application/vnd.microsoft.portable-executable",
    "application/x-msdownload",
    "application/x-dosexec",
    "application/x-ms-ne-executable",
    "application/x-msi",
    "application/msix",
    "application/appx",
    "application/x-apple-diskimage",
    "application/x-xar",
    "application/vnd.android.package-archive",
    "application/vnd.efi.iso",
    "application/vnd.efi.img",
    "application/x-partial-download",
)
# Advertise programs and scripts in the personal launcher only after opting in.
RIGHT_CLICK_MIME_TYPES = (
    "application/x-executable",
    "application/x-pie-executable",
    "application/x-sharedlib",
    "application/x-shellscript",
    "text/x-shellscript",
)
EXTRA_MIME_TYPES = (*OFFERED_MIME_TYPES, *RIGHT_CLICK_MIME_TYPES)
ALL_MIME_TYPES = (*MIME_TYPES, *EXTRA_MIME_TYPES)

MAX_ARCHIVE_BYTES = 8 * 1024 * 1024 * 1024
MAX_EXPANDED_BYTES = 16 * 1024 * 1024 * 1024
MAX_ENTRIES = 100_000
MAX_FILE_BYTES = 8 * 1024 * 1024 * 1024
MAX_APPIMAGE_BYTES = MAX_FILE_BYTES
MAX_METADATA_BYTES = 1024 * 1024
MAX_TOTAL_METADATA_BYTES = 16 * 1024 * 1024
MAX_TAR_OVERHEAD_BYTES = 384 * 1024 * 1024
MAX_ZIP_DIRECTORY_BYTES = 64 * 1024 * 1024
MAX_DECODER_MEMORY = 1024 * 1024 * 1024
MAX_CLUE_BYTES = 16 * 1024 * 1024
MAX_LINK_STEPS = 5_000_000
MAX_ICON_BYTES = 4 * 1024 * 1024
COPY_CHUNK_BYTES = 1024 * 1024

# Endings are checked in this order, so longer ones come first.
DOWNLOAD_SUFFIXES = (
    ".pkg.tar.zst", ".pkg.tar.xz", ".pkg.tar.gz", ".pkg.tar",
    ".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst", ".tar.lzma", ".tar.lz4", ".tar.lz", ".tar.bz", ".tar.z", ".tar",
    ".tgz", ".txz", ".tbz2", ".tbz", ".tb2", ".tzst", ".tlz", ".taz",
    ".appimage", ".flatpakref", ".flatpakrepo", ".flatpak", ".pacman", ".snap",
    ".zip", ".7z", ".rar", ".deb", ".rpm", ".jar", ".gz", ".xz", ".bz2", ".zst", ".lzma",
    ".run", ".sh", ".bin", ".bundle", ".x86_64", ".x64", ".x86", ".exe", ".msi", ".msix", ".appx",
    ".dmg", ".pkg", ".apk", ".xapk", ".iso", ".img",
)
TAR_SUFFIXES = tuple(suffix for suffix in DOWNLOAD_SUFFIXES if ".tar" in suffix) + (
    ".tgz", ".txz", ".tbz2", ".tbz", ".tb2", ".tzst", ".tlz", ".taz", ".pacman",
)
UNFINISHED_SUFFIXES = (".part", ".partial", ".crdownload", ".download", ".opdownload", ".aria2", ".!ut", ".tmp")
# Small files that websites put next to the real download.
EXTRA_FILE_SUFFIXES = (
    ".sha1", ".sha256", ".sha256sum", ".sha512", ".sha512sum", ".md5", ".md5sum", ".asc", ".sig", ".sign", ".minisig", ".zsync", ".blockmap",
)
APPIMAGE_MARK = b"AI"


class SmartTarError(Exception):
    """A problem that SmartTar can explain. The hint says what to do next."""

    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


class LinkProblem(SmartTarError):
    """A link in an archive leads nowhere or out of the app's folder."""


class Cancelled(SmartTarError):
    """The person pressed Cancel."""

    def __init__(self):
        super().__init__("Cancelled. Nothing was changed.")


class PasswordNeeded(SmartTarError):
    """The download is locked with a password."""

    def __init__(self):
        super().__init__("This file is protected with a password.", "Open it with your archive app, which can ask for the password.")


@dataclass(frozen=True)
class Entry:
    path: str
    size: int
    executable: bool
    directory: bool
    link_type: str = ""
    link_target: str = ""


@dataclass(frozen=True)
class Program:
    """Something inside a download that could be started."""

    path: str
    kind: str
    architecture: str = ""
    text: str = ""


@dataclass(frozen=True)
class AppDetails:
    """What the application menu shows for an app."""

    name: str = ""
    version: str = ""
    comment: str = ""
    categories: str = "Utility;"
    wm_class: str = ""
    mime_types: str = ""
    arguments: tuple[str, ...] = ()
    terminal: bool = False
    icon: str = ""


@dataclass(frozen=True)
class Inspection:
    archive: Path
    entries: tuple[Entry, ...]
    kind: str
    binaries: tuple[str, ...]
    expanded_size: int
    archive_sha256: str
    container: str = "gzip"
    fingerprint: tuple[int, ...] = ()
    links: dict = dataclasses.field(default_factory=dict)
    make_executable: frozenset = frozenset()
    certain: bool = True
    desktop_files: tuple = ()
    facts: dict = dataclasses.field(default_factory=dict)
    nested: tuple[str, ...] = ()
    architecture: str = ""

    def as_dict(self) -> dict:
        result = {
            "version": VERSION,
            "archive": str(self.archive),
            "kind": self.kind,
            "format": self.container,
            "entry_count": len(self.entries),
            "expanded_bytes": self.expanded_size,
            "portable_candidates": list(self.binaries),
            "archive_sha256": self.archive_sha256,
        }
        if self.binaries:
            details = app_details(self, self.binaries[0])
            result.update({"app_name": details.name, "app_version": details.version, "app_icon": details.icon})
        if self.nested:
            result["downloads_inside"] = list(self.nested)
        return result


@dataclass(frozen=True)
class AppImageInspection:
    """One file that is an app by itself. That is an AppImage, a plain program or a Java app."""

    image: Path
    appimage_type: int
    architecture: str
    size: int
    fingerprint: tuple[int, ...]
    header: bytes
    kind: str = "appimage"
    details: AppDetails = AppDetails()
    icon_data: bytes = b""
    needs_fuse2: bool = False

    def as_dict(self) -> dict:
        return {
            "version": VERSION,
            "image": str(self.image),
            "kind": self.kind,
            "appimage_type": self.appimage_type,
            "architecture": self.architecture,
            "size_bytes": self.size,
            "app_name": self.details.name or guess_name(self.image.name),
            "app_version": self.details.version or guess_version(self.image.name),
            "app_icon": icon_suffix(self.icon_data).lstrip("."),
        }


@dataclass(frozen=True)
class InstalledApp:
    slug: str
    folder: Path
    launcher: Path
    name: str
    version: str = ""
    record: dict = dataclasses.field(default_factory=dict)

    @property
    def title(self) -> str:
        return f"{self.name} {self.version}".strip()


@dataclass(frozen=True)
class InstallPlan:
    """Where an app goes and what it is called. Older versions are listed in replaces."""

    slug: str
    details: AppDetails
    replaces: tuple[InstalledApp, ...] = ()


def data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def data_folders() -> list[Path]:
    """The personal and the shared folders where the desktop looks for apps and file types."""
    return [data_home(), *(Path(item) for item in (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if item)]


def config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def app_root() -> Path:
    return Path.home() / ".local/opt/smarttar"


def application_dir() -> Path:
    return data_home() / "applications"


def user_folder(kind: str, fallback: str) -> Path:
    """Find folders such as Downloads, which have other names in other languages."""
    try:
        text = (config_home() / "user-dirs.dirs").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    match = re.search(rf'^XDG_{kind}_DIR="([^"\n]+)"', text, flags=re.MULTILINE)
    folder = Path(match.group(1).replace("$HOME", str(Path.home()))) if match else Path.home() / fallback
    return folder if folder.is_dir() else Path.home()


def require_desktop_user() -> None:
    if os.geteuid() == 0 or os.environ.get("SUDO_USER") or os.environ.get("SUDO_UID"):
        raise SmartTarError("Run SmartTar as your normal desktop user, without sudo.")


def package_installed() -> bool:
    return SYSTEM_SCRIPT.is_file() and SYSTEM_COMMAND.is_file() and os.access(SYSTEM_COMMAND, os.X_OK)


def smarttar_command(script_path: Path | None = None) -> str:
    if package_installed():
        return str(SYSTEM_COMMAND)
    return f"python3 {desktop_quote(str(script_path or Path(__file__).resolve()))}"


def handler_exec(script_path: Path) -> str:
    return f"{smarttar_command(script_path)} %f"


# Names, versions and sizes in plain language


def plain_text(value: str, limit: int = 80) -> str:
    """Make text from a download safe to show and safe to store in a menu entry."""
    value = "".join(char if char.isprintable() else " " for char in str(value))
    value = re.sub(r"\s+", " ", value).strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def human_size(size: int) -> str:
    for unit, factor in (("GB", 10 ** 9), ("MB", 10 ** 6), ("KB", 10 ** 3)):
        if size >= factor:
            amount = size / factor
            return f"{amount:.1f} {unit}" if amount < 10 else f"{amount:.0f} {unit}"
    return f"{size} bytes"


def name_without_suffix(filename: str) -> str:
    lowered = filename.lower()
    for suffix in DOWNLOAD_SUFFIXES:
        if lowered.endswith(suffix) and len(filename) > len(suffix):
            return filename[: -len(suffix)]
    return filename


PLATFORM_WORD = re.compile(
    r"(?:linux(?:32|64|bit)?|lin(?:32|64)|gnu|musl|glibc[\d.]*|x86|x64|x86_64|86|64|amd64|i[3-6]86|arm64|aarch64|armv\d\w*|armhf|"
    r"(?:64|32)bit|portable|stable|release|latest|build|setup|installer|nightly|appimage|anylinux|ubuntu[\d.]*|debian\d*|"
    r"fedora\d*|gtk\d*|qt\d*|all|any|universal|unknown|generic|main|master|src|source)",
    re.IGNORECASE,
)
SHORT_NAMES = {
    "ide": "IDE", "obs": "OBS", "vlc": "VLC", "gimp": "GIMP", "pdf": "PDF", "vpn": "VPN", "usb": "USB", "3d": "3D",
    "jetbrains": "JetBrains", "ffmpeg": "FFmpeg", "libreoffice": "LibreOffice", "github": "GitHub", "qbittorrent": "qBittorrent",
    "yt dlp": "yt-dlp", "node": "Node.js", "renpy": "Ren'Py", "reaper": "REAPER", "osu": "osu!", "rpcs3": "RPCS3", "pcsx2": "PCSX2",
    "onlyoffice": "ONLYOFFICE", "freecad": "FreeCAD", "keepassxc": "KeePassXC", "openttd": "OpenTTD", "vscodium": "VSCodium",
    "rustdesk": "RustDesk", "gh": "GitHub CLI", "powershell": "PowerShell", "clonehero": "Clone Hero", "devilutionx": "DevilutionX", "dbeaver-ce": "DBeaver",
    "freetube": "FreeTube", "marktext": "MarkText", "openrct2": "OpenRCT2", "libreelec": "LibreELEC", "wezterm": "WezTerm", "qutebrowser": "qutebrowser",
}
GENERIC_NAMES = {"", "app", "apprun", "application", "archive", "bin", "download", "file", "launch", "launcher", "linux", "main", "program", "run", "start", "x64"}


def guess_name(filename: str) -> str:
    """Turn a download name such as Obsidian-1.8.10.AppImage into Obsidian."""
    words: list[str] = []
    for word in re.split(r"[\s_+\-()\[\]]+|\.(?=\d|linux)|(?<=linux)\.", name_without_suffix(filename)):
        if not word:
            continue
        if re.fullmatch(r"v?\d+[\d.]*(?:[a-z]+\d*)?", word, re.IGNORECASE) or PLATFORM_WORD.fullmatch(word):
            if words:
                break
            if PLATFORM_WORD.fullmatch(word):
                continue
        words.append(word)
    name = " ".join(words) or name_without_suffix(filename)
    if name == name.lower():
        name = SHORT_NAMES.get(name) or " ".join(SHORT_NAMES.get(word, word[:1].upper() + word[1:]) for word in name.split(" "))
    return plain_text(name, 60)


def tidy_name(name: str, version: str) -> str:
    """Leave out words that change with every version, so an update is recognized as the same app."""
    name = re.sub(r"(?i)\s+(?:Setup|Installer|Portable|AppImage)$", "", name)
    for number in re.findall(r"(?<!\S)v?(\d+(?:\.\d+)+|\d+$)(?!\S)", name):
        if f"{version}.".startswith(f"{number}."):
            name = re.sub(rf"\s+v?{re.escape(number)}(?!\S)", "", name)
    return SHORT_NAMES.get(name, name)


def guess_version(filename: str) -> str:
    if match := re.match(r"(?i)reaper(\d)(\d\d)(?!\d)", filename):
        return f"{match[1]}.{match[2]}"  # REAPER leaves out the dot
    text = re.sub(r"(?i)x86[-_]64|x64|amd64|i[3-6]86|arm64|aarch64|glibc[\d.]*|(?:64|32)[-_]?bit|ubuntu[\d.]*|gtk\d|qt\d|linux(?:32|64)", "~", name_without_suffix(filename))
    match = re.search(r"(?<![A-Za-z0-9])v?(\d+(?:\.\d+)+(?:[-~.]?(?:alpha|beta|rc|pre|dev)(?:[-.]?\d+)?)?)", text, re.IGNORECASE)
    if match is None:
        match = re.search(r"(?<!\d)(20\d\d[-_](?:0[1-9]|1[0-2])(?:[-_][0-3]\d)?)(?!\d)", text)
    if match is None:
        match = re.search(r"[-_ ]v?(20\d{6}|\d{1,4})(?![A-Za-z0-9.])", text, re.IGNORECASE)
    return match.group(1).replace("_", "-") if match else ""


def clean_version(value: str) -> str:
    """Keep the part of a version that means something to people."""
    value = re.sub(r"^[vV](?=\d)", "", value.strip()).partition("@")[0]
    value = re.sub(r"(?:[.+~_-](?:g(?:it)?[0-9a-f]{7,}|glibc[\d.]*|x86_64|amd64)|\+\d+)+$", "", value)
    if not value[:1].isdigit() or not value.strip("0.") or re.fullmatch(r"(?=\d*[a-f])[0-9a-f]{7,40}", value):
        return ""  # Not a version, only zeros, or the number of a code change.
    return plain_text(value, 30)


def app_key(name: str) -> str:
    """Compare app names without caring about capitals, spaces or punctuation. C++ and C# stay different."""
    return re.sub(r"[^\w+#]|_", "", name.lower())


def version_parts(version: str) -> tuple[int, ...]:
    if re.match(r"20\d\d-\d\d(?!\d)", version):
        version = version.replace("-", ".")
    match = re.match(r"v?(\d+(?:\.\d+)*)(?!\w)", version)
    parts = [int(part) for part in match.group(1).split(".")[:8]] if match else []
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9.-]+", "-", name.lower()).strip(".-")[:64].strip(".-")


def slug_from_archive(archive: Path) -> str:
    return slugify(name_without_suffix(archive.name)) or "download"


def host_architecture() -> str:
    host = platform.machine().lower()
    aliases = {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64", "i386": "i686", "i486": "i686", "i586": "i686"}
    return aliases.get(host, host)


def architecture_words(architecture: str) -> str:
    return {
        "x86_64": "regular 64-bit PCs (x86_64, also called amd64 or x64)",
        "i686": "old 32-bit PCs (i686, also called x86)",
        "aarch64": "ARM computers (aarch64, also called arm64)",
        "armv7l": "32-bit ARM boards (armv7, also called armhf)",
        "riscv64": "RISC-V computers (riscv64)",
    }.get(architecture, architecture or "another kind of computer")


# Archive safety checks. Every format goes through these, whatever program reads it.


def normalize_member(name: str) -> str:
    if not name or name.startswith("/") or any(ord(char) < 32 or 127 <= ord(char) <= 159 or char in "\u2028\u2029" for char in name):
        raise SmartTarError(f"Unsafe archive path: {name!r}")
    if len(name.encode("utf-8", errors="surrogateescape")) > 4096:
        raise SmartTarError("Archive path exceeds 4096 bytes.")
    if ".." in name.split("/"):
        raise SmartTarError(f"Parent traversal in archive path: {name!r}")
    path = PurePosixPath(name)
    if len(path.parts) > 128:
        raise SmartTarError("Archive path exceeds 128 components.")
    if str(path) == ".":
        return "."
    if any(part in ("", ".", "..") for part in path.parts):
        raise SmartTarError(f"Unsafe archive path: {name!r}")
    return str(path)


def _link_components(target: str) -> tuple[str, ...]:
    if not target or any(ord(char) < 32 or 127 <= ord(char) <= 159 or char in "\u2028\u2029" for char in target):
        raise SmartTarError(f"Unsafe archive link target: {target!r}")
    if target.startswith("/"):
        raise LinkProblem(f"Unsafe archive link target: {target!r}")
    if len(target.encode("utf-8", errors="surrogateescape")) > 4096:
        raise SmartTarError("Archive link target exceeds 4096 bytes.")
    parts = tuple(part for part in target.split("/") if part != "")
    if len(parts) > 128:
        raise SmartTarError("Archive link target exceeds 128 components.")
    return parts


def check_structure(entries: list[Entry]) -> dict[str, str]:
    items = {entry.path: entry for entry in entries}
    if len(items) != len(entries):
        raise SmartTarError("Duplicate archive paths are not supported.")
    directories = {"."}
    non_directories = sum(not entry.directory for entry in entries)
    for entry in entries:
        if normalize_member(entry.path) != entry.path or entry.path == ".":
            raise SmartTarError(f"Unsafe manifest path: {entry.path!r}")
        if entry.link_type not in ("", "symlink", "hardlink") or (entry.link_type and entry.directory):
            raise SmartTarError(f"Invalid archive link type: {entry.path}")
        if entry.directory:
            directories.add(entry.path)
        parent = PurePosixPath(entry.path).parent
        while str(parent) != ".":
            other = items.get(str(parent))
            if other is not None and other.link_type:
                raise SmartTarError(f"Archive member has a link parent: {parent}")
            if other is not None and not other.directory:
                raise SmartTarError(f"File is used as a directory: {parent}")
            directories.add(str(parent))
            parent = parent.parent
        if len(directories) + non_directories > MAX_ENTRIES + 1:
            raise SmartTarError("Archive manifest exceeds the filesystem entry limit.")

    resolved_links: dict[str, str] = {}
    resolved_hops: dict[str, int] = {}

    def resolve(parts: tuple[str, ...], active: tuple[str, ...] = ()) -> tuple[str, int]:
        current: list[str] = []
        hops = 0
        for index, part in enumerate(parts):
            if part in ("", "."):
                continue
            if part == "..":
                if not current:
                    raise LinkProblem("Archive link target escapes the extraction directory.")
                current.pop()
                continue
            candidate = "/".join((*current, part))
            node = items.get(candidate)
            if node is None and candidate not in directories:
                raise LinkProblem(f"Dangling archive link target: {candidate}")
            if node is not None and node.link_type:
                if candidate in active:
                    raise LinkProblem(f"Cyclic archive link target: {candidate}")
                if len(active) >= 40:
                    raise LinkProblem("Archive link chain exceeds 40 resolutions.")
                if candidate not in resolved_links:
                    base = tuple(current) if node.link_type == "symlink" else ()
                    destination, target_hops = resolve(base + _link_components(node.link_target), active + (candidate,))
                    if node.link_type == "hardlink" and destination in directories:
                        raise SmartTarError(f"Hardlink target is not a regular file: {candidate}")
                    if node.link_target.endswith("/") and destination not in directories:
                        raise LinkProblem(f"Archive link traverses a non-directory: {candidate}")
                    resolved_links[candidate] = destination
                    resolved_hops[candidate] = target_hops + 1
                hops += resolved_hops[candidate]
                if hops > 40:
                    raise LinkProblem("Archive link chain exceeds 40 resolutions.")
                destination = resolved_links[candidate]
                current = [] if destination == "." else destination.split("/")
            else:
                current.append(part)
            if index < len(parts) - 1 and ("/".join(current) or ".") not in directories:
                raise LinkProblem(f"Archive link traverses a non-directory: {candidate}")
        return "/".join(current) or ".", hops

    for entry in entries:
        if entry.link_type:
            resolve(tuple(PurePosixPath(entry.path).parts))

    children: dict[str, set[str]] = {}
    for directory in directories:
        if directory != ".":
            parent = str(PurePosixPath(directory).parent)
            children.setdefault(parent, set()).add(directory)
    for entry in entries:
        target = resolved_links.get(entry.path)
        if entry.link_type == "symlink" and target in directories:
            parent = str(PurePosixPath(entry.path).parent)
            children.setdefault(parent, set()).add(target)
    states: dict[str, int] = {}
    for directory in directories:
        if states.get(directory):
            continue
        states[directory] = 1
        stack = [(directory, iter(children.get(directory, ())))]
        while stack:
            node, pending = stack[-1]
            child = next(pending, None)
            if child is None:
                states[node] = 2
                stack.pop()
            elif states.get(child) == 1:
                raise LinkProblem("Archive directory links create a traversal cycle.")
            elif not states.get(child):
                states[child] = 1
                stack.append((child, iter(children.get(child, ()))))
    return resolved_links


def usable_links(entries: list[Entry], package: bool) -> dict[str, str]:
    """Translate the links in a download so they work inside one folder.

    Packages are written for the whole system, so links such as /opt/App/app are normal in them.
    Other archives sometimes keep links from the computer they were made on. Each link is pointed
    at the same file inside the download. A link that has no such file is marked with an empty
    target and is never created.
    """
    items = {entry.path: entry for entry in entries}
    top = "" if package else _common_folder(entries)
    folders = {"."}
    for entry in entries:
        path = PurePosixPath(entry.path)
        folders.update(str(parent) for parent in path.parents)
        if entry.directory:
            folders.add(entry.path)
    targets = {}
    for entry in entries:
        if entry.link_type and (package or entry.link_type == "symlink"):
            target = entry.link_target
            here = posixpath.dirname(entry.path) if entry.link_type == "symlink" else ""
            if target.startswith("/"):
                target = posixpath.normpath(target).lstrip("/") or "."
                if top and f"/{top}/" in f"/{target}":
                    target = f"{top}/" + f"/{target}".split(f"/{top}/", 1)[1]  # The folder where the developer packed the app.
                target = posixpath.relpath(target, here or ".")
            targets[entry.path] = target
    steps = 0

    def follow(path: str, hops: int = 0) -> str | None:
        nonlocal steps
        current: list[str] = []
        for part in path.split("/"):
            steps += 1
            if steps > MAX_LINK_STEPS:
                raise SmartTarError("Archive link chain exceeds 40 resolutions.")
            if part in ("", "."):
                continue
            if part == "..":
                if not current:
                    return None
                current.pop()
                continue
            candidate = "/".join((*current, part))
            if candidate in targets:
                if hops >= 40 or not targets[candidate]:
                    return None
                base = posixpath.dirname(candidate) if items[candidate].link_type == "symlink" else ""
                found = follow(posixpath.join(base, targets[candidate]), hops + 1)
                if found is None:
                    return None
                current = [] if found == "." else found.split("/")
            elif candidate in items or candidate in folders:
                current.append(part)
            else:
                return None
        return "/".join(current) or "."

    for path in list(targets):
        found = follow(path)
        above = found is not None and (found == "." or path.startswith(found + "/"))
        if found is None or above or (items[path].link_type == "hardlink" and found in folders):
            targets[path] = ""
    # Dropping one link can leave another without a target, so check again until nothing changes.
    while True:
        broken = [path for path, target in targets.items() if target and follow(path) is None]
        if not broken:
            return targets
        for path in broken:
            targets[path] = ""


def effective_entries(info: Inspection) -> list[Entry]:
    """The files that will really be written, after translating the links."""
    if not info.links:
        return list(info.entries)
    result = []
    for entry in info.entries:
        if entry.path in info.links:
            if not info.links[entry.path]:
                continue
            entry = dataclasses.replace(entry, link_target=info.links[entry.path])
        result.append(entry)
    return result


class _GuardedTarInfo(tarfile.TarInfo):
    def _proc_member(self, archive):
        archive._smarttar_headers = getattr(archive, "_smarttar_headers", 0) + 1
        if archive._smarttar_headers > MAX_ENTRIES * 3 + 16:
            raise SmartTarError("Archive contains too many tar headers.")
        metadata_types = {
            tarfile.XHDTYPE, tarfile.XGLTYPE, tarfile.SOLARIS_XHDTYPE,
            tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK,
        }
        if self.type in metadata_types:
            if not 0 <= self.size <= MAX_METADATA_BYTES:
                raise SmartTarError("Archive metadata header exceeds the 1 MiB limit.")
            archive._smarttar_metadata = getattr(archive, "_smarttar_metadata", 0) + self.size
            if archive._smarttar_metadata > MAX_TOTAL_METADATA_BYTES:
                raise SmartTarError("Archive metadata exceeds the 16 MiB total limit.")
            depth = getattr(archive, "_smarttar_extension_depth", 0) + 1
            if depth > 16:
                raise SmartTarError("Archive metadata headers are nested too deeply.")
            archive._smarttar_extension_depth = depth
            try:
                return super()._proc_member(archive)
            finally:
                archive._smarttar_extension_depth -= 1
        if self.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE):
            raise SmartTarError(f"Unsupported sparse or special archive member: {self.name!r}")
        if not 0 <= self.size <= MAX_FILE_BYTES:
            raise SmartTarError("Archive member exceeds the 8 GiB file limit.")
        return super()._proc_member(archive)

    def _proc_gnusparse_00(self, *args, **kwargs):
        raise SmartTarError("Sparse archive members are not supported.")

    def _proc_gnusparse_01(self, *args, **kwargs):
        raise SmartTarError("Sparse archive members are not supported.")

    def _proc_gnusparse_10(self, *args, **kwargs):
        raise SmartTarError("Sparse archive members are not supported.")


def _validated_entry(member: tarfile.TarInfo, seen: set[str], total_bytes: int, package: bool = False) -> tuple[Entry | None, int]:
    name = normalize_member(member.name)
    if name == "." and member.isdir():
        return None, total_bytes
    if name == ".":
        raise SmartTarError("An archive file cannot replace its extraction directory.")
    if name in seen:
        if member.isdir() and name + "/" in seen:
            return None, total_bytes  # Some tools list the same folder twice, which changes nothing.
        raise SmartTarError(f"Duplicate archive path: {name}")
    seen.update((name, name + "/") if member.isdir() else (name,))
    if not (member.isfile() or member.isdir() or member.issym() or member.islnk()) or member.issparse():
        raise SmartTarError(f"Unsupported sparse or special archive member: {name}")
    if not 0 <= member.size <= MAX_FILE_BYTES:
        raise SmartTarError("Archive member exceeds the 8 GiB file limit.")
    link_type = "symlink" if member.issym() else "hardlink" if member.islnk() else ""
    if (member.isdir() or link_type) and member.size:
        raise SmartTarError(f"Directory or link member contains unexpected payload: {name}")
    if link_type:
        # Links may point at absolute system paths. Those are translated or left out before anything is written.
        absolute = member.linkname.startswith("/") and (package or link_type == "symlink")
        _link_components((member.linkname.lstrip("/") or ".") if absolute else member.linkname)
    total_bytes += member.size
    if total_bytes > MAX_EXPANDED_BYTES:
        raise SmartTarError("Archive exceeds the 16 GiB expanded size limit.")
    return Entry(name, member.size, bool(member.mode & 0o111), member.isdir(), link_type, member.linkname if link_type else ""), total_bytes


# Reading downloads. The contents decide the format, because file names can be wrong.


def _file_fingerprint(details: os.stat_result) -> tuple[int, ...]:
    return (details.st_dev, details.st_ino, details.st_size, details.st_mtime_ns, details.st_ctime_ns)


class _HashingReader:
    def __init__(self, source, progress=None, total=0):
        self.source = source
        self.size = 0
        self.digest = hashlib.sha256()
        self.progress = progress
        self.total = total

    def read(self, size=-1):
        request = min(size if size >= 0 else COPY_CHUNK_BYTES, MAX_ARCHIVE_BYTES - self.size + 1)
        data = self.source.read(request)
        self.size += len(data)
        if self.size > MAX_ARCHIVE_BYTES:
            raise SmartTarError("Archive exceeds the 8 GiB compressed size limit.")
        self.digest.update(data)
        if self.progress is not None:
            self.progress(self.size, self.total)
        return data

    def verify(self, info: Inspection) -> None:
        if self.digest.hexdigest() != info.archive_sha256:
            raise SmartTarError("Archive contents changed since inspection. Please open it again.")


class _FileIdentity:
    """Notices changes to formats that are not read from start to end in one go."""

    digest = None

    def __init__(self, raw):
        self.raw = raw
        self.fingerprint = self.at_end = _file_fingerprint(os.fstat(raw.fileno()))

    def finish(self) -> None:
        self.at_end = _file_fingerprint(os.fstat(self.raw.fileno()))

    def verify(self, info: Inspection) -> None:
        if not self.fingerprint == self.at_end == info.fingerprint:
            raise SmartTarError("Archive contents changed since inspection. Please open it again.")


class _ExpandedReader:
    def __init__(self, source):
        self.source = source
        self.size = 0

    def read(self, size=-1):
        limit = MAX_EXPANDED_BYTES + MAX_TAR_OVERHEAD_BYTES
        request = min(size if size >= 0 else COPY_CHUNK_BYTES, limit - self.size + 1)
        data = self.source.read(request)
        self.size += len(data)
        if self.size > limit:
            raise SmartTarError("Decompressed tar stream exceeds its resource limit.")
        return data


class _Section:
    """One part of a larger file, read as if it were a file of its own."""

    def __init__(self, raw, offset: int, size: int):
        self.raw = raw
        self.position = offset
        self.end = offset + size

    def read(self, size=-1):
        remaining = self.end - self.position
        size = remaining if size < 0 else min(size, remaining)
        if size <= 0:
            return b""
        self.raw.seek(self.position)
        data = self.raw.read(size)
        self.position += len(data)
        return data


class _DecompressReader:
    """Unpack bz2, xz and zst data in small steps, including files made of several parts."""

    def __init__(self, source, new_decoder):
        self.source = source
        self.new_decoder = new_decoder
        self.decoder = new_decoder()

    def read(self, size=-1):
        size = COPY_CHUNK_BYTES if size < 0 else size
        while size:
            if self.decoder.eof:
                waiting = (self.decoder.unused_data or self.source.read(COPY_CHUNK_BYTES)).lstrip(b"\0")
                if not waiting:
                    more = self.source.read(COPY_CHUNK_BYTES)
                    if not more:
                        return b""
                    waiting = more.lstrip(b"\0")
                    if not waiting:
                        continue
                self.decoder = self.new_decoder()
                data = self.decoder.decompress(waiting, size)
            elif self.decoder.needs_input:
                waiting = self.source.read(COPY_CHUNK_BYTES)
                if not waiting:
                    raise EOFError("Compressed file ended before its end marker was reached")
                data = self.decoder.decompress(waiting, size)
            else:
                data = self.decoder.decompress(b"", size)
            if data:
                return data
        return b""


class _ProcessReader:
    """Read the output of a system unpacker without a shell and without keeping it all in memory."""

    def __init__(self, arguments: list[str], *, source=None, stdin=None, problem: str):
        self.problem = problem
        self.errors = tempfile.TemporaryFile()
        environment = dict(os.environ, LC_ALL="C.UTF-8")
        self.process = subprocess.Popen(
            arguments, stdin=subprocess.PIPE if source is not None else stdin,
            stdout=subprocess.PIPE, stderr=self.errors, env=environment,
        )
        self.feeder = None
        self.feeding_error = None
        if source is not None:
            self.feeder = threading.Thread(target=self._feed, args=(source,), daemon=True)
            self.feeder.start()

    def _feed(self, source) -> None:
        try:
            while data := source.read(COPY_CHUNK_BYTES):
                self.process.stdin.write(data)
        except BrokenPipeError:
            pass
        except Exception as exc:
            self.feeding_error = exc
        finally:
            try:
                self.process.stdin.close()
            except OSError:
                pass

    def read(self, size=-1):
        data = self.process.stdout.read(COPY_CHUNK_BYTES if size < 0 else size)
        if not data and size:
            self.finish()
        return data

    def finish(self) -> None:
        if self.feeder is not None:
            self.feeder.join()
        if self.feeding_error is not None:
            raise self.feeding_error
        if self.process.wait() != 0:
            self.errors.seek(0)
            detail = self.errors.read(2000).decode("utf-8", errors="replace").strip()
            if re.search(r"(?i)encrypt|passphrase|password", detail):
                raise PasswordNeeded()
            raise SmartTarError(self.problem + (f" {detail}" if detail else ""))

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.kill()
        self.process.stdout.close()
        self.process.wait()
        if self.feeder is not None:
            self.feeder.join(timeout=5)
        self.errors.close()


@contextmanager
def _decompressed(container: str, source):
    """Yield a reader for the data inside gz, bz2, xz, zst or no compression at all."""
    if container == "gzip":
        with gzip.GzipFile(fileobj=source, mode="rb") as plain:
            yield plain
    elif container == "bzip2":
        yield _DecompressReader(source, bz2.BZ2Decompressor)
    elif container in ("xz", "lzma"):
        yield _DecompressReader(source, lambda: lzma.LZMADecompressor(memlimit=MAX_DECODER_MEMORY))
    elif container == "zstd" and zstd is not None:
        options = {zstd.DecompressionParameter.window_log_max: 30}
        yield _DecompressReader(source, lambda: zstd.ZstdDecompressor(options=options))
    elif container == "zstd":
        if shutil.which("zstd") is None:
            raise SmartTarError("This download needs the zstd program, which is not installed.", "Install the zstd package and try again.")
        reader = _ProcessReader(["zstd", "-dcq", "--long=30"], source=source, problem="Cannot read archive: zstd stopped.")
        try:
            yield reader
        finally:
            reader.close()
    else:
        yield source


DECODE_ERRORS = tuple(error for error in (
    tarfile.TarError, EOFError, zlib.error, lzma.LZMAError, zipfile.BadZipFile, NotImplementedError, RecursionError, struct.error,
    getattr(zstd, "ZstdError", None),
) if error is not None)


def container_of(raw, name: str = "") -> str:
    """Recognize a file from its first bytes."""
    raw.seek(0)
    head = raw.read(1024)
    for start, container in (
        (b"\x1f\x8b", "gzip"), (b"BZh", "bzip2"), (b"\xfd7zXZ\0", "xz"), (b"\x28\xb5\x2f\xfd", "zstd"),
        (b"PK\x03\x04", "zip"), (b"PK\x05\x06", "zip"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"Rar!\x1a\x07", "rar"),
        (b"!<arch>\ndebian-binary", "deb"), (b"\xed\xab\xee\xdb", "rpm"), (b"\x7fELF", "elf"), (b"#!", "script"),
        (b"MZ", "windows"), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "msi"), (b"xar!", "mac"), (b"hsqs", "snap"),
        (b"LZIP", "other-archive"), (b"\x04\x22\x4d\x18", "other-archive"), (b"\x1f\x9d", "other-archive"), (b"MSCF", "other-archive"),
        (b"[Flatpak Ref]", "flatpakref"), (b"[Flatpak Repo]", "flatpakrepo"), (b"flatpak\0", "flatpak"),
    ):
        if head.startswith(start):
            return container
    if not head:
        return "empty"
    if head[257:262] == b"ustar" or _tar_header(head[:512]):
        return "tar"
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n")[:200].lower()
    if text.startswith((b"<!doctype html", b"<html", b"<head", b"<?xml")) and b"svg" not in text:
        return "web-page"
    lowered = name.lower()
    if lowered.endswith((".tar.lzma", ".tlz", ".lzma")) and head[:1] == b"\x5d":
        return "lzma"
    details = os.fstat(raw.fileno())
    if details.st_size > 512:
        raw.seek(details.st_size - 512)
        if raw.read(4) == b"koly":
            return "mac"
    if details.st_size > 32774:
        raw.seek(32769)
        if raw.read(5) == b"CD001":
            return "disc-image"
    if lowered.endswith(TAR_SUFFIXES):
        return "tar"
    if lowered.endswith(EXTRA_FILE_SUFFIXES):
        return "extra-file"
    return "torrent" if lowered.endswith(".torrent") else "unknown"


def _tar_header(block: bytes) -> bool:
    if len(block) != 512 or not block.strip(b"\0"):
        return False
    try:
        tarfile.TarInfo.frombuf(block, "utf-8", "surrogateescape")
        return True
    except tarfile.TarError:
        return False


COMPRESSED = ("gzip", "bzip2", "xz", "lzma", "zstd")


def _holds_tar(raw, container: str, name: str) -> bool:
    """Tell app.tar.gz from a single compressed file such as app.gz."""
    if name.lower().endswith(TAR_SUFFIXES):
        return True
    raw.seek(0)
    block = b""
    try:
        with _decompressed(container, _Section(raw, 0, 4 * COPY_CHUNK_BYTES)) as plain:
            while len(block) < 512 and (data := plain.read(512 - len(block))):
                block += data
    except (OSError, SmartTarError, *DECODE_ERRORS):
        pass
    return block[257:262] == b"ustar" or _tar_header(block)


class _MadeUpMember(tarfile.TarInfo):
    """A tar style description for a file that comes from another format."""

    source = None


class _ZipMembers:
    def __init__(self, raw):
        self._check_directory(raw)
        self.archive = zipfile.ZipFile(raw)
        if len(self.archive.infolist()) > MAX_ENTRIES:
            raise SmartTarError("Archive exceeds the 100,000 entry limit.")
        if any(item.flag_bits & 1 for item in self.archive.infolist()):
            raise PasswordNeeded()

    @staticmethod
    def _check_directory(raw) -> None:
        """Refuse an oversized file list before Python loads all of it."""
        size = raw.seek(0, os.SEEK_END)
        raw.seek(max(0, size - 65557))
        tail = raw.read(65557)
        at = tail.rfind(b"PK\x05\x06")
        listed = struct.unpack_from("<I", tail, at + 12)[0] if 0 <= at <= len(tail) - 22 else 0
        if listed == 0xFFFFFFFF and at >= 20 and tail[at - 20:at - 16] == b"PK\x06\x07":
            raw.seek(min(struct.unpack_from("<Q", tail, at - 12)[0], size))
            record = raw.read(56)
            listed = struct.unpack_from("<Q", record, 40)[0] if len(record) == 56 else 0
        if listed > MAX_ZIP_DIRECTORY_BYTES:
            raise SmartTarError("Archive exceeds the 100,000 entry limit.")

    def __iter__(self):
        for item in self.archive.infolist():
            name = item.filename
            if item.create_system == 0 and "/" not in name:
                name = name.replace("\\", "/")
            member = _MadeUpMember(name)
            member.source = item
            mode = item.external_attr >> 16
            member.mode = mode & 0o777
            if stat.S_ISLNK(mode) and not item.is_dir():
                with self.archive.open(item) as stream:
                    member.linkname = stream.read(4097).decode("utf-8", errors="surrogateescape")
                member.type = tarfile.SYMTYPE
            elif item.is_dir() or name.endswith("/"):
                member.type = tarfile.DIRTYPE
            elif stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                raise SmartTarError(f"Unsupported sparse or special archive member: {name!r}")
            else:
                member.size = item.file_size
            yield member

    def extractfile(self, member):
        return self.archive.open(member.source)


class _OneFile:
    """A single compressed file such as program.gz, shown as an archive with one file in it."""

    def __init__(self, raw, container: str, name: str, progress=None):
        self.raw = raw
        self.container = container
        self.name = name
        self.progress = progress

    def __iter__(self):
        size = 0
        with self._open() as plain:
            while data := plain.read(COPY_CHUNK_BYTES):
                size += len(data)
                if size > MAX_FILE_BYTES:
                    raise SmartTarError("Archive member exceeds the 8 GiB file limit.")
        member = _MadeUpMember(self.name)
        member.mode = 0o644
        member.size = size
        yield member

    @contextmanager
    def _open(self):
        self.raw.seek(0)
        total = os.fstat(self.raw.fileno()).st_size
        with _decompressed(self.container, _HashingReader(self.raw, self.progress, total)) as plain:
            yield plain

    def extractfile(self, member):
        return self._open()


def _deb_parts(raw) -> dict[str, tuple[int, int]]:
    """Find the parts of a DEB package. It is a small ar archive."""
    size = os.fstat(raw.fileno()).st_size
    position = 8
    parts = {}
    while position + 60 <= size and len(parts) < 16:
        raw.seek(position)
        header = raw.read(60)
        if header[58:60] != b"`\n" or not header[48:58].strip().isdigit():
            raise SmartTarError("Cannot read archive: the DEB package is damaged.")
        length = int(header[48:58])
        if position + 60 + length > size:
            raise SmartTarError("Cannot read archive: the DEB package is incomplete.")
        parts[header[:16].decode("ascii", errors="replace").strip().rstrip("/")] = (position + 60, length)
        position += 60 + length + length % 2
    return parts


def _deb_part(raw, prefix: str) -> tuple[str, _Section]:
    compression = {"": "tar", ".gz": "gzip", ".xz": "xz", ".bz2": "bzip2", ".zst": "zstd", ".lzma": "lzma"}
    for name, (offset, size) in _deb_parts(raw).items():
        if name.startswith(prefix + ".tar") and name[len(prefix) + 4:] in compression:
            return compression[name[len(prefix) + 4:]], _Section(raw, offset, size)
    raise SmartTarError(f"Cannot read archive: the DEB package has no {prefix} part.")


class _RpmHeader:
    """The list of values at the start of an RPM package, such as its name and its files."""

    def __init__(self, raw):
        position = 96
        for part in ("signature", "package"):
            raw.seek(position)
            lead = raw.read(16)
            if len(lead) != 16 or lead[:3] != b"\x8e\xad\xe8":
                raise SmartTarError("Cannot read archive: the RPM package is damaged.")
            count, size = struct.unpack(">II", lead[8:16])
            if count > 65536 or size > 64 * 1024 * 1024:
                raise SmartTarError("Archive metadata exceeds the 16 MiB total limit.")
            index, self.store = raw.read(16 * count), raw.read(size)
            if len(index) != 16 * count or len(self.store) != size:
                raise SmartTarError("Cannot read archive: the RPM package is incomplete.")
            position += 16 + 16 * count + size
            position += -position % 8 if part == "signature" else 0
        self.payload = position
        self.places = {tag: (kind, offset, count) for tag, kind, offset, count in struct.iter_unpack(">4I", index)}

    def _place(self, tag: int, kinds: tuple[int, ...]) -> tuple[int, int, int]:
        kind, offset, count = self.places.get(tag, (0, 0, 0))
        if count > MAX_ENTRIES:
            raise SmartTarError("Archive exceeds the 100,000 entry limit.")
        return (kind, offset, count) if kind in kinds else (0, 0, 0)

    def texts(self, tag: int, errors: str = "surrogateescape") -> list[str]:
        _, offset, count = self._place(tag, (6, 8, 9))
        return [value.decode("utf-8", errors=errors) for value in self.store[offset:].split(b"\0", count)[:count]] if count else []

    def text(self, tag: int) -> str:
        return next(iter(self.texts(tag, "replace")), "")

    def numbers(self, tag: int) -> list[int]:
        kind, offset, count = self._place(tag, (3, 4, 5))
        return list(struct.unpack_from(f">{count}{'HIQ'[kind - 3]}", self.store, offset)) if count else []


class _RpmMembers:
    """The files in an RPM package that was made with RPM 6.

    The compressed part of these packages only has the contents of the files. Their names, sizes and
    links are in the header at the start, and bsdtar does not put the two together.
    """

    def __init__(self, header: _RpmHeader, plain):
        self.source = _ExpandedReader(plain)
        self.position = self.left = 0
        names, folders, places = header.texts(1117), header.texts(1118), header.numbers(1116)
        self.modes, self.sizes = header.numbers(1030), header.numbers(5008)
        self.targets, flags = header.texts(1036) or [""] * len(names), header.numbers(1037) or [0] * len(names)
        inodes = list(zip(header.numbers(1095), header.numbers(1096))) or [(0, 0)] * len(names)
        lists = (places, self.modes, self.sizes, self.targets, flags, inodes)
        if any(len(values) != len(names) for values in lists) or any(place >= len(folders) for place in places):
            raise SmartTarError("Cannot read archive: the RPM package is damaged.")
        self.names = [(folders[place] + name).lstrip("/") for place, name in zip(places, names)]
        # Names with the same inode belong to one file, and its contents follow the last of them.
        # A package can also announce files that it does not hold. Those have the flag 64.
        shared = [inode[1] > 0 and stat.S_ISREG(mode) and not flag & 64 for inode, mode, flag in zip(inodes, self.modes, flags)]
        last = {inode: number for number, inode in enumerate(inodes) if shared[number]}
        self.holder = [last[inode] if shared[number] else number for number, inode in enumerate(inodes)]

    def _take(self, size: int) -> bytes:
        parts, missing = [], size
        while missing:
            parts.append(self.source.read(min(missing, COPY_CHUNK_BYTES)))
            if not parts[-1]:
                raise EOFError("the RPM package is incomplete.")
            missing -= len(parts[-1])
        self.position += size
        return b"".join(parts)

    def read(self, size=-1) -> bytes:
        """Read on in the contents of the current file."""
        data = self._take(self.left if size < 0 else min(size, self.left))
        self.left -= len(data)
        return data

    def __iter__(self):
        while True:
            while self.left:
                self.read(COPY_CHUNK_BYTES)
            self._take(-self.position % 4)
            start = self._take(14)
            if start.startswith(b"070701"):
                break  # The end of the list looks like an entry of a normal cpio archive.
            number = int(start[6:], 16) if re.fullmatch(rb"07070X[0-9A-Fa-f]{8}", start) else len(self.names)
            if number >= len(self.names):
                raise SmartTarError("Cannot read archive: the RPM package is damaged.")
            self._take(-self.position % 4)
            member = _MadeUpMember(self.names[number])
            mode = self.modes[number]
            member.mode = mode & 0o777
            if stat.S_ISLNK(mode):
                member.type, member.linkname = tarfile.SYMTYPE, self.targets[number]
                self.left = len(member.linkname.encode("utf-8", errors="surrogateescape"))
            elif stat.S_ISDIR(mode):
                member.type = tarfile.DIRTYPE
            elif not stat.S_ISREG(mode):
                raise SmartTarError(f"Unsupported sparse or special archive member: {member.name!r}")
            elif self.holder[number] != number:
                member.type, member.linkname = tarfile.LNKTYPE, self.names[self.holder[number]]
            else:
                member.size = self.left = self.sizes[number]
            yield member
        while self.source.read(COPY_CHUNK_BYTES):
            pass

    def extractfile(self, member):
        return nullcontext(self)


@contextmanager
def _tar_members(source, *, drain: bool = True):
    expanded = _ExpandedReader(source)
    with tarfile.open(fileobj=expanded, mode="r|", tarinfo=_GuardedTarInfo, bufsize=64 * 1024) as archive:
        yield archive
    while drain and expanded.read(COPY_CHUNK_BYTES):
        pass


@contextmanager
def _open_regular(path: Path):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as raw:
        details = os.fstat(raw.fileno())
        if not stat.S_ISREG(details.st_mode):
            raise SmartTarError("The archive must be a regular file.")
        if details.st_size > MAX_ARCHIVE_BYTES:
            raise SmartTarError("Archive exceeds the 8 GiB compressed size limit.")
        yield raw, details


@contextmanager
def _open_archive(path: Path, progress=None):
    """Yield the files in an archive, a way to notice changes, and the kind of archive."""
    with _open_regular(path) as (raw, details):
        container = container_of(raw, path.name)
        identity = _FileIdentity(raw)
        if container in COMPRESSED and not _holds_tar(raw, container, path.name):
            yield _OneFile(raw, container, name_without_suffix(path.name), progress), identity, "single-file"
            identity.finish()
            return
        raw.seek(0)
        if container in (*COMPRESSED, "tar"):
            hashed = _HashingReader(raw, progress, details.st_size)
            with _decompressed(container, hashed) as plain, _tar_members(plain) as archive:
                yield archive, hashed, container
        elif container == "zip":
            yield _ZipMembers(raw), identity, container
            identity.finish()
        elif container == "deb":
            compression, section = _deb_part(raw, "data")
            watched = _HashingReader(section, progress, details.st_size)
            with _decompressed(compression, watched) as plain, _tar_members(plain) as archive:
                yield archive, identity, container
            identity.finish()
        elif container == "rpm" and (header := _RpmHeader(raw)).numbers(5008):
            section = _Section(raw, header.payload, details.st_size - header.payload)
            watched = _HashingReader(section, progress, details.st_size)
            with _decompressed(header.text(1125), watched) as plain:
                yield _RpmMembers(header, plain), identity, container
            identity.finish()
        elif container in ("rpm", "7z", "rar", "other-archive"):
            if shutil.which("bsdtar") is None:
                raise SmartTarError(
                    "This kind of archive needs the bsdtar program, which is not installed.",
                    "Install the libarchive package, or open the file with your archive app.",
                )
            os.lseek(raw.fileno(), 0, os.SEEK_SET)
            reader = _ProcessReader(["bsdtar", "-cf", "-", "--format=pax", "@-"], stdin=raw, problem="Cannot read archive:")
            try:
                with _tar_members(reader) as archive:
                    yield archive, identity, container
                identity.finish()
            finally:
                reader.close()
        else:
            raise SmartTarError("This file is not an archive that SmartTar can open.")


# Finding the app inside a download


SKIPPED_FOLDERS = {"lib", "lib64", "plugins", "libexec"}
PROGRAM_SUFFIXES = {"", ".x86_64", ".x64", ".x86", ".amd64", ".appimage", ".bin", ".run", ".elf", ".linux", ".sh"}
HELPER_NAME = re.compile(
    r"(?:chrome[-_]sandbox|chromedriver|\w+_shell|createdump|[\w-]*[-_]tunnel|\w*crashpad[-_]?\w*|crash\w*|minidump[-_]?\w*|\w*update[rd]?|uninstall\w*|pingsender|plugin-container|"
    r"glxtest|vaapitest|v4l2test|nmhproxy|default-browser-agent|fsnotifier\w*|restarter|repair|java|javaw|jspawnhelper|jexec|"
    r"python[\d.]*|node|npm|npx|ffmpeg|ffprobe|7z[az]*|unzip|curl|wget|aria2c?|xdg-\w+|\w*sandbox|\w*helper|\w*daemon|"
    r"qtwebengineprocess|esbuild|rg|bwrap|gdb|gdbserver|lldb\S*|clangd?|gcc|ld|make|cmake)",
    re.IGNORECASE,
)
INSTALLER_NAME = re.compile(
    r"(?:un)?inst(?:all)?\w*|setup\w*|(?:pre|post)(?:inst|rm)|configure|bootstrap|autogen|build\w*|make\w*|compile\w*|tests?\w*|"
    r"gradlew|mvnw|update\w*|register\w*|create[-_]desktop\w*|add[-_]\w*|remove[-_]\w*",
    re.IGNORECASE,
)
SOURCE_FILES = {"makefile", "cmakelists.txt", "configure", "meson.build", "pyproject.toml", "package.json", "cargo.toml", "setup.py", "go.mod", "build.gradle", "pom.xml"}
NESTED_SUFFIXES = (".flatpakref", ".deb", ".rpm", ".appimage", ".jar", *TAR_SUFFIXES, ".zip")
PACKAGE_ARCHITECTURES = {
    "amd64": "x86_64", "x86_64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64", "armhf": "armv7l", "armv7hl": "armv7l",
    "armv7h": "armv7l", "i386": "i686", "i686": "i686", "riscv64": "riscv64",
}
JAVA_NAME = re.compile(r"(?i)jdk|jre|corretto|temurin|zulu|graalvm|semeru|liberica|sapmachine")
ELF_MACHINES = {(3, 1): "i686", (62, 2): "x86_64", (40, 1): "armv7l", (183, 2): "aarch64", (243, 2): "riscv64"}
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}


def program_header(header: bytes) -> tuple[str, str] | None:
    """Return the kind of program and its processor type, or None for other files."""
    if header.startswith(b"#!"):
        words = header[2:].split(b"\n")[0].decode("utf-8", errors="replace").split()
        if words and posixpath.basename(words[0]) == "env":
            words = [word for word in words[1:] if not word.startswith("-") and "=" not in word]
        return ("script", posixpath.basename(words[0])) if words else None
    if len(header) < 52 or header[:4] != b"\x7fELF" or header[4] not in (1, 2) or header[5] not in (1, 2) or header[6] != 1:
        return None
    byte_order = "<" if header[5] == 1 else ">"
    expected_size = 52 if header[4] == 1 else 64
    if len(header) < expected_size:
        return None
    elf_type, machine, version = struct.unpack_from(byte_order + "HHI", header, 16)
    header_size = struct.unpack_from(byte_order + "H", header, 40 if header[4] == 1 else 52)[0]
    if elf_type not in (2, 3) or machine == 0 or version != 1 or header_size != expected_size:
        return None
    return "elf", ELF_MACHINES.get((machine, header[4]), f"type {machine}")


def is_installer(path: str) -> bool:
    """Installers are started once. They do not belong in the app menu."""
    name = posixpath.basename(path)
    if name.lower().endswith(".appimage"):
        return False
    return name.lower().endswith((".run", ".bundle")) or re.search(r"(?i)(?<![a-z])(?:un)?install(?:er)?(?![a-z])|(?<![a-z])setup(?![a-z])", name) is not None


def is_library(path: PurePosixPath) -> bool:
    filename = path.name.lower()
    return filename.endswith((".so", ".a", ".o", ".ko", ".dll", ".node")) or ".so." in filename


class _Clues:
    """Collects the small facts that identify an app while an archive is read once from start to end."""

    def __init__(self, package: bool):
        self.package = package
        self.budget = MAX_CLUE_BYTES
        self.programs: dict[str, Program] = {}
        self.unmarked: dict[str, Program] = {}
        self.unusual: dict[str, Program] = {}  # Programs in the main folder with neither a permission nor a usual name
        self.any_marked = False
        self.desktop_files: list[tuple[str, dict[str, str]]] = []
        self.texts: dict[str, bytes] = {}

    def look_at(self, entry: Entry, member, members) -> None:
        path = PurePosixPath(entry.path)
        name = path.name.lower()
        self.any_marked = self.any_marked or entry.executable
        limit = 0
        if name == "product-info.json" and entry.path.count("/") <= 1:
            limit = 4 * 1024 * 1024
        elif name == "build.txt":
            limit = 4096
        elif name.endswith(".desktop"):
            limit = 64 * 1024
        elif name in {"application.ini", ".pkginfo"}:
            limit = 64 * 1024
        elif entry.path.endswith("resources/app/product.json"):
            limit = 1024 * 1024
        elif entry.path == "META-INF/MANIFEST.MF":
            limit = 64 * 1024
        if limit and entry.size <= min(limit, self.budget):
            self.budget -= entry.size
            with members.extractfile(member) as stream:
                contents = stream.read(limit)
            if name.endswith(".desktop"):
                fields = parse_desktop_entry(contents.decode("utf-8", errors="replace"))
                if fields.get("Exec"):
                    self.desktop_files.append((entry.path, fields))
            else:
                self.texts[entry.path] = contents
            return
        plain_name = path.suffix.lower() in PROGRAM_SUFFIXES or re.fullmatch(r"\.\d+\w*", path.suffix) is not None
        if is_library(path) or not (entry.executable or plain_name or entry.path.count("/") <= 1) or entry.size < 4:
            return
        with members.extractfile(member) as stream:
            header = stream.read(64)
            found = program_header(header)
            text = ""
            if found and found[0] == "script" and entry.size <= min(64 * 1024, self.budget):
                self.budget -= entry.size
                text = (header + stream.read(64 * 1024)).decode("utf-8", errors="replace")
        if found is None:
            return
        kind, detail = found
        program = Program(entry.path, kind, detail if kind == "elf" else "", text)
        (self.programs if entry.executable else self.unmarked if plain_name else self.unusual)[entry.path] = program

    def add_second_names(self, entries: list[Entry]) -> None:
        """A hard link is a second name for the same program. Some programs act by the name they are started with."""
        for entry in entries:
            if entry.link_type == "hardlink":
                target = posixpath.normpath(entry.link_target).lstrip("/")
                for programs in (self.programs, self.unmarked):
                    if target in programs:
                        programs[entry.path] = dataclasses.replace(programs[target], path=entry.path)


def parse_desktop_entry(text: str) -> dict[str, str]:
    """Read the main section of a .desktop file. Translations are ignored."""
    fields: dict[str, str] = {}
    section = False
    for line in text.splitlines()[:2000]:
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            section = line == "[Desktop Entry]"
        elif section and "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            if "[" not in key:
                fields.setdefault(key.strip(), value.strip()[:2000])
    return fields


def split_exec(value: str) -> list[str]:
    """Split a .desktop Exec line into its words, following the desktop entry rules."""
    value = value.replace("\\\\", "\0").replace("\\s", " ").replace("\\t", "\t").replace("\\n", "\n").replace("\0", "\\")
    words, current, quoted, started = [], "", False, False
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            index += 1
            current += value[index]
            started = True
        elif char == '"':
            quoted = not quoted
            started = True
        elif char in " \t\n" and not quoted:
            if started or current:
                words.append(current)
            current, started = "", False
        else:
            current += char
        index += 1
    if started or current:
        words.append(current)
    return words


def exec_program(value: str) -> str:
    """The program an Exec line starts, without helpers such as env."""
    for word in split_exec(value):
        if posixpath.basename(word) == "env" or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", word):
            continue
        return word
    return ""


def launch_arguments(value: str) -> tuple[str, ...]:
    """Keep the harmless options from an app's own Exec line, such as %U for opening files."""
    words = split_exec(value)
    program = exec_program(value)
    words = words[words.index(program) + 1:] if program in words else []
    # The desktop fills in %c and %k with a name. Without it, the option in front makes no sense.
    words = [word for word, after in zip(words, [*words[1:], ""]) if not (after in ("%c", "%k") and word.startswith("-"))]
    files = [word for word in words if word in ("%f", "%F", "%u", "%U")][:1]
    options = [word for word in words if not word.startswith("%")]
    if len(options) > 8 or not all(re.fullmatch(r"--|--?[A-Za-z0-9][A-Za-z0-9._-]*(?:=[A-Za-z0-9._:/@,+-]*)?", word) for word in options):
        return tuple(files)  # Anything unusual was written for another place, so only keep the way files are passed.
    return tuple(word for word in dict.fromkeys(words) if word in files or not word.startswith("%") and word != "--no-sandbox")


def _common_folder(entries: list[Entry]) -> str:
    """The single top folder that holds everything, or an empty string."""
    tops = {entry.path.split("/")[0] for entry in entries if not entry.path.startswith("__MACOSX")}
    if len(tops) != 1:
        return ""
    top = tops.pop()
    return top if any(entry.path != top for entry in entries) else ""


def _desktop_programs(clues: _Clues, programs: dict[str, Program], links: dict[str, str], entries: list[Entry]) -> dict[str, dict[str, str]]:
    """Match .desktop files in a download to the programs they start."""
    items = {entry.path: entry for entry in entries}
    by_name: dict[str, list[str]] = {}
    for path in programs:
        by_name.setdefault(posixpath.basename(path), []).append(path)

    def follow(path: str) -> str:
        for _ in range(20):
            entry = items.get(path)
            if entry is None or not entry.link_type:
                return path
            target = links.get(path, entry.link_target)
            if not target:
                return ""
            base = posixpath.dirname(path) if entry.link_type == "symlink" else ""
            path = posixpath.normpath(posixpath.join(base, target))
        return ""

    matches: dict[str, dict[str, str]] = {}
    for _, fields in clues.desktop_files:
        if fields.get("Type", "Application") != "Application" or fields.get("NoDisplay", "").lower() == "true" or fields.get("Hidden", "").lower() == "true":
            continue
        command = exec_program(fields["Exec"])
        base = posixpath.basename(command)
        found = ""
        if clues.package:
            places = [command.lstrip("/")] if command.startswith("/") else [f"{folder}/{base}" for folder in ("usr/bin", "usr/local/bin", "bin", "usr/games")]
            found = next((path for path in map(follow, places) if path in programs), "")
        if not found and base in SHELLS:
            # Tor Browser starts its program through a small shell command.
            named = [name for name in by_name if re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w.-])", fields["Exec"])]
            base = max(named, key=len, default="")
        if not found and base:
            linked = [follow(path) for path in items if posixpath.basename(path) == base and items[path].link_type == "symlink"]
            options = [path for path in (*by_name.get(base, ()), *linked) if path in programs]
            options = options or [path for path in programs if app_key(posixpath.basename(path)) == app_key(base)]
            found = min(options, key=lambda path: (path.count("/"), path), default="")
        if found:
            matches.setdefault(found, fields)
    return matches


def _script_target(program: Program, programs: dict[str, Program], entries: list[Entry]) -> str | None:
    """Find what a package's start script really runs.

    Returns the script itself when it works from any folder, the program it starts when that is
    clear, or None when the script needs the package to be installed system-wide.
    """
    folders = {posixpath.dirname(entry.path) for entry in entries if not entry.directory}
    text = program.text
    for name, folder in re.findall(r"""(?m)^\s*(?:export\s+|readonly\s+)?([A-Za-z_]\w*)=["']?(/(?:opt|usr)/[\w.+/-]+)["']?\s*$""", text):
        text = re.sub(rf"\$(?:{name}\b|\{{{name}\}})", folder, text)  # APP=/opt/App and later $APP/app
    own = [path for path in re.findall(r"(?<![\w$}/.])/((?:opt|usr)/[\w.+/-]+)", text) if path in programs or path in folders or posixpath.dirname(path) in folders]
    own = [path for path in own if path not in ("usr/bin", "usr/lib", "usr/share") and posixpath.dirname(path) not in ("usr/bin", "bin")]
    if not own:
        return program.path
    if re.search(r"readlink|realpath|dirname|BASH_SOURCE", text) and not any(path in programs for path in own):
        return program.path
    started = [path for path in dict.fromkeys(own) if path in programs and programs[path].kind == "elf"]
    return started[0] if len(started) == 1 else None


def _package_programs(matches: dict[str, dict[str, str]], programs: dict[str, Program], entries: list[Entry]) -> list[str]:
    """Pick the programs of a DEB or RPM package that also work from a person's own folder."""
    result = []
    menu_files = r"usr/(?:local/)?(?:s?bin|games)/|usr/(?:local/)?share/(?:applications|icons|pixmaps|doc|man|info|metainfo|appdata|locale|mime|menu|licenses|lintian|bug|bash-completion|zsh|fish)/"
    single = all(entry.directory or re.match(menu_files, entry.path) for entry in entries)
    for path in matches:
        program = programs[path]
        if program.kind == "script":
            path = _script_target(program, programs, entries) or ""
        folder = posixpath.dirname(path)
        # Apps with a folder of their own can move. Programs in shared system folders cannot.
        if path and re.match(r"(?:opt/|usr/(?:local/)?(?:share|lib|lib64|libexec)/[^/]+)", folder + "/"):
            result.append(path)
        elif path and single and programs[path].kind == "elf":
            result.append(path)  # The Minecraft launcher, for example, is one complete program without other parts.
    return list(dict.fromkeys(result))


def _rank_programs(programs: dict[str, Program], matches: dict[str, dict[str, str]], top: str, names: set[str], front: set[str]) -> tuple[list[str], list[int]]:
    """Put the most likely app first and return the scores, so close calls can be left to the person."""
    keys = {app_key(name) for name in names} - {""}
    host = host_architecture()
    scores = {}
    for path, program in programs.items():
        inner = path[len(top) + 1:] if top and path.startswith(top + "/") else path
        base = posixpath.basename(path)
        stem = app_key(re.sub(r"\.(?:sh|bin|run|x86_64|x64|appimage)$", "", base, flags=re.IGNORECASE))
        guessed = app_key(guess_name(base))
        score = 100 if path in matches else 0
        if stem.removesuffix("launcher") in keys and stem not in keys:
            score += 72  # ZoomLauncher prepares things for zoom, so it is the better start.
        elif stem in keys or guessed in keys:
            score += 60
        elif stem and any(key.startswith(stem) or stem.startswith(key) for key in keys if min(len(key), len(stem)) >= 3):
            score += 40
        depth = inner.count("/")
        score += 30 if depth == 0 else 22 if depth == 1 and inner.startswith("bin/") else -10 * depth
        score += 0 if program.kind == "script" else 4
        score += 20 if path in front else 0
        score -= 40 if program.architecture not in ("", host) else 0  # Ventoy also brings programs for old 32-bit computers.
        # Helpers never win, unless the download is named after them, as with ffmpeg or node.
        score -= 80 if HELPER_NAME.fullmatch(re.sub(r"\.\w+$", "", base)) and stem not in keys else 0
        scores[path] = score
    ranked = sorted(scores, key=lambda path: -scores[path])
    return ranked, [scores[path] for path in ranked]


def _start_scripts(clues: _Clues, programs: dict[str, Program], matches: dict[str, dict[str, str]], top: str, names: set[str], entries: list[Entry]) -> dict[str, Program]:
    """Accept a script as an app only with good evidence. Installers and build scripts never count."""
    basenames = {posixpath.basename(entry.path).lower() for entry in entries if entry.path.count("/") <= 1 and not entry.directory}
    keys = {app_key(name) for name in names} - {""}
    accepted = {}
    for path, program in programs.items():
        if program.kind != "script":
            continue
        base = posixpath.basename(path)
        stem = re.sub(r"\.(?:sh|bash|py|pl)$", "", base, flags=re.IGNORECASE)
        inner = path[len(top) + 1:] if top and path.startswith(top + "/") else path
        if INSTALLER_NAME.fullmatch(stem) or HELPER_NAME.fullmatch(stem):
            continue
        if path in matches:
            accepted[path] = program
        elif not basenames.intersection(SOURCE_FILES) and (inner.count("/") == 0 or re.fullmatch(r"bin/[^/]+", inner)):
            if app_key(re.sub(r"(?i)[-_.]?(?:run|start|launch(?:er)?)$|^(?:run|start|launch)[-_.]?", "", stem)) in keys:
                accepted[path] = program
            elif any(other.kind == "elf" and posixpath.basename(other.path) in program.text and app_key(posixpath.basename(other.path)).startswith(app_key(stem)) for other in programs.values()):
                accepted[path] = program  # Unreal games start with MyGame.sh, which runs a program deep inside.
    return accepted


def _front_script(program: str, programs: dict[str, Program], top: str) -> str:
    """Find a script in the main folder that prepares things and then starts a program deeper inside.

    SuperTuxKart, for example, only finds its own libraries when it is started with run_game.sh.
    """
    inner = program.removeprefix(top + "/") if top else program
    if "/" not in inner:
        # DevilutionX has devilutionx.sh next to devilutionx, which sets up the libraries first.
        script = programs.get(program + ".sh")
        return script.path if script is not None and "LD_LIBRARY_PATH" in script.text and inner in script.text else ""
    found = [
        path for path, script in programs.items()
        if script.kind == "script" and posixpath.dirname(path) == top and not is_installer(path) and re.search(rf"(?<![\w-]){re.escape(inner)}(?![\w/.-])", script.text)
    ]
    usual = [path for path in found if re.match(r"(?i)(?:run|start|launch|play)(?![a-z])", posixpath.basename(path))]
    return min(usual or (found if len(found) == 1 else []), key=len, default="")


def _product_info(clues: _Clues) -> tuple[dict[str, dict], set[str]]:
    products: dict[str, dict] = {}
    builds: set[str] = set()
    for path, contents in clues.texts.items():
        if posixpath.basename(path) == "product-info.json":
            try:
                product = json.loads(contents)
            except (ValueError, UnicodeError, RecursionError):
                continue
            if isinstance(product, dict):
                products[path] = product
        elif posixpath.basename(path).lower() == "build.txt" and contents.startswith(b"AI-"):
            builds.add(str(PurePosixPath(path).parent))
    return products, builds


def android_studio_launchers(entries: list[Entry], binaries: list[str], products: dict[str, dict], builds: set[str], scripts: set[str]) -> tuple[bool, tuple[str, ...]]:
    regular = {entry.path for entry in entries if not entry.directory and not entry.link_type}
    products = {
        str(PurePosixPath(path).parent): product
        for path, product in products.items()
        if product.get("productCode") == "AI" and len(PurePosixPath(path).parent.parts) <= 1
    }
    metadata_roots = {
        str(PurePosixPath(path).parent)
        for path in regular
        if PurePosixPath(path).name == "product-info.json" and str(PurePosixPath(path).parent) == "android-studio"
    }
    roots = set(products) or {root for root in builds if PurePosixPath(root).name == "android-studio"} or metadata_roots
    if not roots:
        return False, ()
    if len(roots) != 1:
        return True, ()
    root = roots.pop()

    def joined(relative: str) -> str:
        return str(PurePosixPath(root) / relative)

    if joined("jbr/bin/java") not in regular or not any(path.startswith(joined("lib") + "/") and path.endswith(".jar") for path in regular):
        return True, ()
    allowed = {"bin/studio": binaries, "bin/studio.sh": scripts}
    product = products.get(root)
    if product is None:
        if joined("product-info.json") in regular:
            return True, ()
        for relative, candidates in allowed.items():
            candidate = joined(relative)
            if candidate in candidates:
                return True, (candidate,)
        return True, ()
    launches = product.get("launch", [])
    if not isinstance(launches, list):
        return True, ()
    candidates = []
    for launch in launches:
        if not _launch_fits(launch):
            continue
        relative = launch.get("launcherPath")
        if not isinstance(relative, str) or relative not in allowed:
            continue
        candidate = joined(relative)
        if candidate in regular and candidate in allowed[relative]:
            candidates.append(candidate)
    unique = tuple(dict.fromkeys(candidates))
    return True, unique if len(unique) == 1 else ()


def _launch_fits(launch) -> bool:
    if not isinstance(launch, dict) or launch.get("os") != "Linux":
        return False
    arch = launch.get("arch")
    aliases = {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64"}
    return arch is None or (isinstance(arch, str) and aliases.get(arch.lower(), arch.lower()) == host_architecture())


def _jetbrains_facts(products: dict[str, dict], programs: dict[str, Program]) -> tuple[str, dict[str, str]]:
    """IntelliJ IDEA, PyCharm and their relatives describe their own start file."""
    for path, product in products.items():
        root = PurePosixPath(path).parent
        launches = product.get("launch")
        if len(root.parts) > 1 or not isinstance(launches, list):
            continue
        for launch in launches:
            relative = launch.get("launcherPath") if _launch_fits(launch) else None
            if isinstance(relative, str) and re.fullmatch(r"bin/[A-Za-z0-9_-]+(?:\.sh)?", relative) and str(root / relative) in programs:
                icon = product.get("svgIconPath")
                # Android Studio shows people the version from the name of its settings folder, such as 2026.2.3.
                shown = re.search(r"\d+(?:\.\d+)+$", str(product.get("dataDirectoryName") or "")) if product.get("productCode") == "AI" else None
                return str(root / relative), {
                    "name": plain_text(product.get("name") or "", 60), "version": shown[0] if shown else clean_version(str(product.get("version") or "")),
                    "wm_class": plain_text(launch.get("startupWmClass") or "", 60), "categories": "Development;IDE;",
                    "icon": str(root / icon) if isinstance(icon, str) and ".." not in icon else "",
                }
    return "", {}


FIREFOX_EDITIONS = {
    "firefox-aurora": "Firefox Developer Edition", "firefox-devedition": "Firefox Developer Edition", "firefox-dev": "Firefox Developer Edition",
    "firefox-nightly": "Firefox Nightly", "firefox-beta": "Firefox Beta", "firefox-esr": "Firefox ESR", "zen": "Zen Browser",
}


def _app_facts(clues: _Clues, program: str, entries: list[Entry]) -> dict[str, str]:
    """Read names and versions that some apps store next to their program, and notice web browsers and games."""
    folder = posixpath.dirname(program)
    base = app_key(posixpath.basename(program))
    paths = {entry.path for entry in entries}
    facts = {}
    contents = clues.texts.get(posixpath.join(folder, "application.ini"))
    if contents is not None:
        # Firefox, Thunderbird, Zotero and browsers based on Firefox
        fields = dict(re.findall(r"(?m)^(Name|Version|RemotingName)=(.*)$", contents.decode("utf-8", errors="replace").split("[Gecko]")[0]))
        if app_key(fields.get("Name", "")) == base:
            edition = FIREFOX_EDITIONS.get(fields.get("RemotingName", ""), fields["Name"])
            facts = {"name": plain_text(edition, 60), "version": clean_version(fields.get("Version", "")), "wm_class": plain_text(fields.get("RemotingName", ""), 60)}
    contents = clues.texts.get(posixpath.join(folder, "resources/app/product.json"))
    if contents is not None:
        # Visual Studio Code and editors based on it
        try:
            product = json.loads(contents)
        except (ValueError, UnicodeError, RecursionError):
            product = None
        if isinstance(product, dict) and isinstance(product.get("nameLong"), str):
            facts = {
                "name": plain_text(product["nameLong"], 60), "version": clean_version(str(product.get("version") or "")),
                "wm_class": plain_text(product.get("nameShort") or "", 60), "categories": "Development;IDE;",
                "mime_types": "application/x-code-workspace;inode/directory;", "arguments": "%F",
            }
    if any(posixpath.join(folder, name) in paths for name in ("browser/omni.ja", "product_logo_48.png")):
        facts.update(categories="Network;WebBrowser;", mime_types=WEB_TYPES, arguments="%U")
    elif any(GAME_FILE.search(path) for path in paths):
        facts["categories"] = "Game;"
    return facts


def _other_systems(entries: list[Entry], top: str) -> str:
    """Notice downloads that were made for Windows, a Mac or a phone."""
    names = [entry.path for entry in entries if not entry.directory]
    if any(".app/Contents/MacOS/" in name for name in names) or any(name.lower().endswith((".dmg", ".pkg")) and name.count("/") <= 1 for name in names):
        return "mac"
    if any(re.match(r"Payload/[^/]+\.app/", name) for name in names):
        return "iphone"
    if "AndroidManifest.xml" in names or any(name.lower().endswith((".apk", ".aab")) and name.count("/") <= 1 for name in names):
        return "android"
    inner = [name[len(top) + 1:] if top and name.startswith(top + "/") else name for name in names]
    if "AppxManifest.xml" in names or any(name.lower().endswith((".exe", ".msi")) and name.count("/") <= 1 for name in inner):
        return "windows"
    return ""


def _nested_downloads(entries: list[Entry], top: str) -> tuple[str, ...]:
    """Find an app package that was packed inside another archive."""
    found = []
    for entry in entries:
        inner = entry.path[len(top) + 1:] if top and entry.path.startswith(top + "/") else entry.path
        lowered = inner.lower()
        if entry.directory or entry.link_type or inner.count("/") > 1 or inner.startswith("__MACOSX") or not lowered.endswith(NESTED_SUFFIXES):
            continue
        found.append(entry.path)
    other = {"x86_64": r"arm\w*|aarch64|i[3-6]86|riscv\w*", "aarch64": r"x86(?:_64)?|amd64|x64|i[3-6]86|riscv\w*"}.get(host_architecture(), "$^")
    fitting = [path for path in found if not re.search(rf"(?i)(?<![a-z])(?:{other})(?![a-z])", posixpath.basename(path))] or found
    for suffix in NESTED_SUFFIXES:
        matching = tuple(path for path in fitting if path.lower().endswith(suffix))
        if matching:
            return matching if suffix not in (*TAR_SUFFIXES, ".zip", ".jar") or len(entries) <= 12 else ()
    return ()


def inspect_archive(archive: Path, progress=None) -> Inspection:
    archive = archive.expanduser().resolve(strict=True)
    if not archive.is_file():
        raise SmartTarError("Select a downloaded file, not a folder.")

    entries: list[Entry] = []
    seen: set[str] = set()
    total_bytes = 0
    try:
        with _open_archive(archive, progress) as (members, identity, container):
            package = container in ("deb", "rpm")
            clues = _Clues(package)
            for index, member in enumerate(members):
                if index >= MAX_ENTRIES:
                    raise SmartTarError("Archive exceeds the 100,000 entry limit.")
                entry, total_bytes = _validated_entry(member, seen, total_bytes, package)
                if entry is None:
                    continue
                entries.append(entry)
                if member.isfile():
                    clues.look_at(entry, member, members)
            clues.add_second_names(entries)
            facts = _package_facts(archive, container, clues)
    except (OSError, *DECODE_ERRORS) as exc:
        raise SmartTarError(f"Cannot read archive: {exc}") from exc

    if not entries:
        raise SmartTarError("Archive contains no installable or extractable files.")
    info = Inspection(
        archive, tuple(entries), "files", (), total_bytes, identity.digest.hexdigest() if identity.digest else "",
        container=container, fingerprint=getattr(identity, "fingerprint", ()), links=usable_links(entries, True) if package else {},
        desktop_files=tuple(clues.desktop_files), facts=facts,
    )
    try:
        leads_to = check_structure(effective_entries(info))
    except LinkProblem:
        if package:
            raise
        # Links that lead nowhere or out of the download are left out. The app itself does not need them.
        info = dataclasses.replace(info, links=usable_links(entries, False))
        leads_to = check_structure(effective_entries(info))
    return dataclasses.replace(info, **_classify(info, clues, leads_to))


def _package_facts(archive: Path, container: str, clues: _Clues) -> dict[str, str]:
    if container == "deb":
        return deb_facts(archive)
    if container == "rpm":
        return rpm_facts(archive)
    text = clues.texts.get(".PKGINFO")
    if text is None:
        return {}
    fields = dict(re.findall(r"(?m)^(pkgname|pkgver|pkgdesc|arch) = (.*)$", text.decode("utf-8", errors="replace")))
    return {
        "package": plain_text(fields.get("pkgname", ""), 60), "name": guess_name(fields.get("pkgname", "") or archive.name),
        "version": plain_text(fields.get("pkgver", ""), 30), "comment": plain_text(fields.get("pkgdesc", ""), 120), "arch": fields.get("arch", ""),
    }


def _forgotten_programs(clues: _Clues, top: str, runnable: set[str]) -> dict[str, Program]:
    """Find a start file that its developer forgot to mark as a program. The menu file names it."""
    wanted = {posixpath.basename(exec_program(fields["Exec"])) for path, fields in clues.desktop_files if path.count("/") <= (1 if top else 0)}
    return {
        path: program for path, program in (*clues.unmarked.items(), *clues.unusual.items())
        if posixpath.basename(path) in wanted and posixpath.dirname(path) == top and (program.kind == "script" or program.architecture in runnable) and not is_installer(path)
    }


def _classify(info: Inspection, clues: _Clues, leads_to: dict[str, str]) -> dict:
    """Decide what a download is and which program starts the app."""
    entries = list(info.entries)
    names = {entry.path.lower() for entry in entries if not entry.directory}
    basenames = {PurePosixPath(name).name for name in names}
    top = _common_folder(entries)
    filename = info.archive.name.lower()
    programs = dict(clues.programs)
    raised: frozenset = frozenset()
    if not clues.any_marked:
        # Archives made on Windows forget which files are programs, so look at the contents instead.
        programs = dict(clues.unmarked)
        raised = frozenset(programs)
    host = host_architecture()
    runnable = {host, "i686"} if host == "x86_64" else {host}
    fitting = {path: program for path, program in programs.items() if program.kind == "script" or program.architecture in runnable}
    foreign = {program.architecture for program in programs.values() if program.kind == "elf"} - runnable

    if ".pkginfo" in names and (filename.endswith((".pkg.tar.gz", ".pkg.tar.xz", ".pkg.tar.zst", ".pkg.tar", ".pacman")) or ".mtree" in names):
        return {"kind": "arch-package"}
    if info.container in ("deb", "rpm"):
        made_for = PACKAGE_ARCHITECTURES.get(info.facts.get("arch", ""), "")
        if made_for and made_for not in runnable:
            return {"kind": "other-computer", "architecture": made_for}
        matches = _desktop_programs(clues, fitting, info.links, entries)
        chosen = _package_programs(matches, fitting, entries)
        system = any(re.search(r"(?:^|/)systemd/system/[^/]+\.(?:service|socket)$|(?:^|/)udev/rules\.d/|^usr/src/|^lib/modules/|^etc/init\.d/", entry.path) for entry in entries)
        facts = dict(info.facts, system="yes" if system else "")
        return {"kind": info.container, "binaries": tuple(chosen), "facts": facts, "architecture": next(iter(foreign), "") if not chosen else ""}
    if info.container == "zip" and "androidmanifest.xml" in names:
        return {"kind": "android"}
    if info.container == "zip" and "META-INF/MANIFEST.MF" in clues.texts and (filename.endswith(".jar") or not clues.any_marked):
        return {"kind": "java"}
    if "pkgbuild" in basenames:
        return {"kind": "pkgbuild"}
    if posixpath.join(top, "bin/java") in programs and JAVA_NAME.search(f"{info.archive.name} {top}"):
        return {"kind": "java-itself"}
    if "compatibilitytool.vdf" in basenames:
        return {"kind": "steam-tool"}

    if clues.any_marked:
        forgotten = _forgotten_programs(clues, top, runnable)
        fitting.update(forgotten)
        raised = frozenset(forgotten)
    installers = [path for path, program in fitting.items() if is_installer(path) and path.count("/") <= 2]
    elf = {
        path: program for path, program in fitting.items()
        if program.kind == "elf" and path not in installers and not any(part.lower() in SKIPPED_FOLDERS for part in PurePosixPath(path).parts[:-1])
    }
    products, builds = _product_info(clues)
    shell_starts = {
        path for path, program in programs.items()
        if PurePosixPath(path).parts[-2:] == ("bin", "studio.sh")
        and program.text.split("\n", 1)[0] in {"#!/bin/sh", "#!/bin/bash", "#!/usr/bin/env sh", "#!/usr/bin/env bash"}
    }
    studio, studio_launchers = android_studio_launchers(entries, list(elf), products, builds, shell_starts)
    chosen, facts = _jetbrains_facts(products, fitting)
    if studio:
        return {"kind": "android-studio", "binaries": tuple(studio_launchers), "facts": facts if chosen in studio_launchers else {}}
    if chosen:
        return {"kind": "portable", "binaries": (chosen,), "facts": facts, "make_executable": raised}
    guesses = {guess_name(info.archive.name), guess_name(top)} if top else {guess_name(info.archive.name)}
    for path, contents in clues.texts.items():
        # Editors based on Visual Studio Code say what their program is called.
        if path.endswith("resources/app/product.json") and (found := re.search(rb'"applicationName"\s*:\s*"([\w.-]{1,40})"', contents)):
            guesses.add(found[1].decode())
    matches = _desktop_programs(clues, fitting, info.links, entries)
    for path in [path for path in matches if fitting[path].kind == "script"]:
        # Some archives hold a script for the whole system that starts the app from /opt.
        target = _script_target(fitting[path], fitting, entries)
        if target != path:
            fields = matches.pop(path)
            if target:
                matches.setdefault(target, fields)
    main_files = {name[len(top) + 1:] if top and name.startswith(top.lower() + "/") else name for name in names}
    candidates = {**elf, **{path: fitting[path] for path in matches}, **_start_scripts(clues, fitting, matches, top, guesses, entries)}
    if not candidates and clues.any_marked:
        # Somebody forgot the permission of the main program only.
        candidates = {
            path: program for path, program in clues.unmarked.items()
            if program.kind == "elf" and program.architecture in runnable and path.count("/") <= 1 and not is_installer(path)
        }
        raised = frozenset(candidates)
    if candidates:
        # A link in the main folder shows which program its developer had in mind.
        front = {target for path, target in leads_to.items() if posixpath.dirname(path) == top}
        ranked, scores = _rank_programs(candidates, matches, top, guesses, front)
        # Source code sometimes holds small test programs. Those do not make it an app.
        if scores[0] >= 20 or not main_files.intersection(SOURCE_FILES):
            facts = _app_facts(clues, ranked[0], entries)
            # The same name in another folder, such as calibre and bin/calibre, is not a real second choice.
            stems = [app_key(posixpath.basename(path).removesuffix(".sh")) for path in ranked]
            rivals = [score for stem, score in zip(stems[1:], scores[1:]) if score == scores[0] or stem != stems[0]]
            script = _front_script(ranked[0], fitting, top)
            if script:
                facts["starts"] = ranked[0]
                ranked = [script, *(path for path in ranked if path != script)]
            return {
                "kind": "portable", "binaries": tuple(ranked), "certain": not rivals or scores[0] - rivals[0] >= 10,
                "facts": facts, "make_executable": raised,
            }

    if not main_files.intersection(SOURCE_FILES):
        if foreign:
            return {"kind": "other-computer", "architecture": sorted(foreign)[0]}
        nested = _nested_downloads(entries, top)
        if len(nested) > 4 and nested[0].lower().endswith((".deb", ".rpm")):
            return {"kind": "package-set"}  # LibreOffice comes as about 40 packages that belong together.
        if nested:
            return {"kind": "nested", "nested": nested}
        other = _other_systems(entries, top)
        if other:
            return {"kind": other}
    scripts = [entry.path for entry in entries if PurePosixPath(entry.path).name.lower() in {"install.sh", "setup.sh"} and not entry.directory]
    installers = sorted(installers + scripts, key=lambda path: (path.count("/"), path))
    if installers:
        source = basenames.intersection(SOURCE_FILES - {"makefile", "configure"}) or {"makefile", "configure"} <= basenames
        return {"kind": "source"} if source else {"kind": "install-script", "nested": (installers[0],)}
    if basenames.intersection(SOURCE_FILES):
        return {"kind": "source"}
    fonts = sum(name.endswith((".ttf", ".otf", ".ttc")) for name in main_files)
    papers = sum(name.endswith((".txt", ".md", ".html", ".pdf", ".rtf")) for name in main_files)
    return {"kind": "theme" if _is_theme(main_files) else "fonts" if fonts and fonts * 2 >= len(main_files) - papers else "files"}


def _is_theme(names: set[str]) -> bool:
    """Notice icon sets, mouse pointers and looks for the desktop."""
    folders = {name.rpartition("/")[0] for name in names if posixpath.basename(name) in ("metadata.json", "metadata.desktop") and name.count("/") <= 1}
    return any(
        name.count("/") <= 1 and posixpath.basename(name) in ("index.theme", "decoration.svg", "decoration.svgz")
        or any(name.startswith(((folder + "/") if folder else "") + part) for folder in folders for part in ("contents/", "widgets/"))
        for name in names
    )


def vote_name(filename: str, top: str, program: str) -> str:
    """Agree on a name from the download, its main folder and its program."""
    from_file, from_folder, from_program = guess_name(filename), guess_name(top) if top else "", guess_name(posixpath.basename(program))
    keys = [app_key(name) for name in (from_file, from_folder, from_program)]
    if keys[1] and keys[1] == keys[2] and keys[1] not in GENERIC_NAMES:
        # Telegram's download is called tsetup, but its folder and program are both called Telegram.
        return from_folder if from_folder != from_folder.lower() else from_program
    for name, key in zip((from_file, from_folder, from_program), keys):
        if key not in GENERIC_NAMES:
            return name
    return from_file


def started_program(info: Inspection, candidate: str) -> str:
    """The program that really runs. For a start script such as run_game.sh, this is the game behind it."""
    return info.facts.get("starts", candidate) if candidate == info.binaries[0] else candidate


def _menu_file(info: Inspection, candidate: str) -> tuple[str, dict[str, str]]:
    """Find the menu file in a download that belongs to a program. Returns its path and its contents."""
    base = posixpath.basename(started_program(info, candidate))
    names = {base, posixpath.basename(candidate)} | {
        posixpath.basename(entry.path) for entry in info.entries
        if entry.link_type and posixpath.basename(info.links.get(entry.path, entry.link_target)) == base
    }
    shown = [(path, fields) for path, fields in info.desktop_files if fields.get("NoDisplay", "").lower() != "true" and fields.get("Type", "Application") == "Application"]
    for path, fields in shown:
        command = posixpath.basename(exec_program(fields["Exec"]))
        if command in names or (command in SHELLS and base in fields["Exec"]):
            return path, fields
    for path, fields in shown:
        if app_key(posixpath.basename(exec_program(fields["Exec"]))) == app_key(base):
            return path, fields
    if shown and info.container in ("deb", "rpm") and len(info.binaries) == 1:
        return shown[0]
    # A single menu file in the usual place describes the app, even when it starts it in another way.
    if len(shown) == 1 and candidate == info.binaries[0] and re.search(r"^(?:[^/]+/)?[^/]+$|(?:^|/)share/applications/[^/]+$", shown[0][0]):
        others = {posixpath.basename(path) for path in info.binaries[1:]}
        if posixpath.basename(exec_program(shown[0][1]["Exec"])) not in others:
            return shown[0]
    return "", {}


def window_name(menu_file: str, program: str = "") -> str:
    """Guess the name that an app gives its windows, so the taskbar shows them with the right icon."""
    stem = posixpath.basename(menu_file).removesuffix(".desktop") or re.sub(r"(?i)\.(?:sh|bin|run|x86_64|x64|appimage)$", "", posixpath.basename(program))
    if not menu_file and re.search(r"\d\.\d", stem):
        stem = guess_name(stem)
    return stem if re.fullmatch(r"[\w.-]{2,80}", stem) else ""


def _menu_arguments(command: str, base: str) -> tuple[str, ...]:
    """The options from an app's own menu file, also when it starts the app through a small shell command."""
    if posixpath.basename(exec_program(command)) in SHELLS:
        words = " ".join(split_exec(command)[1:])
        command = "program " + words.rpartition(base)[2].lstrip("\"' ") if base in words else ""
    return launch_arguments(command)


def app_details(info: Inspection, candidate: str) -> AppDetails:
    """Work out the name, version, icon and menu details for the chosen program."""
    top = _common_folder(list(info.entries))
    package = info.container in ("deb", "rpm")
    started = started_program(info, candidate)
    base = posixpath.basename(started)
    menu_file, matched = _menu_file(info, candidate)
    facts = info.facts
    # The website and the name of the download show the version that people know. Waterfox, for example, holds the version of its engine inside.
    version = guess_version("" if package else info.archive.name)
    if "." not in version:
        version = clean_version(facts.get("version", "")) or version or guess_version(info.archive.name) or guess_version(top)
    name = plain_text(facts.get("name", ""), 60) if not package else ""
    if info.kind == "android-studio":
        name = "Android Studio"
    if not name:
        name = tidy_name(plain_text(matched.get("Name", ""), 60), version)
    if not name or re.search(r"[{}@$<>]", name):
        name = plain_text(facts.get("name", ""), 60) or vote_name(info.archive.name, top, started)
    sizes = {entry.path: entry.size for entry in info.entries if not entry.directory}
    known = known_details(name)
    # ZoomLauncher only opens the program zoom next to it, so the windows have that name.
    behind = next((path for path in info.binaries if posixpath.dirname(path) == posixpath.dirname(started) and f"{posixpath.basename(path)}launcher".lower() == base.lower()), started)
    details = AppDetails(
        name=name, version=version,
        comment=plain_text(matched.get("Comment", "") or facts.get("comment", ""), 120),
        categories=clean_categories(matched.get("Categories", "") or known.categories or facts.get("categories", "")),
        wm_class=plain_text(matched.get("StartupWMClass", "") or facts.get("wm_class", "") or window_name(menu_file, behind), 80),
        mime_types=clean_mime_types(matched.get("MimeType", "")),
        arguments=_menu_arguments(matched["Exec"], base) if matched else (),
        terminal=matched.get("Terminal", "").lower() == "true" or known.terminal,
        icon=facts.get("icon") if facts.get("icon") in sizes else choose_icon(sizes, matched.get("Icon", ""), started, name),
    )
    if not matched:
        types, option = (facts["mime_types"], facts["arguments"]) if facts.get("mime_types") else (known.mime_types, "".join(known.arguments))
        details = dataclasses.replace(details, mime_types=clean_mime_types(types), arguments=(option,) if option else ())
    return details


# Popular downloads that come without a complete menu file. The menu shows them in the right section, and
# web browsers and similar apps can be chosen for links.
WEB_TYPES = "text/html;application/xhtml+xml;x-scheme-handler/http;x-scheme-handler/https;"
KNOWN_SECTIONS = {
    "Network;WebBrowser;": "firefox librewolf waterfox floorp zen brave bravebrowser chromium ungoogledchromium vivaldi palemoon thorium helium opera",
    "Network;Email;": "thunderbird betterbird",
    "Network;InstantMessaging;": "telegram discord vesktop legcord signal element slack session ferdium",
    "Network;VideoConference;": "zoom",
    "Network;": "localsend filezilla rustdesk anydesk parsec moonlight nicotine jdownloader",
    "Office;": "obsidian zotero joplin logseq onlyoffice libreoffice notion anytype calibre",
    "Development;IDE;": "androidstudio arduinoide arduino processing eclipse netbeans zed vscodium cursor windsurf thonny lapce helix",
    "Development;": "jetbrainstoolbox postman insomnia bruno dbeaver ghidra godot godotmono unityhub renpy nodejs githubdesktop gitkraken defold",
    "Game;": "minecraftlauncher minecraft prismlauncher multimc atlauncher gdlauncher modrinthapp curseforge runelite mindustry heroic heroicgameslauncher "
             "itch lutris retroarch rpcs3 pcsx2 ppsspp cemu dolphin duckstation melonds mgba ryujinx xemu osu openrct2 unciv devilutionx hytale vintagestory factorio",
    "Graphics;": "blender krita gimp inkscape aseprite freecad ultimakercura prusaslicer orcaslicer bambustudio pureref",
    "AudioVideo;Audio;": "reaper audacity ardour lmms bitwigstudio renoise spotify musescorestudio",
    "AudioVideo;Video;": "shotcut openshot avidemux losslesscut handbrake obsstudio stremio kdenlive freetube ffmpeg",
    "System;": "ventoy etcher balenaetcher",
    "System;TerminalEmulator;": "tabby wezterm ghostty alacritty kitty",
}
KNOWN_TYPES = {
    "WebBrowser": (WEB_TYPES, "%U"), "Email": ("x-scheme-handler/mailto;message/rfc822;text/calendar;", "%u"),
    "VideoConference": ("x-scheme-handler/zoommtg;x-scheme-handler/zoomus;", "%U"),
}
TERMINAL_TOOLS = {"ytdlp", "youtubedl", "gallerydl", "spotdl", "nodejs", "deno", "bun", "ollama", "githubcli", "helix", "powershell"}
GAME_FILE = re.compile(r"(?:^|/)(?:UnityPlayer\.so|FNA\.dll|MonoGame\.Framework\.dll|game\.unx)$|_Data/(?:Managed|il2cpp_data)/|(?:^|/)Engine/Binaries/|(?:^|/)renpy/common/|\.pck$")


def known_details(name: str) -> AppDetails:
    """Menu details for well-known apps whose download does not bring them."""
    key = app_key(name)
    short = key.removesuffix("desktop")
    categories = next((section for section, names in KNOWN_SECTIONS.items() if {key, short}.intersection(names.split())), "")
    types, option = next((value for word, value in KNOWN_TYPES.items() if word in categories), ("", ""))
    return AppDetails(name=name, categories=categories, mime_types=types, arguments=(option,) if option else (), terminal=key in TERMINAL_TOOLS)


MENU_SECTIONS = {"AudioVideo", "Audio", "Video", "Development", "Education", "Game", "Graphics", "Network", "Office", "Science", "Settings", "System", "Utility"}
TECHNICAL_SECTIONS = {"Application", "ConsoleOnly", "Core", "GNOME", "GTK", "Java", "KDE", "Motif", "Qt", "XFCE"}


def clean_categories(value: str) -> str:
    """Keep the menu sections of an app. KDE needs details such as WebBrowser to offer it as a default app."""
    items = [item for item in dict.fromkeys(value.split(";")) if re.fullmatch(r"[A-Za-z0-9]{2,30}", item) and item not in TECHNICAL_SECTIONS]
    if not MENU_SECTIONS.intersection(items):
        items = ["Utility"]
    if {"Audio", "Video"}.intersection(items) and "AudioVideo" not in items:
        items.insert(0, "AudioVideo")
    return "".join(f"{item};" for item in items[:12])


def clean_mime_types(value: str) -> str:
    kept = [item for item in dict.fromkeys(value.split(";")) if re.fullmatch(r"[A-Za-z0-9][\w.+-]*/[\w.+-]+", item)]
    return "".join(f"{item};" for item in kept[:60])


def choose_icon(files: dict[str, int], wanted: str, program: str, name: str) -> str:
    """Pick the picture that most likely is the app's icon, from the names alone."""
    keys = {app_key(name), app_key(re.sub(r"\.(?:sh|bin|jar|x86_64)$", "", posixpath.basename(program)))} - {""}
    wanted_stem = re.sub(r"\.(?:png|svg|xpm|ico)$", "", posixpath.basename(wanted), flags=re.IGNORECASE)
    best, best_score = "", 39.0
    for path, size in files.items():
        match = re.fullmatch(r"(.*)\.(png|svg|xpm|ico)", posixpath.basename(path), flags=re.IGNORECASE)
        if match is None or not 100 <= size <= MAX_ICON_BYTES or path.startswith("__MACOSX"):
            continue
        stem, kind, lowered = match.group(1), match.group(2).lower(), path.lower()
        # Names such as org.example.App, AppLogo and app_128 belong to App too.
        key = app_key(stem)
        sized = re.sub(r"[-_@]?\d{2,4}(?:x\d{2,4})?$", "", stem)
        plain = re.sub(r"(?:logo|icon)$|^(?:logo|icon)", "", app_key(sized.rpartition(".")[2] if sized.count(".") >= 2 else sized))
        score = 0.0
        if wanted_stem and wanted_stem in (stem, sized):
            score += 100
        if re.search(r"(?:^|/)chrome/icons/default/default\d+\.png$|(?:^|/)product_logo_\d+\.png$", path):
            score += 90
        elif re.search(r"resources/app/resources/linux/[^/]+\.png$", path):
            score += 80
        if key in keys or plain in keys:
            score += 50
        elif any(key.startswith(item) or item.startswith(key) or (len(key) >= 5 and item.endswith(key)) for item in keys if min(len(key), len(item)) >= 3):
            score += 32
        if re.fullmatch(r"(?:app(?:lication)?[-_]?)?(?:icon|logo)?[-_]?(?:\d+(?:x\d+)?)?(?:@2x)?", stem.lower()):
            score += 40
        if re.search(r"(?:^|[-_/])(?:icon|logo|app[-_]?icon)s?(?=[-_./\d]|$)", lowered):
            score += 15
        if "/apps/" in lowered:
            score += 15
        places = "/".join(re.sub(r"x86[-_]64|amd64|x64", "", lowered).split("/")[-3:])
        pixels = [int(number) for number in re.findall(r"(?<!\d)(\d{2,4})(?!\d)", places) if int(number) <= 1024]
        score += 12 if kind == "svg" else min(max(pixels, default=48), 512) / 43
        score -= 14 if kind == "ico" else 0  # Icons for Windows only help when there is nothing better.
        if re.search(r"tray|mono|symbolic|disabled|splash|banner|background|installer|uninstall|updater|dmg|document|file[-_]?type|screenshot", lowered):
            score -= 40
        score -= 2 * path.count("/")
        if score > best_score:
            best, best_score = path, score
    return best


def usable_picture(data: bytes) -> bytes:
    """Return a picture that the menu can show, or nothing. Icons for Windows become PNG pictures."""
    if data[:4] == b"\0\0\1\0":
        try:
            data = _picture_from_ico(data)
        except (struct.error, ValueError, IndexError):
            return b""
    return data if icon_suffix(data) else b""


def _picture_from_ico(data: bytes) -> bytes:
    """Take the largest picture out of an .ico file."""
    count = min(struct.unpack_from("<H", data, 4)[0], 64)
    entries = [struct.unpack_from("<BBBBHHII", data, 6 + 16 * number) for number in range(count)]
    entry = max(entries, key=lambda item: ((item[0] or 256) * (item[1] or 256), item[5]))
    size, offset = entry[6], entry[7]
    picture = data[offset:offset + size]
    if picture.startswith(b"\x89PNG"):
        return picture
    header, width, height, _, depth, packing = struct.unpack_from("<IiiHHI", picture)
    height //= 2  # The second half is an old-style mask.
    if depth != 32 or packing not in (0, 3) or not 8 <= width <= 256 or not 8 <= height <= 256 or len(picture) < header + width * height * 4:
        raise ValueError("Only pictures with 32 bits per pixel are supported.")
    rows = []
    for row in range(height - 1, -1, -1):
        line = bytearray(picture[header + row * width * 4:header + (row + 1) * width * 4])
        line[0::4], line[2::4] = line[2::4], line[0::4]
        rows.append(b"\0" + bytes(line))
    if not any(any(row[4::4]) for row in rows):
        raise ValueError("The picture would be invisible.")  # Very old icons only have a mask.

    def part(name: bytes, contents: bytes) -> bytes:
        return struct.pack(">I", len(contents)) + name + contents + struct.pack(">I", zlib.crc32(name + contents))

    return (
        b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + part(b"IDAT", zlib.compress(b"".join(rows), 9)) + part(b"IEND", b"")
    )


def deb_facts(archive: Path) -> dict[str, str]:
    """Read the name, version and processor type of a DEB package without running anything in it."""
    with _open_regular(archive) as (raw, _):
        compression, section = _deb_part(raw, "control")
        if section.end - section.position > MAX_TOTAL_METADATA_BYTES:
            raise SmartTarError("Archive metadata exceeds the 16 MiB total limit.")
        text = ""
        with _decompressed(compression, section) as plain, _tar_members(plain, drain=False) as members:
            for index, member in enumerate(members):
                if index > 2000:
                    break
                if posixpath.normpath(member.name) == "control" and member.isfile() and member.size <= MAX_METADATA_BYTES:
                    text = members.extractfile(member).read().decode("utf-8", errors="replace")
                    break
    fields = dict(re.findall(r"(?m)^([A-Za-z-]+):[ \t]*(.*)$", text))
    version = re.sub(r"^\d+:", "", fields.get("Version", ""))
    return {
        "package": plain_text(fields.get("Package", ""), 60), "name": guess_name(fields.get("Package", "") or archive.name),
        "version": plain_text(re.sub(r"-[^-]*$", "", version) or version, 30),
        "comment": plain_text(fields.get("Description", ""), 120), "arch": plain_text(fields.get("Architecture", ""), 20),
    }


def rpm_facts(archive: Path) -> dict[str, str]:
    """Read the name, version and processor type of an RPM package."""
    with _open_regular(archive) as (raw, _):
        header = _RpmHeader(raw)
    return {
        "package": plain_text(header.text(1000), 60), "name": guess_name(header.text(1000) or archive.name),
        "version": plain_text(header.text(1001), 30), "comment": plain_text(header.text(1004), 120), "arch": plain_text(header.text(1022), 20),
    }


# Single-file apps. AppImages are read without starting or mounting them.


class _Squashfs:
    """Read a few small files from the disk image inside an AppImage.

    This is a small reader for names and icons only. It never writes the image to disk.
    """

    def __init__(self, source, offset: int, size: int):
        self.source = source
        self.offset = offset
        self.size = size
        self.budget = 400
        block = self._at(0, 96)
        if len(block) != 96 or block[:4] != b"hsqs":
            raise ValueError("No squashfs image was found")
        (
            _, _, self.block_size, self.fragment_count, self.compression, _, _, _, major, _,
            self.root, _, _, _, self.inode_table, self.directory_table, self.fragment_table, _,
        ) = struct.unpack_from("<4I6H8Q", block, 4)
        if major != 4 or not 4096 <= self.block_size <= 1024 * 1024:
            raise ValueError("Unsupported squashfs image")

    def _at(self, position: int, length: int) -> bytes:
        self.budget -= 1
        if self.budget < 0 or position < 0 or length > 1024 * 1024 + 8192 or self.offset + position > self.size:
            raise ValueError("Unreasonable squashfs image")
        self.source.seek(self.offset + position)
        return self.source.read(length)

    def _unpack(self, data: bytes, limit: int) -> bytes:
        if self.compression == 1:
            return zlib.decompressobj().decompress(data, limit)
        if self.compression in (2, 4):
            return lzma.LZMADecompressor(memlimit=MAX_DECODER_MEMORY).decompress(data, limit)
        if self.compression == 6 and zstd is not None:
            return zstd.ZstdDecompressor().decompress(data, limit)
        if self.compression == 6 and shutil.which("zstd"):
            return subprocess.run(["zstd", "-dcq"], input=data, capture_output=True, timeout=20, check=True).stdout[:limit]
        raise ValueError("Unsupported squashfs compression")

    def _metadata(self, position: int) -> tuple[bytes, int]:
        header = struct.unpack("<H", self._at(position, 2))[0]
        length = header & 0x7FFF
        data = self._at(position + 2, length)
        return data if header & 0x8000 else self._unpack(data, 8192), position + 2 + length

    def _stream(self, position: int, skip: int):
        """Return a function that reads forward through compressed metadata."""
        state = {"data": b"", "next": position, "skip": skip}

        def read(length: int) -> bytes:
            while len(state["data"]) < state["skip"] + length:
                data, state["next"] = self._metadata(state["next"])
                state["data"] += data
            result = state["data"][state["skip"]:state["skip"] + length]
            state["data"], state["skip"] = state["data"][state["skip"] + length:], 0
            return result

        return read

    def _inode(self, reference: int) -> dict:
        read = self._stream(self.inode_table + (reference >> 16), reference & 0xFFFF)
        kind = struct.unpack("<H14x", read(16))[0]
        if kind == 1:
            start, _, size, skip, _ = struct.unpack("<IIHHI", read(16))
            return {"kind": "folder", "start": start, "skip": skip, "size": size}
        if kind == 8:
            _, size, start, _, _, skip, _ = struct.unpack("<IIIIHHI", read(24))
            return {"kind": "folder", "start": start, "skip": skip, "size": size}
        if kind in (3, 10):
            _, size = struct.unpack("<II", read(8))
            if size > 4096:
                raise ValueError("Unreasonable link in squashfs image")
            return {"kind": "link", "target": read(size).decode("utf-8", errors="replace")}
        if kind == 2:
            start, fragment, skip, size = struct.unpack("<IIII", read(16))
        elif kind == 9:
            start, size, _, _, fragment, skip, _ = struct.unpack("<QQQIIII", read(40))
        else:
            raise ValueError("Unexpected file type in squashfs image")
        if size > MAX_ICON_BYTES:
            raise ValueError("File is too large to be an icon or a menu entry")
        whole = size // self.block_size if fragment != 0xFFFFFFFF else -(-size // self.block_size)
        return {"kind": "file", "start": start, "size": size, "fragment": fragment, "skip": skip, "blocks": struct.unpack(f"<{whole}I", read(4 * whole))}

    def folder(self, reference: int) -> dict[str, int]:
        node = self._inode(reference)
        if node["kind"] != "folder":
            raise ValueError("Expected a folder in squashfs image")
        remaining = node["size"] - 3
        if remaining > 4 * 1024 * 1024:
            raise ValueError("Unreasonable folder in squashfs image")
        read = self._stream(self.directory_table + node["start"], node["skip"])
        result = {}
        while remaining > 0:
            count, start, _ = struct.unpack("<III", read(12))
            remaining -= 12
            if count > 255:
                raise ValueError("Unreasonable folder in squashfs image")
            for _ in range(count + 1):
                skip, _, _, length = struct.unpack("<HhHH", read(8))
                name = read(length + 1).decode("utf-8", errors="replace")
                remaining -= 9 + length
                result[name] = (start << 16) | skip
        return result

    def find(self, path: str, hops: int = 0) -> int | None:
        """Follow a path through folders and links inside the image."""
        if hops > 12:
            return None
        reference = self.root
        parts = [part for part in posixpath.normpath(path).strip("/").split("/") if part not in ("", ".")]
        for index, part in enumerate(parts):
            if part == ".." or self._inode(reference)["kind"] != "folder":
                return None
            child = self.folder(reference).get(part)
            if child is None:
                return None
            node = self._inode(child)
            if node["kind"] == "link":
                base = "" if node["target"].startswith("/") else "/".join(parts[:index])
                return self.find(posixpath.join(base, node["target"].lstrip("/"), *parts[index + 1:]), hops + 1)
            reference = child
        return reference

    def read_file(self, path: str) -> bytes:
        reference = self.find(path)
        if reference is None:
            return b""
        node = self._inode(reference)
        if node["kind"] != "file":
            return b""
        result, position = b"", node["start"]
        for length in node["blocks"]:
            stored = length & 0xFFFFFF
            if not stored:
                result += bytes(min(self.block_size, node["size"] - len(result)))
                continue
            data = self._at(position, stored)
            result += data if length & 0x1000000 else self._unpack(data, self.block_size)
            position += stored
        if node["fragment"] != 0xFFFFFFFF:
            pointer = struct.unpack("<Q", self._at(self.fragment_table + node["fragment"] // 512 * 8, 8))[0]
            start, length, _ = struct.unpack_from("<QII", self._metadata(pointer)[0], node["fragment"] % 512 * 16)
            data = self._at(start, length & 0xFFFFFF)
            data = data if length & 0x1000000 else self._unpack(data, self.block_size)
            result += data[node["skip"]:node["skip"] + node["size"] % self.block_size]
        return result[:node["size"]]


def icon_suffix(data: bytes) -> str:
    """Check that a picture really is one, and say which kind."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) > 33:
        width, height = struct.unpack(">II", data[16:24])
        return ".png" if 8 <= width <= 4096 and 8 <= height <= 4096 else ""
    if len(data) <= MAX_ICON_BYTES and re.search(rb"<svg[\s>]", data[:8192]) and b"<script" not in data.lower():
        return ".svg"
    if data.startswith(b"/* XPM */"):
        return ".xpm"
    return ""


def _elf_end(source, header: bytes) -> int:
    """The disk image of an AppImage starts where its small start program ends."""
    if header[4] == 2:
        table, entry, count = struct.unpack_from("<Q", header, 40)[0], *struct.unpack_from("<HH", header, 58)
        where, layout = 24, "<QQ"
    else:
        table, entry, count = struct.unpack_from("<I", header, 32)[0], *struct.unpack_from("<HH", header, 46)
        where, layout = 16, "<II"
    end = table + entry * count
    if count and entry >= 40:
        source.seek(table + entry * (count - 1) + where)
        last = source.read(struct.calcsize(layout))
        if len(last) == struct.calcsize(layout):
            end = max(end, sum(struct.unpack(layout, last)))
    return end


def read_appimage_details(source, header: bytes, size: int) -> tuple[AppDetails | None, bytes]:
    """Read the real name, version and icon from an AppImage. Problems only mean a plainer menu entry."""
    try:
        end = _elf_end(source, header)
        if not 64 <= end < size:
            return None, b""
        image = _Squashfs(source, end, size)
        files = image.folder(image.root)
        entry = next((name for name in sorted(files) if name.endswith(".desktop")), "")
        fields = parse_desktop_entry(image.read_file(entry).decode("utf-8", errors="replace")) if entry else {}
        wanted = posixpath.basename(fields.get("Icon", ""))
        stem = re.sub(r"\.(?:png|svg|xpm)$", "", wanted, flags=re.IGNORECASE)
        icon = b""
        for name in (f"{stem}.svg", f"{stem}.png", wanted, ".DirIcon", f"{stem}.xpm"):
            if name in files and stem or name == ".DirIcon" and name in files:
                try:
                    data = image.read_file(name)
                except (ValueError, OSError, struct.error, zlib.error, lzma.LZMAError, subprocess.SubprocessError):
                    continue
                if icon_suffix(data):
                    icon = data
                    break
        version = clean_version(fields.get("X-AppImage-Version", ""))
        name = tidy_name(plain_text(fields.get("Name", ""), 60), version)
        return AppDetails(
            name=name, version=version,
            comment=plain_text(fields.get("Comment", ""), 120), categories=clean_categories(fields.get("Categories", "") or known_details(name).categories),
            wm_class=plain_text(fields.get("StartupWMClass", ""), 80) or window_name(entry), mime_types=clean_mime_types(fields.get("MimeType", "")),
            arguments=launch_arguments(fields.get("Exec", "")), terminal=fields.get("Terminal", "").lower() == "true",
        ), icon
    except (ValueError, OSError, OverflowError, MemoryError, subprocess.SubprocessError, *DECODE_ERRORS):
        return None, b""


@contextmanager
def _open_appimage(path: Path):
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise SmartTarError(f"Cannot open AppImage. Select the downloaded file, not a shortcut: {exc}") from exc
    with os.fdopen(descriptor, "rb", buffering=0) as source:
        details = os.fstat(source.fileno())
        if not stat.S_ISREG(details.st_mode):
            raise SmartTarError("The AppImage must be a regular file, not a folder or device.")
        if details.st_size > MAX_APPIMAGE_BYTES:
            raise SmartTarError("AppImage exceeds the 8 GiB file size limit.")
        yield source, details


def _appimage_header(header: bytes) -> tuple[int, str]:
    if (
        len(header) < 52 or header[:4] != b"\x7fELF"
        or header[4] not in (1, 2) or header[5] not in (1, 2) or header[6] != 1
    ):
        raise SmartTarError("This download does not have a valid Linux AppImage header.", "Download the file again and wait until it finishes.")
    if header[8:11] not in (b"AI\x01", b"AI\x02"):
        raise SmartTarError("AppImage format not recognized. SmartTar supports marked type 1 and type 2 AppImages.")
    expected_size = 52 if header[4] == 1 else 64
    if len(header) < expected_size:
        raise SmartTarError("The AppImage header is incomplete. Download the file again.")
    byte_order = "<" if header[5] == 1 else ">"
    elf_type, machine, version = struct.unpack_from(byte_order + "HHI", header, 16)
    header_size = struct.unpack_from(byte_order + "H", header, 40 if header[4] == 1 else 52)[0]
    if elf_type not in (2, 3) or version != 1 or header_size != expected_size:
        raise SmartTarError("This download does not have a valid Linux AppImage header.", "Download the file again and wait until it finishes.")
    architecture = ELF_MACHINES.get((machine, header[4]))
    if architecture is None or header[5] != 1:
        raise SmartTarError("This AppImage processor type is not supported by SmartTar.")
    return header[10], architecture


def _check_architecture(architecture: str) -> None:
    host = host_architecture()
    if architecture != host:
        raise SmartTarError(
            f"This download is for {architecture}, but this computer is {host}.",
            f"Go back to the download page and choose the version for {architecture_words(host)}.",
        )


def inspect_appimage(image: Path, any_name: bool = False) -> AppImageInspection:
    image = image.expanduser().absolute()
    if image.suffix.lower() != ".appimage" and not any_name:
        raise SmartTarError("Select a .AppImage file.")
    desktop_string(str(image))
    with _open_appimage(image) as (source, details):
        header = source.read(64)
        appimage_type, architecture = _appimage_header(header)
        if details.st_size <= (52 if header[4] == 1 else 64):
            raise SmartTarError("The AppImage is incomplete. Download the file again.")
        fingerprint = _file_fingerprint(details)
        _check_architecture(architecture)
        app, icon, needs_fuse2 = None, b"", False
        if struct.unpack_from("<Q" if header[4] == 2 else "<I", header, 40 if header[4] == 2 else 32)[0]:
            app, icon = read_appimage_details(source, header, details.st_size)
            source.seek(0)
            needs_fuse2 = b"libfuse.so.2" in source.read(1024 * 1024)
        if _file_fingerprint(os.fstat(source.fileno())) != fingerprint:
            raise SmartTarError("AppImage changed during inspection. Please open it again.")
    version = (app.version if app is not None else "") or guess_version(image.name)
    name = tidy_name(app.name, version) if app is not None else ""
    if app is None or not name:
        name = guess_name(image.name)
        app = dataclasses.replace(known_details(name), wm_class=slugify(name))
    return AppImageInspection(
        image, appimage_type, architecture, details.st_size, fingerprint, header,
        details=dataclasses.replace(app, name=name, version=version), icon_data=icon, needs_fuse2=needs_fuse2,
    )


def inspect_program(image: Path) -> AppImageInspection:
    """Check a plain Linux program that was downloaded without any packaging."""
    image = image.expanduser().absolute()
    desktop_string(str(image))
    if is_library(PurePosixPath(image.name)):
        raise SmartTarError("This file is a part of another program, not an app.", "Look for the full app on its website.")
    with _open_appimage(image) as (source, details):
        header = source.read(64)
        found = program_header(header)
        if found is None or found[0] != "elf" or details.st_size <= 64:
            raise SmartTarError("This file is not a complete Linux program.", "Download the file again and wait until it finishes.")
        if not (found[1] == "i686" and host_architecture() == "x86_64"):
            _check_architecture(found[1])
        app = known_details(guess_name(image.name))
        app = dataclasses.replace(app, version=guess_version(image.name), terminal=app.terminal or looks_like_terminal_program(image), wm_class=window_name("", image.name))
        return AppImageInspection(image, 0, found[1], details.st_size, _file_fingerprint(details), header, kind="program", details=app)


def inspect_java(info: Inspection) -> AppImageInspection:
    """Check whether a .jar file is an app or something else, such as a game mod."""
    names = {entry.path for entry in info.entries}
    if names.intersection({"fabric.mod.json", "quilt.mod.json", "META-INF/mods.toml", "META-INF/neoforge.mods.toml", "mcmod.info", "plugin.yml", "paper-plugin.yml"}):
        raise SmartTarError(
            "This is a mod or plugin for Minecraft, not an app.",
            "Copy it into the mods folder of your Minecraft installation. Your Minecraft launcher can open that folder for you.",
        )
    icon = choose_icon({entry.path: entry.size for entry in info.entries if not entry.directory}, "", info.archive.name, guess_name(info.archive.name))
    with _open_appimage(info.archive) as (source, details):
        with zipfile.ZipFile(source) as archive:
            manifest = archive.read("META-INF/MANIFEST.MF")[:65536].decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\n ", "")
            picture = usable_picture(archive.read(icon)) if icon else b""
        fields = dict(re.findall(r"(?m)^([A-Za-z-]+): (.*)$", manifest))
        if not fields.get("Main-Class"):
            raise SmartTarError("This Java file is a part for other programs. It cannot be opened as an app.", "Check the website for the full app.")
        source.seek(0)
        header = source.read(64)
        version = guess_version(info.archive.name) or clean_version(fields.get("Implementation-Version", ""))
        # Java names the windows of an app after its main class.
        app = dataclasses.replace(known_details(guess_name(info.archive.name)), version=version, wm_class=plain_text(fields["Main-Class"].strip().replace(".", "-"), 80))
        return AppImageInspection(info.archive, 0, "any", details.st_size, _file_fingerprint(details), header, kind="java", details=app, icon_data=picture)


WINDOW_MARKS = (b"libX11", b"libwayland", b"libgtk", b"libQt", b"libSDL", b"libGL", b"libxcb", b"libEGL", b"libvulkan", b"glfw", b"_MEIPASS", b"DOTNET_", b"NIXOS_OZONE")


def looks_like_terminal_program(program: Path) -> bool:
    """A program that never mentions a window system most likely runs in a terminal."""
    try:
        with program.open("rb") as stream:
            tail = b""
            while data := stream.read(4 * COPY_CHUNK_BYTES):
                block = tail + data
                if any(mark in block for mark in WINDOW_MARKS):
                    return False
                tail = data[-32:]
        return True
    except OSError:
        return False


def needed_libraries(program: Path) -> list[str]:
    """List the system libraries a program asks for, without starting it."""
    try:
        with program.open("rb") as stream:
            header = stream.read(64)
            if program_header(header) is None or header[5] != 1 or header[4] != 2:
                return []
            table, entry, count = struct.unpack_from("<Q", header, 32)[0], *struct.unpack_from("<HH", header, 54)
            if entry != 56 or not 0 < count <= 128:
                return []
            stream.seek(table)
            segments = [struct.unpack("<IIQQQQQQ", stream.read(56)) for _ in range(count)]
            dynamic = next((segment for segment in segments if segment[0] == 2), None)
            if dynamic is None or dynamic[5] > 1024 * 1024:
                return []
            stream.seek(dynamic[2])
            data = stream.read(dynamic[5])
            tags = [struct.unpack_from("<QQ", data, at) for at in range(0, len(data) - 15, 16)]
            address = next((value for tag, value in tags if tag == 5), 0)
            length = next((value for tag, value in tags if tag == 10), 0)
            segment = next((item for item in segments if item[0] == 1 and item[3] <= address < item[3] + item[5]), None)
            if segment is None or length > 16 * 1024 * 1024:
                return []
            stream.seek(address - segment[3] + segment[2])
            names = stream.read(length)
            return [names[value:names.find(b"\0", value)].decode("ascii", errors="replace") for tag, value in tags if tag == 1 and value < len(names)]
    except (OSError, struct.error):
        return []


def system_libraries() -> set[str] | None:
    tool = shutil.which("ldconfig") or next((path for path in ("/usr/bin/ldconfig", "/sbin/ldconfig") if os.path.exists(path)), None)
    if tool is None:
        return None
    try:
        result = subprocess.run([tool, "-p"], capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    names = set(re.findall(r"(?m)^\s+(\S+) \([^)]*x86-64[^)]*\) =>" if host_architecture() == "x86_64" else r"(?m)^\s+(\S+) \(", result.stdout))
    return names or None


def missing_libraries(program: Path, folder: Path) -> list[str]:
    """Name libraries that neither the app nor the system has."""
    wanted = [name for name in needed_libraries(program) if name and not name.startswith("ld-linux")]
    available = system_libraries() if wanted else None
    if available is None:
        return []
    wanted = [name for name in dict.fromkeys(wanted) if name not in available]
    if wanted:
        bundled = {name for _, _, files in os.walk(folder) for name in files}
        wanted = [name for name in wanted if name not in bundled]
    return wanted


# Menu entries


def desktop_string(value: str) -> str:
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 or char in "\u2028\u2029" for char in value):
        raise SmartTarError("Control characters are not allowed in desktop entry values.")
    return value.replace("\\", "\\\\")


def desktop_quote(value: str) -> str:
    desktop_string(value)
    value = value.replace("%", "%%")
    for char in ("\\", '"', "`", "$"):
        value = value.replace(char, "\\" + char)
    return '"' + desktop_string(value) + '"'


def handler_fields(exec_line: str, *, all_types: bool = False) -> list[str]:
    """The menu entry for SmartTar itself, which also opens downloads."""
    types = ALL_MIME_TYPES if all_types else (*MIME_TYPES, *OFFERED_MIME_TYPES)
    return [
        "[Desktop Entry]",
        "Type=Application",
        "Name=SmartTar",
        "GenericName=App Installer",
        "Comment=Install, open and remove downloaded apps",
        "Keywords=install;uninstall;remove;download;appimage;deb;tar;zip;",
        f"Exec={exec_line}",
        f"Icon={ICON_NAME}",
        "Terminal=false",
        "Categories=System;PackageManager;",
        f"MimeType={';'.join(types)};",
        "InitialPreference=0",
        "TryExec=python3",
    ]


def write_desktop_file(
    path: Path, name: str, exec_line: str, handler: bool = False, working_directory: Path | None = None, *,
    replace: bool = False, details: AppDetails | None = None, icon: str = "", remove_command: str = "",
) -> None:
    desktop_string(exec_line)
    if handler:
        lines = handler_fields(exec_line, all_types=all_types_selected())
    else:
        details = details or AppDetails()
        lines = [
            "[Desktop Entry]",
            "Type=Application",
            f"Name={desktop_string(name)}",
            f"Comment={desktop_string(details.comment or 'Installed with SmartTar')}",
            f"Exec={exec_line}",
            f"Icon={desktop_string(icon or 'application-x-executable')}",
            f"Terminal={'true' if details.terminal else 'false'}",
            f"Categories={details.categories}",
        ]
        if details.wm_class:
            lines.append(f"StartupWMClass={desktop_string(details.wm_class)}")
        if details.mime_types:
            lines.append(f"MimeType={details.mime_types}")
        if working_directory is not None:
            lines.append(f"Path={desktop_string(str(working_directory))}")
        if remove_command:
            lines.extend(("Actions=smarttar-remove;", "", "[Desktop Action smarttar-remove]", "Name=Remove this app", f"Exec={remove_command}", "Icon=edit-delete"))
    _write_file(path, "\n".join(lines) + "\n", ".smarttar-desktop-", replace)


def _write_file(path: Path, text: str, prefix: str, replace: bool, mode: int = 0o644) -> None:
    """Write a whole file at once, so nobody ever sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=prefix, dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.chmod(temporary, mode)
        if replace:
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise SmartTarError("The existing SmartTar handler is not a regular file.")
            os.replace(temporary, path)
        else:
            os.link(temporary, path, follow_symlinks=False)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


# Installing. Files are prepared in a private folder first and only then put in place.


def ensure_disk_space(info: Inspection | AppImageInspection, destination: Path) -> None:
    parent = destination.parent
    while not parent.exists():
        if parent == parent.parent:
            raise SmartTarError("Cannot find the destination filesystem.")
        parent = parent.parent
    required = (
        info.size if isinstance(info, AppImageInspection)
        else info.expanded_size + len(info.entries) * 4096
    ) + 64 * 1024 * 1024
    free = shutil.disk_usage(parent).free
    if free < required:
        raise SmartTarError(
            f"Not enough free disk space. This needs about {human_size(required)}, but only {human_size(free)} is free.",
            "Empty the Trash or delete files you no longer need, then try again.",
        )


def unpack_checked(info: Inspection, destination: Path, progress=None) -> None:
    if destination.exists() or destination.is_symlink():
        raise SmartTarError(f"Destination already exists: {destination}")
    wanted = effective_entries(info)
    resolved_links = check_structure(wanted)
    ensure_disk_space(info, destination)
    created = False
    try:
        with _open_archive(info.archive) as (members, identity, container):
            package = container in ("deb", "rpm")
            destination.mkdir(parents=True, mode=0o700)
            created = True
            seen: set[str] = set()
            total_bytes = 0
            processed = 0
            written = 0
            for index, member in enumerate(members):
                if index >= MAX_ENTRIES:
                    raise SmartTarError("Archive exceeds the 100,000 entry limit.")
                entry, total_bytes = _validated_entry(member, seen, total_bytes, package)
                if entry is None:
                    continue
                if processed >= len(info.entries) or info.entries[processed] != entry:
                    raise SmartTarError("Archive contents changed since inspection. Please open it again.")
                processed += 1
                path = destination.joinpath(*PurePosixPath(entry.path).parts)
                if entry.directory:
                    path.mkdir(parents=True, exist_ok=True)
                    continue
                if entry.link_type:
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                opened = members.extractfile(member)
                if opened is None:
                    raise SmartTarError(f"Cannot read file: {entry.path}")
                with opened as source, path.open("xb") as output:
                    copied = 0
                    while chunk := source.read(COPY_CHUNK_BYTES):
                        copied += len(chunk)
                        if copied > entry.size:
                            raise SmartTarError(f"Size changed during extraction: {entry.path}")
                        output.write(chunk)
                        if progress is not None:
                            progress(written + copied, info.expanded_size)
                if copied != entry.size:
                    raise SmartTarError(f"Incomplete archive member: {entry.path}")
                written += copied
                path.chmod(0o755 if entry.executable or entry.path in info.make_executable else 0o644)
            if processed != len(info.entries):
                raise SmartTarError("Archive contents changed since inspection. Please open it again.")
        identity.verify(info)
        for entry in wanted:
            if entry.link_type == "hardlink":
                path = destination.joinpath(*PurePosixPath(entry.path).parts)
                source = destination.joinpath(*PurePosixPath(resolved_links[entry.path]).parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                os.link(source, path, follow_symlinks=False)
        for entry in wanted:
            if entry.link_type == "symlink":
                path = destination.joinpath(*PurePosixPath(entry.path).parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(entry.link_target, path)
    except BaseException as exc:
        if created:
            shutil.rmtree(destination)
        if isinstance(exc, (gzip.BadGzipFile, *DECODE_ERRORS)):
            raise SmartTarError(f"Cannot read archive: {exc}") from exc
        raise


def _copy_single_file(info: AppImageInspection, destination: Path, progress=None) -> str:
    """Copy a downloaded app in one pass and make sure that it did not change meanwhile."""
    digest = hashlib.sha256()
    with _open_appimage(info.image) as (source, details):
        if _file_fingerprint(details) != info.fingerprint:
            raise SmartTarError("AppImage changed since inspection. Please open it again.")
        copied = 0
        copied_header = bytearray()
        with destination.open("xb") as output:
            while chunk := source.read(min(COPY_CHUNK_BYTES, info.size - copied + 1)):
                if len(copied_header) < len(info.header):
                    copied_header.extend(chunk[:len(info.header) - len(copied_header)])
                    if not info.header.startswith(copied_header):
                        raise SmartTarError("AppImage header changed since inspection. Please open it again.")
                copied += len(chunk)
                if copied > info.size:
                    raise SmartTarError("AppImage changed during installation. Please open it again.")
                output.write(chunk)
                digest.update(chunk)
                if progress is not None:
                    progress(copied, info.size)
        if copied != info.size or _file_fingerprint(os.fstat(source.fileno())) != info.fingerprint:
            raise SmartTarError("AppImage changed during installation. Please open it again.")
        if _file_fingerprint(info.image.stat(follow_symlinks=False)) != info.fingerprint:
            raise SmartTarError("AppImage was replaced during installation. Please open it again.")
    destination.chmod(0o755)
    return digest.hexdigest()


def install_appimage(info: AppImageInspection, root: Path | None = None, desktop_dir: Path | None = None, *, plan: InstallPlan | None = None, progress=None) -> Path:
    """Install an app that is one file. The download itself stays where it is."""
    if info.kind == "appimage":
        _check_architecture(info.architecture)
    root = (root or app_root()).expanduser().absolute()
    desktop_dir = (desktop_dir or application_dir()).expanduser().absolute()
    plan = plan or InstallPlan(slug_from_archive(info.image), dataclasses.replace(info.details, name=info.details.name or info.image.stem))
    _check_target(root, desktop_dir, plan)
    desktop_quote(str(root / plan.slug / "payload" / info.image.name))
    desktop_string(plan.details.name)
    ensure_disk_space(info, root / plan.slug)
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".smarttar-", dir=root))
    try:
        payload = staging / "payload"
        payload.mkdir(mode=0o700)
        checksum = _copy_single_file(info, payload / info.image.name, progress)
        record = {
            "kind": info.kind, "source": info.image.name, "entry": info.image.name,
            "appimage_type": info.appimage_type, "architecture": info.architecture, "size_bytes": info.size, "sha256": checksum,
        }
        if info.kind == "java":
            record["program"] = ["java", "-jar"]
        if info.needs_fuse2 and not fuse2_available():
            record["environment"] = {"APPIMAGE_EXTRACT_AND_RUN": "1"}
        return _publish(staging, root, desktop_dir, plan, record, info.icon_data)
    finally:
        shutil.rmtree(staging)


def install_portable(info: Inspection, candidate: str, root: Path | None = None, desktop_dir: Path | None = None, *, plan: InstallPlan | None = None, progress=None) -> Path:
    """Install an app that comes as an archive or a package."""
    if info.kind not in {"portable", "android-studio", "deb", "rpm"} or candidate not in info.binaries:
        raise SmartTarError("This archive has no selected portable executable.")
    root = root or app_root()
    desktop_dir = desktop_dir or application_dir()
    if plan is None:
        details = app_details(info, candidate)
        plan = InstallPlan(slug_from_archive(info.archive), details)
    _check_target(root, desktop_dir, plan)
    root.mkdir(parents=True, exist_ok=True)
    desktop_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".smarttar-", dir=root))
    try:
        payload = staging / "payload"
        unpack_checked(info, payload, progress)
        executable = payload.joinpath(*PurePosixPath(candidate).parts)
        if not executable.is_file() or executable.is_symlink():
            raise SmartTarError("Selected executable is missing after extraction.")
        record = {"kind": info.kind, "source": info.archive.name, "archive": info.archive.name, "entry": candidate, "size_bytes": info.expanded_size}
        if info.archive_sha256:
            record["sha256"] = info.archive_sha256
        icon = b""
        if plan.details.icon:
            picture = payload.joinpath(*PurePosixPath(plan.details.icon).parts)
            if picture.is_file() and picture.stat().st_size <= MAX_ICON_BYTES and picture.resolve().is_relative_to(payload.resolve()):
                icon = usable_picture(picture.read_bytes())
        with executable.open("rb") as stream:
            header = stream.read(64)
            holds_appimage = header[:4] == b"\x7fELF" and header[8:10] == APPIMAGE_MARK
            if holds_appimage:
                # Some archives simply hold an AppImage, which knows its own name and icon.
                found, picture = read_appimage_details(stream, header, executable.stat().st_size)
                stream.seek(0)
                if b"libfuse.so.2" in stream.read(1024 * 1024) and not fuse2_available():
                    record["environment"] = {"APPIMAGE_EXTRACT_AND_RUN": "1"}
                if found is not None:
                    plan = dataclasses.replace(plan, details=dataclasses.replace(
                        found, name=plan.details.name, version=plan.details.version or found.version, icon=""))
                    icon = picture or icon
        if info.kind == "portable" and not holds_appimage and not info.desktop_files and _stands_alone(info, candidate) and looks_like_terminal_program(executable):
            plan = dataclasses.replace(plan, details=dataclasses.replace(plan.details, terminal=True))
        return _publish(staging, root, desktop_dir, plan, record, icon)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def _stands_alone(info: Inspection, candidate: str) -> bool:
    """True when a program has no libraries, scripts or engine files next to it."""
    if any(is_library(PurePosixPath(entry.path)) or entry.path.lower().endswith((".jar", ".pak", ".pck", ".asar", ".cfg", ".py", ".pyc")) for entry in info.entries):
        return False
    return not candidate.lower().endswith(".sh") and sum(entry.executable and not entry.directory for entry in info.entries) <= 3


def _check_target(root: Path, desktop_dir: Path, plan: InstallPlan) -> None:
    target = root / plan.slug
    launcher = desktop_dir / f"smarttar-{plan.slug}.desktop"
    replaced = {app.folder for app in plan.replaces}
    if target not in replaced and (target.exists() or target.is_symlink() or launcher.exists() or launcher.is_symlink()):
        raise SmartTarError(f"'{plan.slug}' is already installed. Existing files will not be overwritten.")


def _publish(staging: Path, root: Path, desktop_dir: Path, plan: InstallPlan, record: dict, icon: bytes = b"") -> Path:
    """Put a prepared app in place. If anything fails, the previous state comes back."""
    target = root / plan.slug
    launcher = desktop_dir / f"smarttar-{plan.slug}.desktop"
    suffix = icon_suffix(icon)
    if suffix:
        (staging / f"icon{suffix}").write_bytes(icon)
    details = plan.details
    record = {
        "smarttar_version": VERSION, "name": details.name, "version": details.version, **record,
        "installed": time.strftime("%Y-%m-%d"),
        "menu": {
            "comment": details.comment, "categories": details.categories, "wm_class": details.wm_class, "mime_types": details.mime_types,
            "arguments": list(details.arguments), "terminal": details.terminal, "icon": f"icon{suffix}" if suffix else "",
        },
    }
    (staging / "smarttar.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    earlier = next((app for app in plan.replaces if app.folder == target), None)
    previous_launcher = launcher.read_bytes() if earlier and launcher.is_file() and not launcher.is_symlink() else None
    parked = None
    created = False
    try:
        if earlier is not None:
            parked = Path(tempfile.mkdtemp(prefix=".smarttar-old-", dir=root)) / plan.slug
            target.rename(parked)
        elif target.exists() or launcher.exists():
            raise SmartTarError("Installation target appeared during extraction.")
        target.mkdir(mode=0o700)
        created = True
        for name in ("payload", "smarttar.json", f"icon{suffix}" if suffix else ""):
            if name:
                (staging / name).rename(target / name)
        write_launcher(target, record, launcher, replace=earlier is not None)
    except BaseException:
        if created:
            shutil.rmtree(target)
        if parked is not None:
            if parked.exists():
                parked.rename(target)
            parked.parent.rmdir()
            if previous_launcher is not None and (not launcher.exists() or launcher.read_bytes() != previous_launcher):
                _write_file(launcher, previous_launcher.decode("utf-8", errors="surrogateescape"), ".smarttar-desktop-", True)
        raise
    if parked is not None:
        # Restoring it from the Trash later must not collide with the new version.
        _discard(parked, root / f"{earlier.slug}-{slugify(earlier.version) or 'old'}")
        parked.parent.rmdir()
    for app in plan.replaces:
        if app.folder != target:
            try:
                remove_app(app)
            except OSError:
                pass  # The old version simply stays in the list of installed apps.
    return target


def _discard(folder: Path, original: Path) -> None:
    """Move an old version to the Trash. Without a usable Trash it is kept next to the apps."""
    try:
        move_to_trash(folder, original)
    except OSError:
        folder.rename(folder.parent.parent / f".previous-{folder.name}-{time.strftime('%Y%m%d-%H%M%S')}")


def write_launcher(folder: Path, record: dict, launcher: Path, *, replace: bool = False) -> None:
    """Create the menu entry that starts an installed app directly, without SmartTar."""
    executable = folder / "payload" / Path(*PurePosixPath(record["entry"]).parts)
    menu = record.get("menu") if isinstance(record.get("menu"), dict) else {}
    parts = []
    environment = {key: value for key, value in (record.get("environment") or {}).items() if re.fullmatch(r"[A-Z_]+", key) and re.fullmatch(r"\w+", str(value))}
    if environment:
        parts.extend(("env", *(f"{key}={value}" for key, value in environment.items())))
    if record.get("program") == ["java", "-jar"]:
        parts.extend(("java", "-jar"))
    parts.append(desktop_quote(str(executable)))
    parts.extend(launch_arguments("program " + " ".join(str(item) for item in menu.get("arguments", []))))
    icon = str(folder / menu["icon"]) if menu.get("icon") else ""
    write_desktop_file(
        launcher, record["name"], " ".join(parts), working_directory=executable.parent, replace=replace,
        details=AppDetails(
            comment=menu.get("comment", ""), categories=clean_categories(menu.get("categories", "")), wm_class=menu.get("wm_class", ""),
            mime_types=clean_mime_types(menu.get("mime_types", "")), terminal=bool(menu.get("terminal")),
        ),
        icon=icon, remove_command=f"{smarttar_command()} --remove {folder.name}",
    )


def fuse2_available() -> bool:
    names = system_libraries()
    if names is not None:
        return "libfuse.so.2" in names
    return any(Path(folder, "libfuse.so.2").exists() for folder in ("/usr/lib", "/usr/lib64", "/lib/x86_64-linux-gnu", "/usr/lib/x86_64-linux-gnu"))


# Apps that are already installed


def installed_apps(root: Path | None = None, desktop_dir: Path | None = None) -> list[InstalledApp]:
    """List apps installed with this or any earlier version of SmartTar."""
    root = (root or app_root()).expanduser().absolute()
    desktop_dir = (desktop_dir or application_dir()).expanduser().absolute()
    result = []
    try:
        folders = sorted(path for path in root.iterdir() if path.is_dir() and not path.is_symlink() and not path.name.startswith("."))
    except OSError:
        return []
    for folder in folders:
        notes = folder / "smarttar.json"
        try:
            if notes.is_symlink() or notes.stat().st_size > 64 * 1024:
                continue
            record = json.loads(notes.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or not isinstance(record.get("entry"), str):
            continue
        launcher = desktop_dir / f"smarttar-{folder.name}.desktop"
        # Versions before 1.0 stored only the name of the download.
        source = str(record.get("source") or record.get("archive") or folder.name)
        name = record["name"] if isinstance(record.get("name"), str) and record["name"] else guess_name(source)
        version = record["version"] if isinstance(record.get("version"), str) else guess_version(source)
        result.append(InstalledApp(folder.name, folder, launcher, plain_text(name, 60), plain_text(version, 30), record))
    return sorted(result, key=lambda app: (app.name.lower(), app.version))


def make_plan(details: AppDetails, installed: list[InstalledApp], *, keep_both: bool = False) -> InstallPlan:
    """Give each app one steady place, so a new version replaces the old one."""
    slug = slugify(details.name) or "app"
    same = tuple(app for app in installed if app_key(app.name) == app_key(details.name))
    taken = {app.slug for app in installed}
    if same and not keep_both:
        current = next((app.slug for app in same if app.slug == slug), None)
        return InstallPlan(current or (slug if slug not in taken else same[0].slug), details, same)
    if keep_both and same:
        label = details.version or time.strftime("%Y-%m-%d")
        details = dataclasses.replace(details, name=f"{details.name} {label}")
        slug = slugify(details.name)
    name, number = slug, 2
    while name in taken:
        name, number = f"{slug}-{number}", number + 1
    return InstallPlan(name, details)


def app_is_running(app: InstalledApp) -> bool:
    inside = str(app.folder) + "/"
    try:
        processes = [name for name in os.listdir("/proc") if name.isdigit()]
    except OSError:
        return False
    for process in processes:
        try:
            if os.readlink(f"/proc/{process}/exe").startswith(inside):
                return True
        except OSError:
            continue
    return False


def move_to_trash(path: Path, original: Path | None = None) -> Path:
    """Move a folder to the desktop's Trash, where it can still be restored to its original place."""
    trash = data_home() / "Trash"
    (trash / "files").mkdir(parents=True, exist_ok=True, mode=0o700)
    (trash / "info").mkdir(parents=True, exist_ok=True, mode=0o700)
    note = f"[Trash Info]\nPath={urllib.parse.quote(str(original or path))}\nDeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n"
    for number in range(1, 10_000):
        name = path.name if number == 1 else f"{path.name}.{number}"
        info = trash / "info" / f"{name}.trashinfo"
        destination = trash / "files" / name
        if destination.exists() or destination.is_symlink():
            continue
        try:
            with info.open("x", encoding="utf-8") as stream:
                stream.write(note)
        except FileExistsError:
            continue
        try:
            path.rename(destination)
        except OSError:
            info.unlink()
            raise
        return destination
    raise OSError("The Trash is full of files with the same name.")


def remove_app(app: InstalledApp) -> None:
    """Take an app out of the menu and move its files to the Trash."""
    move_to_trash(app.folder)
    for shortcut in (app.launcher, desktop_shortcut(app)):
        if shortcut.is_file() or shortcut.is_symlink():
            shortcut.unlink()


def desktop_shortcut(app: InstalledApp) -> Path:
    return user_folder("DESKTOP", "Desktop") / app.launcher.name


def start_command(app: InstalledApp) -> tuple[list[str], Path]:
    """The command from an app's menu entry, ready to be started."""
    fields, count = desktop_fields(app.launcher)
    words = [word.replace("%%", "%") for word in split_exec(fields.get("Exec", "")) if word not in ("%f", "%F", "%u", "%U")]
    if count != 1 or not words:
        raise SmartTarError(f"The menu entry for {app.name} is damaged.", "Download the app again and install it once more.")
    folder = Path(fields.get("Path", "").replace("\\\\", "\\") or Path.home())
    if fields.get("Terminal", "").lower() == "true":
        words = terminal_command(words)
    return words, folder if folder.is_dir() else Path.home()


def start_app(app: InstalledApp, patience: float = 4.0) -> str:
    """Start an app and wait a moment. Returns the reason if it stops with an error right away."""
    words, folder = start_command(app)
    with tempfile.TemporaryFile() as log:
        try:
            process = subprocess.Popen(words, cwd=folder, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        except OSError as exc:
            return str(exc)
        try:
            code = process.wait(timeout=patience)
        except subprocess.TimeoutExpired:
            return ""
        if code == 0:
            return ""
        log.seek(max(0, log.seek(0, os.SEEK_END) - 3000))
        return log.read().decode("utf-8", errors="replace").strip() or f"It stopped with error code {code}."


TERMINALS = (
    ("konsole", ["--hold", "-e"]), ("kitty", ["--hold"]), ("alacritty", ["--hold", "-e"]), ("foot", ["--hold"]),
    ("gnome-terminal", ["--"]), ("xfce4-terminal", ["--hold", "-x"]), ("xterm", ["-hold", "-e"]),
)


def terminal_command(words: list[str]) -> list[str]:
    for program, options in TERMINALS:
        if shutil.which(program):
            return [program, *options, *words]
    raise SmartTarError("No terminal window program was found.", "Install Konsole and try again.")


# Desktop settings


def run_command(*args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(args, capture_output=True, text=True, check=False, timeout=None if args[0] == "kdialog" else 30)
    except subprocess.TimeoutExpired as exc:
        raise SmartTarError(f"Command timed out: {args[0]}") from exc


def association_names() -> list[str]:
    names = ["mimeapps.list", "kde-mimeapps.list"]
    for item in os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"):
        desktop = item.lower()
        if re.fullmatch(r"[a-z0-9_-]{1,40}", desktop):
            name = f"{desktop}-mimeapps.list"
            if name not in names:
                names.append(name)
    return names


def valid_association_name(filename: str) -> bool:
    return filename == "mimeapps.list" or bool(re.fullmatch(r"[a-z0-9_-]{1,40}-mimeapps\.list", filename))


def default_line(path: Path, mime_type: str = MIME_TYPE) -> str | None:
    if not path.exists():
        return None
    section = False
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped == "[Default Applications]"
            continue
        if section and line.partition("=")[0].strip() == mime_type and "=" in line:
            return line
    return None


def replace_default(lines: list[str], replacement: str | None, mime_type: str) -> None:
    section = False
    section_start = None
    insert_at = len(lines)
    existing_at = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section and insert_at == len(lines):
                insert_at = index
            section = stripped == "[Default Applications]"
            if section:
                section_start = index
                insert_at = len(lines)
            continue
        if section and line.partition("=")[0].strip() == mime_type and "=" in line:
            existing_at = index
            break

    if existing_at is not None:
        if replacement is None:
            lines.pop(existing_at)
        else:
            if existing_at + 1 < len(lines) and not replacement.endswith("\n"):
                replacement += "\n"
            lines[existing_at] = replacement
    elif replacement is not None:
        if section_start is None:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            if lines and lines[-1].strip():
                lines.append("\n")
            lines.extend(("[Default Applications]\n", replacement))
        else:
            if insert_at > 0 and not lines[insert_at - 1].endswith("\n"):
                lines[insert_at - 1] += "\n"
            lines.insert(insert_at, replacement)


def write_default_line(path: Path, replacement: str | None, mime_type: str = MIME_TYPE) -> None:
    write_default_lines(path, {mime_type: replacement})


def write_default_lines(path: Path, replacements: dict[str, str | None]) -> None:
    """Write each desktop's preferences once, even when all file types change."""
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True) if path.exists() else []
    for mime_type, replacement in replacements.items():
        replace_default(lines, replacement, mime_type)
    new_text = "".join(lines)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".smarttar-mime-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(new_text)
        os.chmod(temporary, (path.stat().st_mode & 0o777) if path.exists() else 0o644)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def refresh_kde_cache() -> list[str]:
    """Let the desktop notice new menu entries and file types now instead of later."""
    warnings = []
    if shutil.which("update-desktop-database") is not None and application_dir().is_dir():
        try:
            run_command("update-desktop-database", "-q", str(application_dir()))
        except (OSError, SmartTarError):
            pass  # Only desktops other than KDE use this list.
    if shutil.which("kbuildsycoca6") is not None:
        try:
            result = run_command("kbuildsycoca6", "--noincremental")
            if result.returncode:
                warnings.append("KDE cache refresh failed: " + (result.stderr.strip() or str(result.returncode)))
        except (OSError, SmartTarError) as exc:
            warnings.append("KDE cache refresh failed: " + str(exc))
    return warnings


def association_settings() -> Path:
    return config_home() / "smarttar" / "association.json"


def association_records(saved: dict, *, create: bool) -> list[tuple[str, dict]]:
    """List what is remembered for each file type, in the layout that earlier versions wrote."""
    records = [(MIME_TYPE, saved)]
    sections = [("appimage", APPIMAGE_MIME_TYPES), ("types", MORE_MIME_TYPES)]
    if "extra" in saved:
        sections.append(("extra", EXTRA_MIME_TYPES))
    for section, mime_types in sections:
        stored = saved.setdefault(section, {}) if create else saved.get(section, {})
        records.extend(
            (mime_type, stored.setdefault(mime_type, {}) if create else stored[mime_type])
            for mime_type in mime_types if create or mime_type in stored
        )
    return records


@contextmanager
def association_lock():
    """Keep concurrent setup and restore requests from overwriting the original defaults."""
    require_desktop_user()
    folder = association_settings().parent
    folder.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


@association_lock()
def configure_association(script_path: Path, *, all_types: bool | None = None) -> bool:
    """Use common downloads on first setup. Keep the user's selection on a repeat setup."""
    if shutil.which("xdg-mime") is None:
        raise SmartTarError("xdg-mime is required. Install xdg-utils first.")
    if shutil.which("kdialog") is None:
        raise SmartTarError("kdialog is required. Install the kdialog package first.")
    settings = association_settings()
    saved = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else {}
    if all_types is True:
        saved.setdefault("extra", {})
    elif all_types is False and "extra" in saved:
        restore_defaults([(kind, record) for kind, record in association_records(saved, create=False) if kind in EXTRA_MIME_TYPES])
        del saved["extra"]
    records = association_records(saved, create=True)
    changes = {}
    for mime_type, record in records:
        if "previous_default" not in record:
            old = run_command("xdg-mime", "query", "default", mime_type)
            record["previous_default"] = old.stdout.strip() if old.returncode == 0 else ""
        overrides = record.setdefault("overrides", {})
        for filename in association_names():
            file_path = config_home() / filename
            changes.setdefault(file_path, {})[mime_type] = f"{mime_type}={DESKTOP_ID};\n"
            original_line = default_line(file_path, mime_type)
            if filename in overrides:
                # A different app chosen since setup becomes the new restore point.
                if original_line and original_line.partition("=")[2].strip().split(";")[0] != DESKTOP_ID:
                    overrides[filename]["previous_line"] = original_line
                continue
            if filename == "mimeapps.list" and original_line is not None:
                if original_line.partition("=")[2].strip().split(";")[0] == DESKTOP_ID:
                    previous = record["previous_default"]
                    original_line = f"{mime_type}={previous};\n" if previous and previous != DESKTOP_ID else None
            overrides[filename] = {
                "previous_line": original_line,
                "file_existed": file_path.exists(),
            }
    _write_file(settings, json.dumps(saved, indent=2) + "\n", ".smarttar-association-", True, mode=0o600)
    write_desktop_file(application_dir() / DESKTOP_ID, "SmartTar", handler_exec(script_path), handler=True, replace=True)
    if not package_installed():
        write_personal_extras(script_path)
    for path, replacements in changes.items():
        write_default_lines(path, replacements)
    for warning in refresh_kde_cache():
        print(f"Warning: {warning}", file=sys.stderr)
    recognized = True
    for mime_type, _ in records:
        current = run_command("xdg-mime", "query", "default", mime_type)
        if not default_confirmed(mime_type, current):
            print(f"Warning: Default handler not confirmed for {mime_type}.", file=sys.stderr)
            recognized = False
    return recognized


def chosen_types() -> set[str]:
    """The file types that this account gave to SmartTar. Earlier versions of SmartTar handled fewer types."""
    try:
        saved = json.loads(association_settings().read_text(encoding="utf-8"))
        return {mime_type for mime_type, record in association_records(saved, create=False) if record}
    except FileNotFoundError:
        return set() if choices_file().exists() else set(MIME_TYPES)
    except (OSError, ValueError, AttributeError):
        return set(MIME_TYPES)


def all_types_selected() -> bool:
    return not chosen_types().isdisjoint(EXTRA_MIME_TYPES)


def default_confirmed(mime_type: str, answer: subprocess.CompletedProcess[str]) -> bool:
    """Check an xdg-mime answer. KDE gives none for old type names that the desktop no longer uses."""
    if answer.returncode == 0 and answer.stdout.strip() == DESKTOP_ID:
        return True
    return not answer.stdout.strip() and not desktop_knows_type(mime_type)


def desktop_knows_type(mime_type: str) -> bool:
    lists = [folder / "mime" for folder in data_folders()]
    if not any(os.path.isfile(folder / f"{MIME_TYPE}.xml") for folder in lists):
        return True  # There is no list to check against, so do not hide a problem.
    return any(os.path.isfile(folder / f"{mime_type}.xml") for folder in lists)


def restore_defaults(records: list[tuple[str, dict]]) -> None:
    created_files = set()
    changes = {}
    for mime_type, association in records:
        if "overrides" in association:
            for filename, record in association["overrides"].items():
                if not valid_association_name(filename):
                    continue
                path = config_home() / filename
                if not record.get("file_existed"):
                    created_files.add(path)
                current_line = default_line(path, mime_type)
                if current_line is None:
                    continue
                current_ids = [item for item in current_line.partition("=")[2].strip().split(";") if item]
                if DESKTOP_ID not in current_ids:
                    continue
                if current_ids == [DESKTOP_ID]:
                    changes.setdefault(path, {})[mime_type] = record.get("previous_line")
                else:
                    remaining = [item for item in current_ids if item != DESKTOP_ID]
                    changes.setdefault(path, {})[mime_type] = f"{mime_type}={';'.join(remaining)};\n"
        else:
            current = run_command("xdg-mime", "query", "default", mime_type)
            previous = association.get("previous_default", "")
            if current.stdout.strip() == DESKTOP_ID and previous and previous != DESKTOP_ID:
                result = run_command("xdg-mime", "default", previous, mime_type)
                if result.returncode != 0:
                    raise SmartTarError(f"Could not restore the previous handler: {previous}")
    for path, replacements in changes.items():
        write_default_lines(path, replacements)
    for path in created_files:
        if path.exists() and path.read_text(encoding="utf-8").strip() in ("", "[Default Applications]"):
            path.unlink()


@association_lock()
def restore_association(keep_menu_entry: bool = False) -> None:
    settings = association_settings()
    app_file = application_dir() / DESKTOP_ID
    if settings.exists():
        saved = json.loads(settings.read_text(encoding="utf-8"))
        restore_defaults(association_records(saved, create=False))
    for path in (settings, choices_file(), *(() if keep_menu_entry else (app_file, *personal_extras()))):
        if path.is_file() and not path.is_symlink():
            path.unlink()
    if keep_menu_entry:
        refresh_handler(update_cache=False)
    for warning in refresh_kde_cache():
        print(f"Warning: {warning}", file=sys.stderr)


def refresh_handler(*, update_cache: bool = True) -> None:
    """Bring this account's own SmartTar menu entry up to date after an update of SmartTar."""
    app_file = application_dir() / DESKTOP_ID
    try:
        fields, count = desktop_fields(app_file)
        command = fields.get("Exec", "")
        ours = command == handler_exec(Path(__file__).resolve()) and count == 1
        if ours and app_file.read_text(encoding="utf-8") != "\n".join(handler_fields(command, all_types=all_types_selected())) + "\n":
            write_desktop_file(app_file, "SmartTar", command, handler=True, replace=True)
            if update_cache:
                refresh_kde_cache()
    except (OSError, ValueError, SmartTarError):
        pass  # A missing or customized entry is left alone.


def refresh_launchers(old_command: str) -> None:
    """Point the Remove action of installed apps at the command that is in use now."""
    for app in installed_apps():
        try:
            if not app.launcher.is_symlink() and f"Exec={old_command} --remove " in app.launcher.read_text(encoding="utf-8"):
                write_launcher(app.folder, app.record, app.launcher, replace=True)
        except (OSError, ValueError, KeyError, SmartTarError):
            continue


def personal_extras() -> tuple[Path, Path]:
    """The icon and the right-click action of a manual installation. The system package has its own."""
    return (
        data_home() / "icons/hicolor/scalable/apps" / f"{ICON_NAME}.svg",
        data_home() / "kio/servicemenus/smarttar.desktop",
    )


def write_personal_extras(script_path: Path) -> None:
    icon, action = personal_extras()
    _write_file(icon, SMARTTAR_ICON, ".smarttar-icon-", True)
    # KDE only trusts right-click actions in a personal folder when the file is executable.
    _write_file(action, right_click_action(smarttar_command(script_path)), ".smarttar-action-", True, mode=0o755)


def right_click_action(command: str) -> str:
    return "\n".join((
        "[Desktop Entry]",
        "Type=Service",
        "X-KDE-ServiceTypes=KonqPopupMenu/Plugin",
        f"MimeType={';'.join(ALL_MIME_TYPES)};",
        "Actions=installWithSmartTar;",
        "X-KDE-Priority=TopLevel",
        "X-KDE-RequiredNumberOfUrls=1",
        "",
        "[Desktop Action installWithSmartTar]",
        "Name=Install with SmartTar",
        f"Icon={ICON_NAME}",
        f"Exec={command} %f",
        "",
    ))


SMARTTAR_ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <title>SmartTar</title>
  <rect x="3.750" y="3.750" width="56.500" height="56.500" rx="11" fill="#202522" stroke="#5c635f" stroke-width="1.500"/>
  <path d="M12 36h9.500l4.500 7.500h12l4.500-7.500H52v12a4 4 0 0 1-4 4H16a4 4 0 0 1-4-4z" fill="#e5e5e5"/>
  <path d="M27.500 11h9v13.500H45L32 38.500 19 24.500h8.500z" fill="#00a950"/>
</svg>
"""


def desktop_fields(path: Path) -> tuple[dict[str, str], int]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise SmartTarError("The SmartTar handler is missing or is not a small regular file.")
    fields = {}
    exec_count = 0
    section = False
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped == "[Desktop Entry]"
        elif section and "=" in line and not stripped.startswith("#"):
            key, value = line.split("=", 1)
            fields[key.strip()] = value
            exec_count += key.strip() == "Exec"
    return fields, exec_count


def migrate_to_package() -> bool:
    require_desktop_user()
    if not package_installed() or not SYSTEM_DESKTOP.is_file():
        raise SmartTarError("Install the SmartTar system package before migrating this account.")
    legacy = data_home() / "smarttar" / "smarttar.py"
    app_file = application_dir() / DESKTOP_ID
    settings = association_settings()
    if not any(path.exists() or path.is_symlink() for path in (legacy, app_file, settings)):
        return configure_association(SYSTEM_SCRIPT)

    old_handler = None
    old_handler_mode = 0o644
    old_handler_fingerprint = None
    if app_file.exists() or app_file.is_symlink():
        fields, exec_count = desktop_fields(app_file)
        previous_exec = f"python3 {desktop_quote(str(legacy))} %f"
        if exec_count != 1 or fields.get("Type") != "Application" or fields.get("Exec") not in (previous_exec, f"{SYSTEM_COMMAND} %f"):
            raise SmartTarError("The existing SmartTar handler was customized. Keep it backed up and review it before migrating.")
        old_handler = app_file.read_bytes()
        old_handler_mode = app_file.stat().st_mode & 0o777
        old_handler_fingerprint = _file_fingerprint(app_file.stat())

    backup_directory = None
    backup_path = None
    legacy_fingerprint = None
    if legacy.exists() or legacy.is_symlink():
        details = legacy.lstat()
        if not stat.S_ISREG(details.st_mode) or details.st_uid != os.geteuid():
            raise SmartTarError("The legacy SmartTar program is not a regular file owned by this account.")
        legacy_fingerprint = _file_fingerprint(details)
        backup_root = legacy.parent / "legacy-backups"
        if backup_root.is_symlink() or (backup_root.exists() and not backup_root.is_dir()):
            raise SmartTarError("The legacy backup location is not a regular directory.")
        backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        backup_directory = Path(tempfile.mkdtemp(prefix=f"v{VERSION}-", dir=backup_root))
        backup_path = backup_directory / "smarttar.py"

    handler_replaced = False
    replacement_fingerprint = None
    try:
        if old_handler_fingerprint is not None and _file_fingerprint(app_file.lstat()) != old_handler_fingerprint:
            raise SmartTarError("The SmartTar handler changed during migration. Try again.")
        if old_handler is None and (app_file.exists() or app_file.is_symlink()):
            raise SmartTarError("A SmartTar handler appeared during migration. Try again.")
        write_desktop_file(app_file, "SmartTar", f"{SYSTEM_COMMAND} %f", handler=True, replace=True)
        handler_replaced = True
        replacement_fingerprint = _file_fingerprint(app_file.lstat())
        if backup_path is not None:
            if _file_fingerprint(legacy.lstat()) != legacy_fingerprint:
                raise SmartTarError("The legacy SmartTar program changed during migration. Try again.")
            legacy.rename(backup_path)
    except Exception:
        if handler_replaced:
            try:
                unchanged = replacement_fingerprint is not None and _file_fingerprint(app_file.lstat()) == replacement_fingerprint
            except FileNotFoundError:
                unchanged = False
            if unchanged:
                if old_handler is None:
                    app_file.unlink()
                else:
                    descriptor, temporary = tempfile.mkstemp(prefix=".smarttar-restore-", dir=app_file.parent)
                    try:
                        with os.fdopen(descriptor, "wb") as stream:
                            stream.write(old_handler)
                        os.chmod(temporary, old_handler_mode)
                        os.replace(temporary, app_file)
                    finally:
                        if os.path.exists(temporary):
                            os.unlink(temporary)
            else:
                print("Warning: The handler changed again during migration. Its latest state was left untouched.", file=sys.stderr)
        if backup_directory is not None and not any(backup_directory.iterdir()):
            backup_directory.rmdir()
        raise
    for path in personal_extras():
        # The package brings its own icon and right-click action.
        if path.is_file() and not path.is_symlink():
            path.unlink()
    refresh_launchers(f"python3 {desktop_quote(str(legacy))}")
    if backup_path is not None:
        print(f"Previous SmartTar program saved at: {backup_path}")
    print("Existing file-opening preferences and installed applications were kept.")
    for warning in refresh_kde_cache():
        print(f"Warning: {warning}", file=sys.stderr)
    return True


# Windows. KDialog draws them, so they look like the rest of the desktop.


def rich(text: str) -> str:
    """Escape text for a window, because file names can contain anything."""
    return html.escape(text, quote=False).replace("\\", "&#92;")


def page(title: str, *paragraphs: str) -> str:
    """Lay out a window text with a bold first line and short lines below it."""
    parts = [f"<b>{rich(title)}</b>"]
    for paragraph in paragraphs:
        if paragraph:
            parts.append("<br>".join(rich(line) for part in paragraph.split("\n") for line in textwrap.wrap(part, 66, break_long_words=True)))
    return "<br><br>".join(parts)


def dialog(*args: str) -> subprocess.CompletedProcess[str]:
    if shutil.which("kdialog") is None:
        raise SmartTarError("kdialog is not installed. Install it with sudo pacman -S kdialog.")
    result = run_command("kdialog", "--title", "SmartTar", *args)
    if result.returncode not in (0, 1, 2):  # KDialog also returns 2 when a window is closed with Escape or its X button.
        raise SmartTarError("KDE dialog failed: " + (result.stderr.strip() or f"exit {result.returncode}"))
    return result


def ask(text: str, yes: str, no: str = "", cancel: str = "Cancel", *, warning: bool = False) -> str:
    """Show a question with one, two or three buttons. Returns yes, no or cancel."""
    labels = ["--yes-label", yes.replace("&", "&&"), "--no-label", (no or cancel).replace("&", "&&")]
    kind = "--warningyesno" if warning else "--yesno"
    if no:
        labels.extend(("--cancel-label", cancel))
        kind += "cancel"
    code = dialog(*labels, kind, text).returncode
    return "yes" if code == 0 else "no" if no and code == 1 else "cancel"


def notify(message: str, kind: str = "msgbox", details: str = "") -> None:
    """Show a message. The kind is msgbox, sorry or error, which only changes the picture."""
    if details:
        dialog("--detailedsorry", message, details)
    else:
        dialog("--" + kind, message)


def choose(prompt: str, options: list[tuple[str, str]]) -> str | None:
    """Show a list and return the key of the chosen line. The first line is selected already."""
    height = 150 + 28 * len(options) + 18 * prompt.count("<br>")
    args = ["--geometry", f"520x{min(height, 560)}", "--default", options[0][1], "--menu", prompt]
    for key, label in options:
        args.extend((key, label))
    result = dialog(*args)
    return result.stdout.strip() if result.returncode == 0 else None


def show_problem(exc: Exception) -> None:
    text, details = explain_error(exc)
    notify(text, "sorry" if getattr(exc, "hint", "") else "error", details)


def explain_error(exc: Exception) -> tuple[str, str]:
    """Turn a technical problem into a window text. The exact message stays available as details."""
    message = str(exc)
    hint = getattr(exc, "hint", "")
    if isinstance(exc, FileNotFoundError):
        return page("This file is not there any more", "It may have been moved or deleted. Download it again."), message
    if isinstance(exc, PermissionError):
        return page("SmartTar is not allowed to open this file", "Copy it to your Downloads folder and try again."), message
    if message.startswith("Not enough free disk space"):
        return page("There is not enough free space", message.partition(". ")[2], hint), ""
    if getattr(exc, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
        return page("There is not enough free space", "Delete files that you no longer need, empty the Trash and try again. Nothing was installed."), message
    if isinstance(exc, OSError):
        return page("SmartTar could not finish this step", "Nothing was installed. Try again, or restart your computer first."), message
    if re.search(r"AppImage (?:header|format)|AppImage is incomplete", message):
        return page("This AppImage is damaged or not complete", "Download the file again and wait until your browser says that it is finished.",
                    "If that does not help, it may be a very old AppImage. Look for a newer version on the app's website."), message
    if "processor type" in message:
        return page("This download is for another type of computer", f"Go back to the download page and choose the version for {architecture_words(host_architecture())}."), message
    if "changed" in message:
        return page("The file changed while SmartTar was working with it", "Wait until the download is finished, then open it again."), message
    if message.startswith("Control characters"):
        return page("This file has an unusual name", "Give it a simple name with a right-click on Rename, then open it again."), message
    if re.search(r"executable|extraction|filesystem", message):
        return page("SmartTar could not finish this step", "Nothing was installed. Open the download again."), message
    if message.startswith("Archive contains no"):
        return page("There is nothing inside this download", "Download it again, or look for another file on the website."), message
    if "regular file" in message or message.startswith("Cannot open AppImage"):
        return page("SmartTar cannot open this kind of file", "Choose the file that you downloaded, not a folder or a shortcut to it."), message
    if message.startswith(("Cannot read archive", "Incomplete archive")):
        return page("This download is damaged or not complete", "Download the file again and wait until your browser says that it is finished."), message
    if re.search(r"GiB|MiB|100,000|resource limit|entry limit|too many", message):
        return page("This download is too large for SmartTar", "Your archive app may be able to open it."), message
    if re.search(r"(?i)link|traversal|unsafe|sparse|special|duplicate|component|used as a directory|cannot replace|4096|nested too", message) and not hint:
        return page("SmartTar stopped to protect your files", "This download is packed in an unusual way that SmartTar does not trust. Nothing was changed.",
                    "Download it again from the app's own website. If this keeps happening, your archive app may still be able to open it."), message
    return page(message, hint), ""


class Progress:
    """A progress window that only appears when something takes more than a moment."""

    delay = 0.7

    def __init__(self, text: str, can_cancel: bool = True):
        self.text = text
        self.can_cancel = can_cancel
        self.started = time.monotonic()
        self.next_update = 0.0
        self.window: list[str] = []
        self.failed = False
        self.shown = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.window:
            self._send("close")
            self.window = []

    def __call__(self, done: int = 0, total: int = 0) -> None:
        now = time.monotonic()
        if self.failed or now < self.next_update or now - self.started < self.delay:
            return
        self.next_update = now + 0.25
        if not self.window and not self._open(total):
            self.failed = True
            return
        percent = min(99, done * 100 // total) if total else None
        if percent is not None and percent != self.shown:
            self._send("value", percent)
            self.shown = percent
        if self.can_cancel:
            answer = self._send("wasCancelled")
            if answer is None or "true" in answer:
                raise Cancelled()

    def _open(self, total: int) -> bool:
        try:
            result = run_command("kdialog", "--title", "SmartTar", "--progressbar", self.text, "100" if total else "0")
        except (OSError, SmartTarError):
            return False
        window = result.stdout.split()
        if result.returncode or len(window) != 2 or not re.fullmatch(r"[\w.-]+", window[0]):
            return False
        self.window = window
        if self.can_cancel and self._send("showCancelButton", True) is None:
            self.window = []
            return False
        return True

    def _send(self, action: str, value=None) -> str | None:
        """Talk to the progress window over D-Bus with the small tools every desktop has."""
        service, path = self.window
        interface = "org.kde.kdialog.ProgressDialog"
        if shutil.which("busctl"):
            command = ["busctl", "--user", "call", service, path, interface, action]
            if action == "value":
                command = ["busctl", "--user", "set-property", service, path, interface, "value", "i", str(value)]
            elif value is not None:
                command.extend(("b", "true"))
        else:
            command = ["dbus-send", "--session", "--print-reply", f"--dest={service}", path, f"{interface}.{action}"]
            if action == "value":
                command[-1:] = ["org.freedesktop.DBus.Properties.Set", f"string:{interface}", "string:value", f"variant:int32:{value}"]
            elif value is not None:
                command.append("boolean:true")
        try:
            result = run_command(*command)
        except (OSError, SmartTarError):
            return None
        return result.stdout if result.returncode == 0 else None


def run_with_progress(command: list[str], text: str, can_cancel: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a system tool and keep a progress window open meanwhile."""
    with tempfile.TemporaryFile() as log, Progress(text, can_cancel) as progress:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=dict(os.environ, LC_ALL="C.UTF-8"))
        try:
            while process.poll() is None:
                time.sleep(0.1)
                progress()
        except Cancelled:
            process.terminate()
            process.wait()
            raise
        log.seek(0)
        return subprocess.CompletedProcess(command, process.returncode, log.read().decode("utf-8", errors="replace"), "")


def open_in_browser(address: str) -> None:
    subprocess.Popen(["xdg-open", address], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


FLATHUB_NAMES = {"steam-tool": "ProtonUp-Qt"}


def look_on_flathub(name: str) -> None:
    open_in_browser("https://flathub.org/apps/search?q=" + urllib.parse.quote(name))


def show_folder(folder: Path) -> None:
    open_in_browser(str(folder))


def archive_app() -> tuple[str, list[str]] | None:
    """The app that opened ZIP files before SmartTar, normally Ark."""
    names = []
    try:
        saved = json.loads(association_settings().read_text(encoding="utf-8"))
        names.append(saved.get("types", {}).get(ZIP_MIME_TYPE, {}).get("previous_default", ""))
        names.append(saved.get("previous_default", ""))
    except (OSError, ValueError, AttributeError):
        pass
    for name in (*names, "org.kde.ark.desktop"):
        if not isinstance(name, str) or not name or name == DESKTOP_ID or "/" in name:
            continue
        for folder in data_folders():
            try:
                fields, count = desktop_fields(folder / "applications" / name)
            except (OSError, ValueError, SmartTarError):
                continue
            words = split_exec(fields.get("Exec", ""))
            if count == 1 and words and shutil.which(words[0]):
                return plain_text(fields.get("Name", "") or "your archive app", 40), words
    for program, label in (("ark", "Ark"), ("file-roller", "Archive Manager"), ("engrampa", "Engrampa"), ("xarchiver", "Xarchiver")):
        if shutil.which(program):
            return label, [program, "%f"]
    return None


def open_with_archive_app(path: Path) -> bool:
    found = archive_app()
    if found is None:
        return False
    words = [str(path) if word in ("%f", "%F", "%u", "%U") else word.replace("%%", "%") for word in found[1] if word not in ("%i", "%c", "%k")]
    if str(path) not in words:
        words.append(str(path))
    subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True


# System packages. These steps always ask first and need the administrator password.


def can_install_packages() -> bool:
    if shutil.which("pacman") is None or shutil.which("pkexec") is None:
        return False
    try:
        return not os.statvfs("/usr").f_flag & os.ST_RDONLY  # SteamOS keeps its system files read-only.
    except OSError:
        return False


def system_package(name: str) -> str:
    """Return the description of a package that the system's own software source offers."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9@._+-]*", name) or shutil.which("pacman") is None:
        return ""
    try:
        result = run_command("pacman", "-Si", name)
    except (OSError, SmartTarError):
        return ""
    match = re.search(r"(?m)^Description\s*:\s*(.+)$", result.stdout) if result.returncode == 0 else None
    return plain_text(match.group(1), 120) if match else ""


def install_packages(packages: list[str], text: str) -> bool:
    """Install packages with the normal system tool. Returns False when it did not work."""
    # Stopping a package installation halfway is a bad idea, so this step has no Cancel button.
    result = run_with_progress(["pkexec", "/usr/bin/pacman", "-S", "--needed", "--noconfirm", *packages], text, can_cancel=False)
    return report_system_step(result)


def report_system_step(result: subprocess.CompletedProcess[str]) -> bool:
    if result.returncode == 0:
        return True
    if result.returncode in (126, 127):
        notify(page("Nothing was installed", "The password window was closed, or the password was not accepted."))
        return False
    advice = "Install your normal system updates first, then try again." if re.search(r"404|failed retrieving|could not satisfy|conflict", result.stdout) else ""
    notify(page("Your system could not finish this step", advice or "The details below show what your system reported."), details=result.stdout[-3000:].strip() or "No details were given.")
    return False


# Packages of Arch Linux and CachyOS for libraries that apps often need, checked in December 2026
LIBRARY_PACKAGES = {
    "alsa-lib": "libasound.so.2", "at-spi2-core": "libatk-1.0.so.0 libatk-bridge-2.0.so.0 libatspi.so.0", "ayatana-ido": "libayatana-ido3-0.4.so.0",
    "dbus-glib": "libdbus-glib-1.so.2", "freeglut": "libglut.so.3", "fuse2": "libfuse.so.2", "glfw": "libglfw.so.3", "glu": "libGLU.so.1",
    "gst-plugins-base-libs": "libgstapp-1.0.so.0 libgstaudio-1.0.so.0 libgstgl-1.0.so.0 libgstpbutils-1.0.so.0 libgstvideo-1.0.so.0",
    "gstreamer": "libgstreamer-1.0.so.0 libgstbase-1.0.so.0", "gtk3": "libgtk-3.so.0 libgdk-3.so.0", "gtk4": "libgtk-4.so.1", "hunspell": "libhunspell-1.7.so.0",
    "libappindicator": "libappindicator3.so.1", "libayatana-appindicator": "libayatana-appindicator3.so.1", "libayatana-indicator": "libayatana-indicator3.so.7",
    "libc++": "libc++.so.1", "libc++abi": "libc++abi.so.1", "libcups": "libcups.so.2", "libdbusmenu-glib": "libdbusmenu-glib.so.4",
    "libdbusmenu-gtk3": "libdbusmenu-gtk3.so.4", "libdecor": "libdecor-0.so.0", "libidn": "libidn.so.12", "libindicator": "libindicator3.so.7",
    "libnotify": "libnotify.so.4", "libpulse": "libpulse.so.0 libpulse-simple.so.0", "libsecret": "libsecret-1.so.0", "libspeechd": "libspeechd.so.2",
    "libusb-compat": "libusb-0.1.so.4", "libxcb": "libxcb-xinerama.so.0", "libxcrypt-compat": "libcrypt.so.1", "libxkbfile": "libxkbfile.so.1",
    "luajit": "libluajit-5.1.so.2", "mesa": "libgbm.so.1", "minizip": "libminizip.so.1", "mpv": "libmpv.so.2", "nspr": "libnspr4.so",
    "nss": "libnss3.so libnssutil3.so libsmime3.so libssl3.so", "ocl-icd": "libOpenCL.so.1", "onetbb": "libtbb.so.12", "openal": "libopenal.so.1",
    "opusfile": "libopusfile.so.0", "physfs": "libphysfs.so.1", "pipewire-jack": "libjack.so.0", "sdl12-compat": "libSDL-1.2.so.0", "sdl2-compat": "libSDL2-2.0.so.0",
    "sdl2_gfx": "libSDL2_gfx-1.0.so.0", "sdl2_image": "libSDL2_image-2.0.so.0", "sdl2_mixer": "libSDL2_mixer-2.0.so.0", "sdl2_net": "libSDL2_net-2.0.so.0",
    "sdl2_ttf": "libSDL2_ttf-2.0.so.0", "sdl3": "libSDL3.so.0", "sdl3_image": "libSDL3_image.so.0", "sdl3_ttf": "libSDL3_ttf.so.0", "v4l-utils": "libv4l2.so.0",
    "webkit2gtk-4.1": "libwebkit2gtk-4.1.so.0 libjavascriptcoregtk-4.1.so.0", "xcb-util": "libxcb-util.so.1", "xcb-util-cursor": "libxcb-cursor.so.0",
    "xcb-util-image": "libxcb-image.so.0", "xcb-util-keysyms": "libxcb-keysyms.so.1", "xcb-util-renderutil": "libxcb-render-util.so.0",
    "xcb-util-wm": "libxcb-icccm.so.4 libxcb-ewmh.so.2",
}
QT_PARTS = {
    "Svg": "svg", "X11Extras": "x11extras", "Multimedia": "multimedia", "Qml": "declarative", "Quick": "declarative", "Script": "script", "SerialPort": "serialport",
    "XmlPatterns": "xmlpatterns", "WebEngine": "webengine", "WebChannel": "webchannel", "WebSockets": "websockets", "Core5Compat": "5compat", "Charts": "charts",
}


def package_with(library: str) -> str:
    """Name the system package that holds a library, such as gtk3 for libgtk-3.so.0."""
    name = next((package for package, libraries in LIBRARY_PACKAGES.items() if library in libraries.split()), "")
    if not name and (match := re.fullmatch(r"libX([A-Za-z0-9]+)\.so\.\d+", library)):
        name = "libx" + match[1].lower()
    if not name and (match := re.match(r"libQt([56])([A-Z]\w*)\.so\.\1$", library)):
        name = f"qt{match[1]}-" + next((part for word, part in QT_PARTS.items() if match[2].startswith(word)), "base")
    if name and system_package(name):
        return name
    # Many packages also say which libraries they bring. This only asks and never installs anything.
    match = re.fullmatch(r"([A-Za-z0-9_][\w.+-]*\.so)\.([\d.]+)", library)
    if match is None or shutil.which("pacman") is None:
        return ""
    try:
        result = run_command("pacman", "-Spdd", "--print-format", "%n", f"{match[1]}={match[2]}-64")
    except (OSError, SmartTarError):
        return ""
    found = result.stdout.split()
    return found[0] if result.returncode == 0 and len(found) == 1 and re.fullmatch(r"[a-z0-9][a-z0-9@._+-]*", found[0]) else ""


def packages_for(libraries: list[str]) -> tuple[list[str], list[str]]:
    """Find the system packages that bring missing libraries, and list the libraries that no package has."""
    found = {library: package_with(library) for library in libraries}
    return list(dict.fromkeys(name for name in found.values() if name)), [library for library, name in found.items() if not name]


# What happens when a download is opened


GOOD_DOWNLOADS = "Downloads that work well end in .AppImage, .flatpakref, .tar.gz, .tar.xz or .deb."
ADVICE = {
    "windows": ("This is a Windows program", "It was made for Windows, so it cannot be installed on Linux the normal way.",
                "Go back to the website and look for a Linux version. " + GOOD_DOWNLOADS + " If there is none, the Flathub app store may have the app or a similar one."),
    "mac": ("This is a Mac app", "It was made for Apple computers, so it does not work on Linux.",
            "Go back to the website and look for a Linux version. " + GOOD_DOWNLOADS),
    "iphone": ("This is an iPhone app", "It only works on Apple phones and tablets.", "Look for a Linux version on the app's website or on Flathub."),
    "android": ("This is an Android app", "It was made for phones and tablets, so it cannot be installed here.", "Look for a Linux version on the app's website or on Flathub."),
    "snap": ("This is a Snap package", "Your system does not use Snap packages.", "Most apps also come in another form. " + GOOD_DOWNLOADS),
    "disc-image": ("This is a disc image", "It is a copy of a whole disc. Disc images are often used to install an operating system from a USB stick.",
                   "To put it on a USB stick, use ISO Image Writer from KDE. To look inside, open it with your archive app."),
    "web-page": ("This is a web page, not an app", "The website sent a page instead of the file. That happens when you need to sign in or choose a download server first.",
                 "Go back to the website and download the app again."),
    "empty": ("This file is empty", "The download did not work. Download it again and wait until your browser says that it is finished."),
    "extra-file": ("This is only a small extra file", "Websites offer it next to the real download, to check or update that one. It is not the app.",
                   "Go back to the download page and take the larger file with almost the same name."),
    "torrent": ("This is a torrent, not the app itself", "It only tells a torrent app where to get the real file.", "Go back to the website and look for a direct download."),
    "unknown": ("SmartTar does not know this kind of file", GOOD_DOWNLOADS + " Check that you picked the Linux version."),
    "steam-tool": ("This is an add-on for Steam, not an app", "It helps Steam to run Windows games.",
                   "The easiest way to add it is the app ProtonUp-Qt from Flathub. It puts the files in the right place for you."),
    "source": ("This is source code, not a ready-to-use app", "Developers use these files to build the app. Most people need a different file.",
               "Go back to the download page and choose a file with Linux in its name. " + GOOD_DOWNLOADS + " On GitHub, look under Releases and skip the files called Source code."),
    "pkgbuild": ("This is a build recipe, not a ready-to-use app", "It contains a PKGBUILD, which developers use to build a package for Arch Linux and CachyOS.",
                 "Look for the app in your software manager or on Flathub first."),
}


def folder_words(path: Path) -> str:
    """Show a folder the way people know it, such as Downloads."""
    try:
        return str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def open_download(path: Path, *, inside: str = "") -> None:
    """Look at a download and offer what fits. This is what a double-click does."""
    path = path.expanduser().absolute()
    if path.is_dir():
        raise SmartTarError("This is a folder.", "Choose the file that you downloaded.")
    lowered = path.name.lower()
    if lowered.endswith(UNFINISHED_SUFFIXES):
        raise SmartTarError("This download is not finished yet.", "Wait until your browser is done. Then open the finished file.")
    named_appimage = lowered.endswith(".appimage")
    if not named_appimage:
        path = path.resolve(strict=True)
    with _open_regular(path) as (raw, _):
        container = container_of(raw, path.name)
        raw.seek(0)
        header = raw.read(64)
    if named_appimage and container not in ("empty", "web-page"):
        offer_single_file(inspect_appimage(path))
    elif container == "elf":
        if header[8:10] == APPIMAGE_MARK:
            offer_single_file(inspect_appimage(path, any_name=True))
        elif is_installer(path.name):
            offer_installer(path)
        else:
            offer_single_file(inspect_program(path))
    elif container == "script" or lowered.endswith((".sh", ".run", ".bundle")):
        offer_installer(path)
    elif container in ("flatpakref", "flatpakrepo", "flatpak") or lowered.endswith(".flatpak"):
        offer_flatpak(path, container)
    elif container in (*COMPRESSED, "tar", "zip", "deb", "rpm", "7z", "rar", "other-archive"):
        if container == "zip" and not inside and not worth_a_closer_look(path) and open_with_archive_app(path):
            return
        with Progress(f"Checking {plain_text(path.name, 60)}") as progress:
            info = inspect_archive(path, progress)
        offer_archive(info, inside=inside)
    else:
        kind = {"msi": "windows"}.get(container, container)
        if lowered.endswith((".exe", ".msi", ".msix", ".appx")) and kind == "unknown":
            kind = "windows"
        show_advice(kind if kind in ADVICE else "unknown", path)


def worth_a_closer_look(path: Path) -> bool:
    """Decide from the file list alone whether a ZIP file may hold an app.

    Ordinary ZIP files go straight to the archive app, as if SmartTar was not there.
    """
    try:
        with _open_regular(path.resolve(strict=True)) as (raw, _):
            members = _ZipMembers(raw)
            items = members.archive.infolist()
            names = [item.filename.replace("\\", "/") for item in items if not item.is_dir()]
            tops = {name.split("/")[0] for name in names if not name.startswith("__MACOSX")}
            top = next(iter(tops)) + "/" if len(tops) == 1 else ""
            looks = 0
            for item, name in zip([item for item in items if not item.is_dir()], names):
                inner = name[len(top):] if name.startswith(top) else name
                lowered = inner.lower()
                depth = inner.count("/")
                if depth <= 1 and (lowered.endswith((*NESTED_SUFFIXES, ".exe", ".msi", ".dmg", ".pkg", ".apk", ".sh", ".x86_64")) or posixpath.basename(lowered) in SOURCE_FILES | {"pkgbuild", "install"}):
                    if not lowered.endswith(".zip") and not (lowered.endswith((".tar", ".jar")) and len(names) > 12):
                        return True
                if ".app/Contents/MacOS/" in name or name in ("AndroidManifest.xml", "AppxManifest.xml", "META-INF/MANIFEST.MF"):
                    return True
                if depth <= 4 and (item.external_attr >> 16 & 0o111 or "." not in posixpath.basename(inner)) and item.file_size >= 64 and looks < 2000:
                    looks += 1
                    with members.archive.open(item) as stream:
                        if stream.read(4) == b"\x7fELF":
                            return True
    except PasswordNeeded:
        return False
    except (OSError, SmartTarError, ValueError, RuntimeError, *DECODE_ERRORS):
        return True
    return False


def offer_archive(info: Inspection, *, inside: str = "") -> None:
    if info.binaries:
        offer_app(info)
    elif info.kind == "java":
        offer_single_file(inspect_java(info))
    elif info.kind == "arch-package":
        offer_system_package(info)
    elif info.kind == "nested":
        offer_nested(info)
    elif info.kind in ("deb", "rpm", "package-set"):
        explain_package(info)
    elif info.kind == "theme":
        explain_theme(info)
    elif info.kind == "java-itself":
        explain_java(info)
    elif info.kind == "fonts":
        offer_unpack(info, title="These are fonts, not an app", note="SmartTar can put them in a new folder for you. After that, double-click a font there and choose Install.")
    elif info.kind == "other-computer":
        explain_other_computer(info.architecture, info.archive)
    elif info.kind == "install-script":
        offer_unpack(info, installer=True)
    elif info.kind == "android-studio":
        offer_unpack(info, title="This version of Android Studio is not supported", note="SmartTar could not find the program that starts it. It may be made for another type of computer.")
    elif info.kind in ADVICE:
        show_advice(info.kind, info.archive, info)
    elif info.container == "zip" and not inside and open_with_archive_app(info.archive):
        return
    else:
        offer_unpack(info)


def show_advice(kind: str, path: Path, info: Inspection | None = None) -> None:
    title, *paragraphs = ADVICE[kind]
    name = FLATHUB_NAMES.get(kind) or guess_name(path.name)
    text = page(title, plain_text(path.name, 60), *paragraphs)
    wine = shutil.which("wine") if kind == "windows" and path.suffix.lower() in (".exe", ".msi") else None
    while True:
        if kind in ("empty", "web-page", "extra-file", "torrent"):
            notify(text)
            return
        if info is not None:
            answer = ask(text, "Look on Flathub", "More options", "Close")
            if answer == "no":
                if not archive_options(info):
                    continue
                return
        elif wine:
            answer = ask(text, "Look on Flathub", "Open with Wine", "Close")
            if answer == "no":
                subprocess.Popen([wine, "start", "/unix", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        elif kind == "disc-image" and archive_app():
            answer = "cancel"
            if ask(text, f"Open with {archive_app()[0]}", cancel="Close") == "yes":
                open_with_archive_app(path)
        else:
            answer = ask(text, "Look on Flathub", cancel="Close")
        if answer == "yes":
            look_on_flathub(name)
        return


def explain_other_computer(architecture: str, path: Path) -> None:
    host = host_architecture()
    text = page(
        "This download is for another type of computer", plain_text(path.name, 60),
        f"It was made for {architecture_words(architecture)}.",
        f"Go back to the download page and choose the version for {architecture_words(host)}.",
    )
    notify(text)


def explain_package(info: Inspection) -> None:
    """A DEB or RPM package that needs to be part of the whole system."""
    facts = info.facts
    name = facts.get("name") or guess_name(info.archive.name)
    other = "Ubuntu or Debian" if info.kind == "deb" else "Fedora or openSUSE"
    reason = f"This package was made to become a part of {other}. It needs places in the system that SmartTar does not touch."
    if info.kind == "package-set":
        reason = "The app is split into many packages here. They only fit together on systems such as Ubuntu, Debian or Fedora."
    offered = system_package_for(name, facts.get("package", ""))
    text = page(
        f"{name} cannot be installed from this file", reason,
        f"Good news: your own system offers it as {offered[0]}. {offered[1]}" if offered else "Look for another version on its website or on Flathub. Files that end in .AppImage, .flatpakref or .tar.xz work best.",
    )
    while True:
        answer = ask(text, f"Install {offered[0]}" if offered else "Look on Flathub", "More options", "Close")
        if answer == "yes" and offered:
            install_from_system(name, offered[0])
        elif answer == "yes":
            look_on_flathub(name)
        elif answer == "no" and not archive_options(info):
            continue
        return


def explain_theme(info: Inspection) -> None:
    """Icon sets and other looks are added in System Settings, not installed like an app."""
    settings = shutil.which("systemsettings") or shutil.which("systemsettings5")
    title = "This is a theme or icon set, not an app"
    note = "Add it in System Settings under Colors & Themes. Look for the button Install from File there and choose this download. You do not need to unpack it."
    if settings is None:
        offer_unpack(info, title=title, note=note)
        return
    text = page(title, plain_text(info.archive.name, 60), note)
    while True:
        answer = ask(text, "Open System Settings", "More options")
        if answer == "no" and not archive_options(info):
            continue
        if answer == "yes":
            subprocess.Popen([settings], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return


def explain_java(info: Inspection) -> None:
    """People download Java because an app needs it. The Java of the system does the same and gets updates."""
    title = "This is Java, not an app"
    if shutil.which("java") is not None:
        offer_unpack(info, title=title, note="Your computer already has Java, so apps that need it should work. You do not need this download. If an app asks for this exact version, SmartTar can put its files in a new folder for you.")
        return
    if not can_install_packages():
        offer_unpack(info, title=title, note="Apps use it in the background. The easiest way to get it is the software manager of your system. SmartTar can also put these files in a new folder for you.")
        return
    text = page(title, "Apps use it in the background. Your system has its own Java, which gets updates together with everything else. SmartTar can install that one now. Your system will ask for your password.")
    while True:
        answer = ask(text, "Install Java", "More options")
        if answer == "no" and not archive_options(info):
            continue
        if answer == "yes" and install_packages(["jre-openjdk"], "Installing Java. Your system asks for your password first."):
            notify(page("Java is installed", "Apps that need Java can use it now."))
        return


# Names of the same app in the software source of Arch Linux, when they differ from the usual name.
SYSTEM_NAMES = {
    "libreoffice": "libreoffice-fresh", "telegram": "telegram-desktop", "signal": "signal-desktop", "element": "element-desktop",
    "obs": "obs-studio", "prism-launcher": "prismlauncher", "vlc-media-player": "vlc", "spotify": "spotify-launcher", "node.js": "nodejs",
    "nextcloud-desktop": "nextcloud-client", "musescore-studio": "musescore", "tor-browser": "torbrowser-launcher", "platform-tools": "android-tools",
    # These come from CachyOS
    "brave": "brave-bin", "brave-browser": "brave-bin", "brave-web-browser": "brave-bin", "etcher": "etcher-bin", "balenaetcher": "etcher-bin",
    "joplin": "joplin-desktop", "parsec": "parsec-bin", "mullvad-browser": "mullvad-browser-bin", "onlyoffice": "onlyoffice-bin", "onlyoffice-desktop-editors": "onlyoffice-bin",
    "ventoy": "ventoy-bin", "vesktop": "vesktop-bin", "zen": "zen-browser-bin", "zen-browser": "zen-browser-bin",
}


def system_package_for(*names: str) -> tuple[str, str] | None:
    """Find the same app in the system's own software source, which keeps it up to date."""
    if not can_install_packages():
        return None
    slugs = [slugify(item) for item in names if item]
    for name in dict.fromkeys(SYSTEM_NAMES.get(slug, slug) for slug in slugs):
        description = system_package(name)
        if description:
            return name, description
    return None


def install_from_system(name: str, package: str) -> bool:
    if not install_packages([package], f"Installing {name}. Your system asks for your password first."):
        return False
    refresh_kde_cache()
    notify(page(f"{name} is installed", "You will find it in your app menu. It gets updates together with the rest of your system."))
    return True


# Installing an app


@dataclass
class Offer:
    """Everything the install window needs to know about one app."""

    path: Path
    details: AppDetails
    size: int
    note: str = ""
    archive: Inspection | None = None
    single: AppImageInspection | None = None
    program: str = ""


def offer_app(info: Inspection) -> None:
    program = info.binaries[0]
    note = ""
    if info.container in ("deb", "rpm"):
        other = "Ubuntu and Debian" if info.container == "deb" else "Fedora and openSUSE"
        note = f"This package was made for {other}. SmartTar unpacks it just for you. Most apps work this way, but some do not."
        if info.facts.get("system"):
            note = f"This package was made for {other}. Some of its parts need to be installed into the system, which SmartTar does not do. It may not work completely."
    run_offer(Offer(info.archive, app_details(info, program), info.expanded_size, note, archive=info, program=program))


def offer_single_file(info: AppImageInspection) -> None:
    name = info.details.name or guess_name(info.image.name)
    details = dataclasses.replace(info.details, name=name, version=info.details.version or guess_version(info.image.name))
    note = ""
    if details.terminal:
        note = "This looks like a tool for the terminal. It has no window of its own, so it will open in a terminal window."
    if info.kind == "java":
        note = "This app needs Java to run."
    run_offer(Offer(info.image, details, info.size, note, single=info))


def compare_versions(new: str, old: str) -> int:
    """Return 1 when new is newer, -1 when it is older, and 0 when that is not clear or they match."""
    left, right = version_parts(new), version_parts(old)
    return 0 if not left or not right else (left > right) - (left < right)


def run_offer(offer: Offer) -> None:
    name = offer.details.name
    version = offer.details.version
    facts = ", ".join(part for part in (f"Version {version}" if version else "", human_size(offer.size)) if part)
    where = f"{facts}\nFrom {plain_text(offer.path.name, 60)}"
    trust = "SmartTar adds it to your app menu. Only install apps from a website that you trust."
    tip = None
    while True:
        installed = installed_apps()
        same = [app for app in installed if app_key(app.name) == app_key(name)]
        current = max(same, key=lambda app: version_parts(app.version), default=None)
        if current is None:
            if tip is None:
                tip = system_package_for(name) or ()
            hint = f"Tip: your system also offers {tip[0]} ({tip[1]}) and keeps it up to date. See More options." if tip else ""
            text, main = page(f"Install {name}?", where, offer.note, trust, hint), "Install"
            if tip and offer.archive is not None and offer.archive.facts.get("system"):
                better = f"Parts of {name} have to be installed into your system, which SmartTar does not do. Your system offers {tip[0]} itself and keeps it up to date, so that is the better choice."
                text, main = page(f"Install {name}?", where, better), "Install it with your system"
        else:
            order = compare_versions(version, current.version)
            if order == 0 and version == current.version:
                text = page(f"{current.title} is already installed", where, "You can open it now, or install it again if it does not work.")
                main = "Open it"
            elif order < 0:
                text = page(f"You already have a newer version of {name}", f"You have version {current.version}. This download is version {version}.")
                main = "Keep the newer one"
            else:
                was = f"You have version {current.version}. " if current.version else ""
                now = f"This download is version {version}." if version else "This download will replace the version that you have now."
                kept = "It saved some files in its own folder. They go to the Trash too, so look there if you miss something." if keeps_own_files(current) else ""
                text, main = page(f"Update {name}?", was + now, "The old version goes to the Trash.", kept, offer.note), "Update"
        answer = ask(text, main, "More options")
        if answer == "cancel":
            return
        if answer == "yes":
            if main == "Open it":
                open_installed(current)
                return
            if main == "Install it with your system":
                if install_from_system(name, tip[0]):
                    return
                continue
            if main == "Keep the newer one" or install_offer(offer, make_plan(offer.details, installed), main == "Update"):
                return
            continue
        action = offer_options(offer, same, main, tip or None)
        if action == "done":
            return
        if action in ("replace", "both"):
            if install_offer(offer, make_plan(offer.details, installed, keep_both=action == "both"), action == "replace" and main == "Update"):
                return


def offer_options(offer: Offer, same: list[InstalledApp], main: str, tip: tuple[str, str] | None) -> str:
    """The list behind More options. Returns what the install window should do next."""
    info = offer.archive
    name = offer.details.name
    labels = {"Install": f"Install {name}", "Update": f"Update {name}", "Open it": "Install it again", "Install it with your system": "Install this download with SmartTar"}
    options = [("replace", labels.get(main, f"Go back to version {offer.details.version}"))]
    if same and main != "Open it":
        options.append(("both", "Install it and keep the other version too"))
    if tip and main != "Install it with your system":
        options.append(("system", f"Install it with your system instead ({tip[0]})"))
    if info is not None and len(info.binaries) > 1:
        options.append(("program", "Choose which program starts the app"))
    if info is not None:
        options.extend(common_options(info))
    options.append(("explain", "What happens when I install this?"))
    while True:
        selection = choose(page(f"What would you like to do with {name}?"), options)
        if selection is None:
            return "back"
        if selection in ("replace", "both"):
            return selection
        if selection == "system":
            return "done" if install_from_system(name, tip[0]) else "back"
        if selection == "program":
            if choose_program(offer):
                return "back"
        elif selection == "explain":
            notify(page(
                f"What happens when you install {name}",
                "SmartTar copies the app into your own home folder and adds it to your app menu. The download stays where it is.",
                "Nothing from the download runs until you open the app yourself. SmartTar cannot check whether an app is safe, so only use websites that you trust.",
                "To remove the app later, open SmartTar from the app menu. You can also right-click the app in the menu.",
            ))
        elif run_common_option(selection, info):
            return "done"


def choose_program(offer: Offer) -> bool:
    info = offer.archive
    selection = choose(page("Which program starts the app?", "The first one is the best guess. If you are not sure, keep it."), [(path, path) for path in info.binaries[:40]])
    if selection not in info.binaries:
        return False
    offer.program = selection
    offer.details = dataclasses.replace(app_details(info, selection), name=offer.details.name, version=offer.details.version)
    offer.archive = dataclasses.replace(info, certain=True)
    return True


def common_options(info: Inspection) -> list[tuple[str, str]]:
    options = [("unpack", "Unpack the files into a folder"), ("contents", "See what is inside")]
    found = archive_app()
    if found:
        options.append(("archive-app", f"Open it with {found[0]}"))
    return options


def run_common_option(selection: str, info: Inspection) -> bool:
    """Run one of the shared options. Returns True when the window is done."""
    if selection == "unpack":
        return unpack_to_chosen_folder(info)
    if selection == "contents":
        show_contents(info)
        return False
    if selection == "archive-app":
        return open_with_archive_app(info.archive)
    return False


def archive_options(info: Inspection) -> bool:
    while True:
        selection = choose(page("What would you like to do with these files?"), common_options(info))
        if selection is None:
            return False
        if run_common_option(selection, info):
            return True


def install_offer(offer: Offer, plan: InstallPlan, update: bool) -> bool:
    """Install the app and offer to open it. Returns False to go back to the install window."""
    info = offer.archive
    if info is not None and not info.certain and not choose_program(offer):
        return False
    for app in plan.replaces:
        while app_is_running(app):
            if ask(page(f"{app.name} is open", "Close it first, so that SmartTar can replace it."), "Try again") != "yes":
                return False
    if not prepare_system(offer):
        return False
    name = plan.details.name
    try:
        with Progress(f"{'Updating' if update else 'Installing'} {name}") as progress:
            if info is not None:
                plan = dataclasses.replace(plan, details=dataclasses.replace(offer.details, name=name))
                folder = install_portable(offer.archive, offer.program, plan=plan, progress=progress)
            else:
                folder = install_appimage(offer.single, plan=plan, progress=progress)
    except Cancelled:
        return False
    refresh_kde_cache()
    app = next(item for item in installed_apps() if item.folder == folder)
    if info is not None:
        offer_missing_parts(app, folder / "payload" / Path(*PurePosixPath(started_program(info, offer.program)).parts))
    text = page(
        f"{app.name} is up to date" if update else f"{app.name} is installed",
        "Open it from your app menu, just like before." if update else "You will find it in your app menu from now on.",
        "You can delete the downloaded file now. To remove the app later, open SmartTar from your app menu.",
    )
    if ask(text, f"Open {app.name}", cancel="Close") == "yes":
        open_installed(app)
    return True


def prepare_system(offer: Offer) -> bool:
    """Offer the few system parts that some kinds of apps need."""
    single = offer.single
    name = offer.details.name
    if single is not None and single.kind == "java" and shutil.which("java") is None:
        if not can_install_packages():
            raise SmartTarError(f"{name} needs Java, which is not installed.", "Install Java with your software manager and try again.")
        if ask(page(f"{name} needs Java", "Java is a free system part that some apps need. SmartTar can install it now. Your system will ask for your password."), "Install Java") != "yes":
            return False
        return install_packages(["jre-openjdk"], "Installing Java. Your system asks for your password first.")
    if single is not None and single.needs_fuse2 and not fuse2_available() and can_install_packages() and system_package("fuse2"):
        text = page(
            f"{name} works best with FUSE 2", "FUSE 2 is a small system part that many AppImages need. SmartTar can install it now. Your system will ask for your password.",
            "You can also continue without it. The app then takes a little longer to open.",
        )
        answer = ask(text, "Install FUSE 2", "Continue without it")
        if answer == "yes":
            install_packages(["fuse2"], "Installing FUSE 2. Your system asks for your password first.")
        return answer != "cancel"
    return True


def offer_missing_parts(app: InstalledApp, program: Path) -> None:
    """Many apps that do not open are only missing a system library. Say so before the first start."""
    missing = missing_libraries(program, app.folder / "payload")
    if not missing:
        return
    packages, unknown = packages_for(missing) if can_install_packages() else ([], missing)
    listed = ", ".join(missing[:4]) + (" and more" if len(missing) > 4 else "")
    if packages:
        text = page(
            f"{app.name} needs {'one more system part' if len(packages) == 1 else 'a few more system parts'}",
            f"It uses {listed}, which this computer does not have yet.",
            f"SmartTar can install {', '.join(packages)} from your system's own software source. Your system will ask for your password.",
            f"Your system does not offer {', '.join(unknown[:4])}, so the app may still not open after that." if unknown else "",
        )
        if ask(text, "Install", cancel="Not now") == "yes":
            install_packages(packages, "Installing system parts. Your system asks for your password first.")
    else:
        notify(page(f"{app.name} may not open", f"It needs {listed}, which this computer does not have.", "The app's website may say which system it needs. The app itself is installed, so you can still try it."))


def open_installed(app: InstalledApp) -> None:
    if not app.launcher.is_file():
        write_launcher(app.folder, dict(app.record, name=app.name), app.launcher)
    problem = start_app(app)
    if problem:
        notify(page(f"{app.name} did not start", why_it_stopped(problem)), details=problem)


def why_it_stopped(problem: str) -> str:
    """Explain the usual reasons that keep a Linux app from starting."""
    library = re.search(r"error while loading shared libraries: ([^\s:]+)", problem)
    if library:
        return f"It needs the system part {library.group(1)}, which this computer does not have. The app's website may say how to get it."
    if re.search(r"(?i)libfuse|fusermount|AppImages require FUSE", problem):
        return "It needs FUSE, a small system part for AppImages. Install fuse2 with your software manager and try again."
    if re.search(r"GLIBC(?:XX)?_[\d.]+' not found", problem):
        return "It needs a newer system. Install your system updates and try again."
    if re.search(r"(?i)exec format error|cannot execute binary|wrong ELF class", problem):
        return "It was made for another type of computer. Download the version for " + architecture_words(host_architecture()) + "."
    if re.search(r"(?i)could not find or load main class|UnsupportedClassVersionError", problem):
        return "It needs a newer version of Java."
    return "It stopped right after it was opened. The details below show what the app reported."


def keeps_own_files(app: InstalledApp) -> bool:
    """Notice apps that store settings or updates inside their own folder."""
    try:
        installed = (app.folder / "smarttar.json").stat().st_mtime + 5
        for count, (folder, _, files) in enumerate(os.walk(app.folder / "payload")):
            if count > 20_000:
                break
            if any(os.lstat(os.path.join(folder, name)).st_mtime > installed for name in files):
                return True
    except OSError:
        pass
    return False


# Unpacking


def free_folder(parent: Path, name: str) -> Path:
    for number in range(1, 1000):
        folder = parent / (name if number == 1 else f"{name} ({number})")
        if not folder.exists() and not folder.is_symlink():
            return folder
    raise SmartTarError("There are too many folders with this name.")


def writable_parent(archive: Path) -> Path:
    """Unpack next to the download, or in Downloads when that place is read-only."""
    return archive.parent if os.access(archive.parent, os.W_OK) else user_folder("DOWNLOAD", "Downloads")


def unpack_name(archive: Path) -> str:
    return plain_text(name_without_suffix(archive.name), 120).strip(". ") or "Unpacked files"


def offer_unpack(info: Inspection, *, installer: bool = False, title: str = "", note: str = "") -> None:
    """Offer the plain files when a download holds no app that SmartTar can install."""
    count = sum(not entry.directory for entry in info.entries)
    target = free_folder(writable_parent(info.archive), unpack_name(info.archive))
    if installer:
        title = title or "This download has its own installer"
        note = "SmartTar can unpack it. After that you can start its installer in a terminal window."
    note = note or "There is no app to install in this download. SmartTar can put the files in a new folder for you."
    text = page(title or f"Unpack {plain_text(info.archive.name, 50)}?", f"{count} {'file' if count == 1 else 'files'}, {human_size(info.expanded_size)}", note, f"New folder: {folder_words(target)}")
    while True:
        answer = ask(text, "Unpack", "More options")
        if answer == "cancel":
            return
        if answer == "yes":
            if unpack_and_show(info, target, installer=installer):
                return
        elif archive_options(info):
            return


def unpack_to_chosen_folder(info: Inspection) -> bool:
    picked = dialog("--getexistingdirectory", str(info.archive.parent))
    if picked.returncode != 0 or not picked.stdout.strip():
        return False
    return unpack_and_show(info, free_folder(Path(picked.stdout.strip()), unpack_name(info.archive)))


def unpack_and_show(info: Inspection, target: Path, *, installer: bool = False) -> bool:
    try:
        with Progress(f"Unpacking {plain_text(info.archive.name, 50)}") as progress:
            unpack_checked(info, target, progress)
    except Cancelled:
        return False
    if installer:
        run_installer(target / Path(*PurePosixPath(info.nested[0]).parts))
        return True
    if ask(page("Your files are ready", f"They are in {folder_words(target)}"), "Open the folder", cancel="Close") == "yes":
        show_folder(target)
    return True


def show_contents(info: Inspection) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", errors="replace", suffix=".txt", prefix="smarttar-", delete=False) as stream:
        temp = Path(stream.name)
        stream.write(f"{info.archive.name}\n{len(info.entries)} items, {human_size(info.expanded_size)} when unpacked\n\n")
        for entry in info.entries:
            size = "folder" if entry.directory else "link" if entry.link_type else human_size(entry.size)
            target = f" -> {entry.link_target}" if entry.link_type else ""
            stream.write(f"{size:>12}  {entry.path}{target}\n")
    try:
        dialog("--geometry", "900x600", "--textbox", str(temp), "900", "600")
    finally:
        temp.unlink(missing_ok=True)


def offer_nested(info: Inspection) -> None:
    """The real download sits inside another archive, for example a DEB package in a ZIP file."""
    names = {posixpath.basename(path): path for path in info.nested}
    chosen = next(iter(names))
    if len(names) > 1:
        chosen = choose(page("Which one would you like to open?", f"{plain_text(info.archive.name, 50)} holds more than one download."), [(name, name) for name in names])
        if chosen is None:
            return
    target = free_folder(writable_parent(info.archive), unpack_name(info.archive))
    text = page(
        f"Open {plain_text(chosen, 50)}?", f"The app is packed inside {plain_text(info.archive.name, 50)}. SmartTar can unpack it and continue from there.",
        f"New folder: {folder_words(target)}",
    )
    while len(names) == 1:
        answer = ask(text, "Continue", "More options")
        if answer == "cancel" or (answer == "no" and archive_options(info)):
            return
        if answer == "yes":
            break
    try:
        with Progress(f"Unpacking {plain_text(info.archive.name, 50)}") as progress:
            unpack_checked(info, target, progress)
    except Cancelled:
        return
    open_download(target / Path(*PurePosixPath(names[chosen]).parts), inside=info.archive.name)


# Installer scripts


def offer_installer(path: Path) -> None:
    if re.match(r"(?i)nvidia-linux", path.name):
        notify(page(
            "Your system already takes care of this", "This is NVIDIA's own driver installer. It gets in the way of the drivers that your system installs and updates by itself.",
            "Use the driver from your system's software source instead."))
        return
    run_installer(path)


def run_installer(path: Path) -> None:
    """Start an installer script in a visible terminal, but only after a clear yes."""
    with path.open("rb") as stream:
        header = stream.read(64)
    found = program_header(header)
    readable = found is None or found[0] == "script"
    text = page(
        f"Start {plain_text(path.name, 50)}?",
        "This file comes from the app's developer and is most likely an installer. SmartTar cannot see what it will change, so only start it if you trust the website it came from.",
        "It opens in a terminal window and may ask you questions there. It does not get your password unless you type it.",
    )
    while True:
        # The button that is selected already is the harmless one.
        answer = ask(text, "Read it first" if readable else "Show the folder", "Start it", warning=True)
        if answer == "cancel":
            return
        if answer == "yes":
            if readable:
                show_script(path)
            else:
                show_folder(path.parent)
            continue
        if found is not None and found[0] == "elf":
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
            words = [str(path)]
        else:
            interpreter = found[1] if found else "sh"
            words = [interpreter if interpreter in SHELLS and shutil.which(interpreter) else "bash" if found is None or interpreter in SHELLS else interpreter, str(path)]
        subprocess.Popen(terminal_command(words), cwd=path.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return


def show_script(path: Path) -> None:
    with path.open("rb") as stream:
        contents = stream.read(256 * 1024)
    text = contents.split(b"\0", 1)[0].decode("utf-8", errors="replace")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".txt", prefix="smarttar-", delete=False) as stream:
        temp = Path(stream.name)
        stream.write(text + ("\n\nThe file continues here with data that is not readable text.\n" if len(contents) == 256 * 1024 or b"\0" in contents else ""))
    try:
        dialog("--geometry", "900x600", "--textbox", str(temp), "900", "600")
    finally:
        temp.unlink(missing_ok=True)


# Packages for the whole system and Flatpak apps


def offer_system_package(info: Inspection) -> None:
    name = info.facts.get("name") or guess_name(info.archive.name)
    version = info.facts.get("version", "")
    if not can_install_packages():
        offer_unpack(info, title="This package is for Arch Linux and CachyOS", note="This computer does not use this kind of package. SmartTar can only unpack its files.")
        return
    made_for = PACKAGE_ARCHITECTURES.get(info.facts.get("arch", ""), "")
    if made_for and made_for != host_architecture():
        explain_other_computer(made_for, info.archive)
        return
    text = page(
        f"Install {name}?", ", ".join(part for part in (f"Version {version}" if version else "", human_size(info.expanded_size)) if part) + f"\nFrom {plain_text(info.archive.name, 60)}",
        "This is a package for Arch Linux and CachyOS. It becomes a part of your whole system, so your system will ask for your password.",
        "Only continue if it comes from a developer that you trust.",
    )
    while True:
        answer = ask(text, "Install", "More options")
        if answer == "cancel":
            return
        if answer == "no":
            if archive_options(info):
                return
            continue
        result = run_with_progress(
            ["pkexec", "/usr/bin/pacman", "-U", "--noconfirm", str(info.archive)],
            f"Installing {name}. Your system asks for your password first.", can_cancel=False,
        )
        if report_system_step(result):
            refresh_kde_cache()
            notify(page(f"{name} is installed", "You will find it in your app menu if it is an app with a window.", "To remove it later, use your system's software manager."))
        return


def flatpak_name(path: Path, container: str) -> tuple[str, str]:
    """Read the name and the ID of the app that a Flathub file points to."""
    app_id = ""
    if container in ("flatpakref", "flatpakrepo"):
        with _open_regular(path) as (raw, _):
            text = raw.read(256 * 1024).decode("utf-8", errors="replace")
        fields = dict(re.findall(r"(?m)^(Name|Title)=(.*)$", text))
        app_id = fields.get("Name", "")
        if container == "flatpakrepo":
            return plain_text(fields.get("Title", "") or guess_name(path.name), 60), slugify(name_without_suffix(path.name)) or "apps"
    app_id = app_id or name_without_suffix(path.name)
    if not re.fullmatch(r"[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*){2,}", app_id):
        return guess_name(path.name), ""
    return guess_name(app_id.rsplit(".", 1)[1]), app_id


def offer_flatpak(path: Path, container: str) -> None:
    name, app_id = flatpak_name(path, container)
    source = container == "flatpakrepo"
    fresh = False
    if shutil.which("flatpak") is None:
        if not can_install_packages():
            raise SmartTarError("This file needs Flatpak, which is not installed.", "Install Flatpak with your software manager and try again.")
        text = page(f"{name} needs Flatpak", "Flatpak is a free system part that installs apps from the Flathub app store. SmartTar can set it up now. Your system will ask for your password.")
        if ask(text, "Set up Flatpak") != "yes" or not install_packages(["flatpak"], "Setting up Flatpak. Your system asks for your password first."):
            return
        fresh = True
    title = f"Add the app source {name}?" if source else f"Install {name}?"
    text = page(
        title, f"From {plain_text(path.name, 60)}",
        "This adds a place that Flatpak can install apps from." if source else "This is a Flatpak app. Flatpak downloads the app and keeps it separate from the rest of your system.",
        "Only continue if you trust the website it came from.",
    )
    if ask(text, "Add" if source else "Install") != "yes":
        return
    if source:
        command = ["flatpak", "remote-add", "--user", "--if-not-exists", app_id, str(path)]
    else:
        command = ["flatpak", "install", "--user", "--noninteractive", "--or-update", "--bundle" if container != "flatpakref" else "--from", str(path)]
    try:
        result = run_with_progress(command, f"Adding {name}" if source else f"Downloading and installing {name}. This can take a few minutes.")
    except Cancelled:
        return
    if result.returncode:
        notify(page(f"{name} could not be installed", "Check your internet connection and try again."), details=result.stdout[-3000:].strip() or "No details were given.")
        return
    refresh_kde_cache()
    if source:
        notify(page(f"{name} was added", "Flatpak can install apps from it now."))
        return
    later = "Log out and back in once, so that Flatpak apps show up in your app menu." if fresh else "You will find it in your app menu from now on."
    if app_id and ask(page(f"{name} is installed", later), f"Open {name}", cancel="Close") == "yes":
        subprocess.Popen(["flatpak", "run", app_id], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def flatpak_apps() -> list[tuple[str, str]]:
    """List the Flatpak apps that belong to this person."""
    if shutil.which("flatpak") is None:
        return []
    try:
        result = run_command("flatpak", "list", "--user", "--app", "--columns=application,name")
    except (OSError, SmartTarError):
        return []
    rows = [line.split("\t") for line in result.stdout.splitlines()] if result.returncode == 0 else []
    return [(row[0], plain_text(row[1], 60)) for row in rows if len(row) == 2 and re.fullmatch(r"[\w.-]+", row[0])]


# The window behind SmartTar's own menu entry


def home() -> None:
    offer_setup()
    options = [
        ("open", "Install an app that I downloaded"),
        ("apps", "Open or remove my apps"),
        ("which", "Which file should I download?"),
        ("setup", "Default app for downloads"),
    ]
    while True:
        selection = choose(page("What would you like to do?"), options)
        if selection is None:
            return
        try:
            if selection == "open":
                picked = dialog("--getopenfilename", str(user_folder("DOWNLOAD", "Downloads")))
                if picked.returncode == 0 and picked.stdout.strip():
                    open_download(Path(picked.stdout.strip()))
                    return
            elif selection == "apps":
                manage_apps()
            elif selection == "which":
                explain_downloads()
            else:
                double_click_settings()
        except Cancelled:
            continue
        except (SmartTarError, OSError, ValueError) as exc:
            show_problem(exc)


def explain_downloads() -> None:
    notify(page(
        "Which file should I download?",
        "First look for the app in your system's software manager or on flathub.org. Apps from there get updates by themselves.",
        "If the app is only on its own website, choose the Linux version. If there are several files, take the first one from this list that you see:",
        "1. A file that ends in .flatpakref or .AppImage\n2. A file that ends in .tar.gz, .tar.xz or .zip and has Linux in its name\n3. A file that ends in .deb or .rpm",
        f"Most computers need the file with {'x86_64, amd64 or x64' if host_architecture() == 'x86_64' else host_architecture()} in its name. Skip files that end in .exe, .msi or .dmg and files called Source code.",
    ))


def double_click_settings() -> None:
    enabled = association_settings().exists()
    common = ("common", "Common downloads")
    everything = ("all", "All supported file types")
    options = [common, everything]
    if enabled:
        if all_types_selected():
            options.reverse()
        current = f"Current setting is {options[0][1]}."
        options.append(("restore", "Restore previous defaults"))
    else:
        current = "SmartTar is off for double-clicks."
    selection = choose(page(
        "Default app for downloads", current,
        "Common downloads include TAR, ZIP, AppImage, DEB and RPM. All supported file types also include programs and shell scripts.",
    ), options)
    if selection in ("common", "all"):
        turn_on_double_click(all_types=selection == "all")
    elif selection == "restore" and enabled:
        restore_association(keep_menu_entry=True)
        remember_choice()
        notify(page("Previous defaults restored", "You can still open SmartTar from your app menu or right-click a download and choose Install with SmartTar."))


def turn_on_double_click(*, all_types: bool | None = None) -> None:
    script = SYSTEM_SCRIPT if package_installed() else Path(__file__).resolve()
    if configure_association(script, all_types=all_types):
        notify(page(
            "SmartTar opens all supported file types" if all_types else "SmartTar opens common downloads",
            "Double-click a download to see your options. SmartTar asks before installing an app.",
            "If a file starts directly, right-click it and choose Install with SmartTar.",
        ))
    else:
        notify(page("Some defaults could not be confirmed", "Log out and back in, then check Default app for downloads in SmartTar."))


def choices_file() -> Path:
    return config_home() / "smarttar" / "choices.json"


def remember_choice() -> None:
    """Do not ask again about file types that this person already decided on."""
    _write_file(choices_file(), json.dumps({"asked": list(MIME_TYPES)}, indent=2) + "\n", ".smarttar-choices-", True)


def offer_setup() -> None:
    """Ask once whether SmartTar should open downloads, and again only when it learned new file types."""
    refresh_handler()
    try:
        saved = json.loads(association_settings().read_text(encoding="utf-8")) if association_settings().exists() else {}
        asked = json.loads(choices_file().read_text(encoding="utf-8")).get("asked", []) if choices_file().exists() else []
    except (OSError, ValueError, AttributeError):
        return
    known = {mime_type for mime_type, _ in association_records(saved, create=False)} if saved else set()
    if set(MIME_TYPES) <= known | set(asked):
        return
    if saved:
        text = page("SmartTar can open more kinds of downloads now", "It learned .zip, .tar.xz, .deb, .rpm and more. Should SmartTar open these when you double-click them?",
                    "ZIP files without an app still open in your normal archive app.")
    else:
        text = page("Should SmartTar open your downloads?", "Then you can double-click a downloaded app to install it. ZIP files without an app still open in your normal archive app.",
                    "You can change this later in SmartTar.")
    if ask(text, "Yes, turn it on", cancel="Not now") == "yes":
        turn_on_double_click()
    else:
        remember_choice()


def manage_apps() -> None:
    while True:
        apps = installed_apps()
        flatpaks = flatpak_apps()
        if not apps and not flatpaks:
            notify(page("You have not installed any apps with SmartTar yet", "Download an app and open the file. SmartTar will offer to install it."))
            return
        options = [(app.slug, app.title) for app in apps] + [("flatpak:" + app_id, f"{name} (Flatpak)") for app_id, name in flatpaks]
        selection = choose(page("Your apps", "Choose an app to open or remove it."), options)
        if selection is None:
            return
        if selection.startswith("flatpak:"):
            manage_flatpak(selection.removeprefix("flatpak:"), dict(flatpaks))
            continue
        app = next((item for item in apps if item.slug == selection), None)
        if app is not None:
            manage_app(app)


def manage_app(app: InstalledApp) -> None:
    shortcut = desktop_shortcut(app)
    options = [("open", f"Open {app.name}")]
    if shortcut.parent != Path.home() and not shortcut.exists():
        options.append(("shortcut", "Put an icon on my desktop"))
    options.extend((("files", "Show its files"), ("remove", f"Remove {app.name}")))
    try:
        day = time.strptime(app.record.get("installed", ""), "%Y-%m-%d")
        installed = f"installed on {day.tm_mday} {time.strftime('%B %Y', day)}"
    except (TypeError, ValueError):
        installed = ""
    facts = ", ".join(part for part in (f"Version {app.version}" if app.version else "", installed) if part)
    selection = choose(page(app.name, facts), options)
    if selection == "open":
        open_installed(app)
    elif selection == "shortcut":
        if not app.launcher.is_file():
            write_launcher(app.folder, dict(app.record, name=app.name), app.launcher)
        shortcut.symlink_to(app.launcher)
        notify(page(f"{app.name} is on your desktop now"))
    elif selection == "files":
        show_folder(app.folder / "payload")
    elif selection == "remove":
        ask_to_remove(app)


def ask_to_remove(app: InstalledApp) -> bool:
    while app_is_running(app):
        if ask(page(f"{app.name} is open", "Close it first, so that SmartTar can remove it."), "Try again") != "yes":
            return False
    kept = "It saved some files in its own folder. They go to the Trash too." if keeps_own_files(app) else ""
    if ask(page(f"Remove {app.name}?", "The app goes to the Trash. Your documents stay where they are.", kept), "Remove", cancel="Keep it") != "yes":
        return False
    try:
        remove_app(app)
    except OSError:
        text = page(f"{app.name} could not be moved to the Trash", "SmartTar can delete it completely instead. This cannot be undone.")
        if ask(text, "Show its files", "Delete it", warning=True) != "no":
            return False
        shutil.rmtree(app.folder)
        for path in (app.launcher, desktop_shortcut(app)):
            path.unlink(missing_ok=True)
    refresh_kde_cache()
    notify(page(f"{app.name} was removed", "It is gone from your app menu."))
    return True


def manage_flatpak(app_id: str, names: dict[str, str]) -> None:
    name = names.get(app_id, app_id)
    selection = choose(page(name), [("open", f"Open {name}"), ("remove", f"Remove {name}")])
    if selection == "open":
        subprocess.Popen(["flatpak", "run", app_id], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    elif selection == "remove" and ask(page(f"Remove {name}?", "Flatpak removes the app. Its settings stay in your home folder."), "Remove", cancel="Keep it") == "yes":
        result = run_with_progress(["flatpak", "uninstall", "--user", "--noninteractive", app_id], f"Removing {name}", can_cancel=False)
        if result.returncode:
            notify(page(f"{name} could not be removed"), details=result.stdout[-3000:].strip() or "No details were given.")
        else:
            refresh_kde_cache()
            notify(page(f"{name} was removed"))


def run_gui(path: Path) -> None:
    """Open one download with windows. Every way of opening a file ends up here."""
    open_download(path)


# Diagnostics and the command line


def doctor() -> int:
    print(f"SmartTar v{VERSION} diagnostics (read-only)")
    print("Python: " + ".".join(str(part) for part in sys.version_info[:3]))
    print("Desktop: " + repr(os.environ.get("XDG_CURRENT_DESKTOP") or "unset"))
    healthy = sys.version_info >= (3, 10)
    available = {}
    for command in ("python3", "kdialog", "xdg-mime"):
        available[command] = shutil.which(command) is not None
        print(f"{command}: {'available' if available[command] else 'MISSING'}")
        healthy = healthy and available[command]
    for command, purpose in (
        ("kbuildsycoca6", "refreshes the KDE menu"), ("bsdtar", "opens .rpm, .7z and .rar files"),
        ("busctl", "shows progress"), ("pkexec", "asks for your password when a system part is needed"), ("flatpak", "installs .flatpakref files"),
    ):
        print(f"{command}: {'available' if shutil.which(command) else 'not found (optional, ' + purpose + ')'}")
    print("zst files: " + ("available" if zstd is not None or shutil.which("zstd") else "not available"))

    display = bool(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"))
    print("Display session environment: " + ("present" if display else "MISSING"))
    healthy = healthy and display

    user_handler = application_dir() / DESKTOP_ID
    packaged = any(path.exists() or path.is_symlink() for path in (SYSTEM_SCRIPT, SYSTEM_COMMAND))
    installed_script = SYSTEM_SCRIPT if packaged else data_home() / "smarttar" / "smarttar.py"
    handler = user_handler if user_handler.exists() or user_handler.is_symlink() else SYSTEM_DESKTOP if packaged else user_handler
    print("Installation mode: " + ("system package" if packaged else "manual user installation"))
    print("Installed script: " + ("present" if installed_script.is_file() else "MISSING"))
    healthy = healthy and installed_script.is_file()
    if packaged:
        print("Package command: " + ("available" if package_installed() else "MISSING OR NOT EXECUTABLE"))
        healthy = healthy and package_installed()
    chosen = chosen_types()
    expanded = not chosen.isdisjoint(EXTRA_MIME_TYPES)
    expected_types = ALL_MIME_TYPES if expanded else MIME_TYPES
    handler_ok = handler.is_file()
    exec_ok = False
    try:
        if handler_ok:
            fields, exec_count = desktop_fields(handler)
            expected = f"{SYSTEM_COMMAND} %f" if packaged else f"python3 {desktop_quote(str(installed_script))} %f"
            exec_ok = exec_count == 1 and fields.get("Exec") == expected
            handler_ok = fields.get("Type") == "Application" and set(expected_types) <= set(fields.get("MimeType", "").split(";"))
            if packaged and handler == user_handler and not exec_ok:
                print("User handler shadows the system package. Run smarttar --migrate to review migration.")
        else:
            handler_ok = False
    except (OSError, ValueError, SmartTarError) as exc:
        print("Handler read error: " + repr(str(exc)))
        handler_ok = False
    print("Handler desktop entry: " + ("valid" if handler_ok else "MISSING OR INVALID"))
    print("Handler Exec: " + ("valid" if exec_ok else "INVALID"))
    healthy = healthy and handler_ok and exec_ok

    query_ok = bool(available["xdg-mime"])
    if available["xdg-mime"]:
        for mime_type in expected_types:
            try:
                result = run_command("xdg-mime", "query", "default", mime_type)
                current = result.stdout.strip()
                print(f"Default association ({mime_type}): {current!r} (query exit {result.returncode})")
                query_ok = query_ok and (mime_type not in chosen or default_confirmed(mime_type, result))
                if result.returncode != 0 and result.stderr.strip():
                    print("Query error: " + repr(result.stderr.strip()))
            except (OSError, SmartTarError) as exc:
                query_ok = False
                print(f"Default association query failed ({mime_type}): " + repr(str(exc)))
        if not query_ok:
            setup = "--setup-all" if expanded else "--setup"
            print(f"Some downloads open with another app. Run smarttar {setup} to reapply your selection.")
        elif not chosen:
            print("Double-click is turned off for this account.")
        elif not set(MIME_TYPES) <= chosen:
            print("SmartTar can open more kinds of downloads now. Run smarttar --setup to turn this on.")
    else:
        print("Default association: not checked")
    healthy = healthy and query_ok
    print(f"Installed apps: {len(installed_apps())}")
    print("App launch compatibility: not verified (depends on each app and its requirements)")
    print("GUI rendering: not verified")
    print("Result: " + ("PASS" if healthy else "FAIL"))
    return 0 if healthy else 1


def describe_download(path: Path) -> dict:
    """What --inspect prints. Nothing from the download is started."""
    if path.suffix.lower() == ".appimage":
        return inspect_appimage(path).as_dict()
    if path.name.lower().endswith(UNFINISHED_SUFFIXES):
        return {"version": VERSION, "file": str(path), "kind": "unfinished"}
    with _open_regular(path.expanduser().resolve(strict=True)) as (raw, _):
        container = container_of(raw, path.name)
        raw.seek(0)
        header = raw.read(64)
    if container == "elf":
        return (inspect_appimage(path, any_name=True) if header[8:10] == APPIMAGE_MARK else inspect_program(path)).as_dict()
    if container not in (*COMPRESSED, "tar", "zip", "deb", "rpm", "7z", "rar", "other-archive"):
        return {"version": VERSION, "file": str(path), "kind": "windows" if container == "msi" else container}
    info = inspect_archive(path)
    if info.kind == "java":
        return inspect_java(info).as_dict()
    if not info.archive_sha256:
        digest = hashlib.sha256()
        with info.archive.open("rb") as stream:
            while data := stream.read(COPY_CHUNK_BYTES):
                digest.update(data)
        info = dataclasses.replace(info, archive_sha256=digest.hexdigest())
    return info.as_dict()


def install_without_windows(path: Path) -> InstalledApp:
    """Install an app from the command line. Only used with --install."""
    path = path.expanduser().absolute()
    kind = describe_download(path).get("kind")
    installed = installed_apps()
    if kind in ("appimage", "program", "java"):
        single = inspect_java(inspect_archive(path)) if kind == "java" else inspect_program(path) if kind == "program" else inspect_appimage(path, any_name=True)
        name = single.details.name or guess_name(path.name)
        details = dataclasses.replace(single.details, name=name, version=single.details.version or guess_version(path.name))
        folder = install_appimage(single, plan=make_plan(details, installed))
    else:
        info = inspect_archive(path)
        if not info.binaries:
            title = ADVICE[info.kind][0] if info.kind in ADVICE else "There is no app to install in this download"
            raise SmartTarError(title + ".", f"SmartTar sees it as: {info.kind}")
        folder = install_portable(info, info.binaries[0], plan=make_plan(app_details(info, info.binaries[0]), installed))
    refresh_kde_cache()
    return next(app for app in installed_apps() if app.folder == folder)


def find_installed(name: str) -> InstalledApp:
    matches = [app for app in installed_apps() if name == app.slug] or [app for app in installed_apps() if app_key(name) == app_key(app.name)]
    if len(matches) != 1:
        raise SmartTarError(f"No installed app is called {plain_text(name, 60)}.", "Run smarttar --list to see your apps.")
    return matches[0]


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="smarttar", description=f"SmartTar v{VERSION}, an easy installer for downloaded Linux apps",
        epilog="Start it without a file to open the SmartTar window.",
    )
    parser.add_argument("archive", type=Path, nargs="?", metavar="FILE", help="a downloaded app or archive to open")
    parser.add_argument("--inspect", action="store_true", help="print what a download is as JSON, without running or changing anything")
    parser.add_argument("--extract", type=Path, metavar="PARENT", help="unpack an archive into a new folder inside PARENT")
    parser.add_argument("--install", action="store_true", help="install the app in FILE without showing windows")
    parser.add_argument("--list", action="store_true", help="list the apps that SmartTar installed")
    parser.add_argument("--remove", metavar="APP", help="remove an installed app after asking")
    parser.add_argument("--yes", action="store_true", help="with --remove, do not ask first")
    setup = parser.add_mutually_exclusive_group()
    setup.add_argument("--setup", action="store_true", help="use common downloads or reapply the current selection")
    setup.add_argument("--setup-all", action="store_true", help="make SmartTar the default for all supported types, including programs and shell scripts")
    parser.add_argument("--migrate", action="store_true", help="switch this account to the installed system package without changing existing defaults")
    parser.add_argument("--doctor", action="store_true", help="check the setup without making changes")
    parser.add_argument("--restore-association", action="store_true", help="give downloads back to the apps that opened them before SmartTar")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args()
    windows = False
    try:
        if args.doctor:
            return doctor()
        elif args.migrate:
            if not migrate_to_package():
                print("SmartTar package setup was saved, but activation is not confirmed. Run smarttar --doctor.")
                return 2
            print("SmartTar now uses the system package. Keep its signed repository enabled to receive normal system updates.")
            return 0
        elif args.setup or args.setup_all:
            recognized = configure_association(Path(__file__).resolve(), all_types=True if args.setup_all else None)
            if recognized:
                print("SmartTar is the default for all supported file types." if all_types_selected() else "SmartTar opens common downloads.")
                print("If a file starts directly, right-click it and choose Install with SmartTar.")
            else:
                print("SmartTar association was saved, but activation is not confirmed.")
                print("Run the installed smarttar.py with --doctor to check the current session.")
                return 2
        elif args.restore_association:
            restore_association()
            print("Your downloads open with the same apps as before SmartTar.")
        elif args.list:
            for app in installed_apps():
                print(f"{app.slug}\t{app.title}")
        elif args.remove is not None:
            require_desktop_user()
            windows = not args.yes
            app = find_installed(args.remove)
            if args.yes:
                remove_app(app)
                refresh_kde_cache()
                print(f"Moved {app.title} to the Trash.")
            else:
                ask_to_remove(app)
        elif args.archive is None:
            if args.inspect or args.extract is not None or args.install or not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
                parser.error("choose a downloaded file")
            require_desktop_user()
            windows = True
            home()
        elif args.inspect:
            print(json.dumps(describe_download(args.archive), indent=2))
        else:
            require_desktop_user()
            if args.extract is not None:
                if args.archive.suffix.lower() == ".appimage":
                    raise SmartTarError("AppImages are installed as one file, not extracted. Open this file with SmartTar to install it.")
                info = inspect_archive(args.archive)
                target = args.extract.expanduser().resolve(strict=True) / slug_from_archive(info.archive)
                unpack_checked(info, target)
                print(f"Extracted to {target}")
            elif args.install:
                app = install_without_windows(args.archive)
                print(f"Installed {app.title} in {app.folder}")
            else:
                windows = True
                run_gui(args.archive)
                offer_setup()
        return 0
    except Cancelled:
        return 0
    except (SmartTarError, OSError, ValueError) as exc:
        print(f"SmartTar: {exc}" + (f" {exc.hint}" if getattr(exc, "hint", "") else ""), file=sys.stderr)
        if windows and os.geteuid() != 0:
            try:
                show_problem(exc)
            except SmartTarError:
                pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
