"""Small, harmless sample downloads for the SmartTar tests.

Nothing here is a real app. The layouts follow the way popular Linux apps are packed.
"""

import gzip
import io
import struct
import subprocess
import tarfile
import zipfile
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 128, 128) + b"\x08\x02\x00\x00\x00" + b"sample picture data " * 12
)
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16"/></svg>' + b" " * 120


def program(machine=62, marks=b"libX11.so.6", elf_type=2):
    """The start of a 64-bit Linux program. It is recognized but can never run."""
    header = bytearray(64)
    header[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHI", header, 16, elf_type, machine, 1)
    struct.pack_into("<H", header, 52, 64)
    return bytes(header) + marks + b"\0" * 32


def script(body="exit 0\n", interpreter="/bin/sh"):
    return f"#!{interpreter}\n{body}".encode()


def desktop(name, command, icon="", **extra):
    lines = ["[Desktop Entry]", "Type=Application", f"Name={name}", f"Exec={command}"]
    if icon:
        lines.append(f"Icon={icon}")
    lines.extend(f"{key}={value}" for key, value in extra.items())
    return ("\n".join(lines) + "\n").encode()


def tar_bytes(files, links=(), folders=()):
    """files holds (name, contents, mode) and links holds (name, target)."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as archive:
        for name in folders:
            member = tarfile.TarInfo(name)
            member.type, member.mode = tarfile.DIRTYPE, 0o755
            archive.addfile(member)
        for name, contents, mode in files:
            member = tarfile.TarInfo(name)
            member.size, member.mode = len(contents), mode
            archive.addfile(member, io.BytesIO(contents))
        for name, target in links:
            member = tarfile.TarInfo(name)
            member.type, member.linkname = tarfile.SYMTYPE, target
            archive.addfile(member)
    return output.getvalue()


def pack(data, suffix):
    """Compress bytes the way a file with this ending would be."""
    if suffix.endswith("gz"):
        return gzip.compress(data, mtime=0)
    if suffix.endswith(("xz", "lzma")):
        import lzma
        return lzma.compress(data, format=lzma.FORMAT_ALONE if suffix.endswith("lzma") else lzma.FORMAT_XZ)
    if suffix.endswith(("bz2", "tbz", "tb2", ".bz")):
        import bz2
        return bz2.compress(data)
    if suffix.endswith(("zst", ".pacman")):
        return subprocess.run(["zstd", "-qc"], input=data, capture_output=True, check=True).stdout
    return data


def make_tar(path, files, links=(), folders=()):
    path.write_bytes(pack(tar_bytes(files, links, folders), path.name.lower()))
    return path


def make_zip(path, files, links=(), system=3):
    """system 3 is Linux and keeps permissions. System 0 is Windows and forgets them."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, contents, mode in files:
            item = zipfile.ZipInfo(name)
            item.create_system, item.compress_type = system, zipfile.ZIP_DEFLATED
            if system == 3:
                item.external_attr = (0o100000 | mode) << 16
            archive.writestr(item, contents)
        for name, target in links:
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = (0o120000 | 0o777) << 16
            archive.writestr(item, target)
    return path


def make_deb(path, files, links=(), control=None, compression="xz"):
    fields = {"Package": "weather-app", "Version": "1:3.2.1-1", "Architecture": "amd64", "Description": "See the forecast\n A longer text."}
    fields.update(control or {})
    text = "".join(f"{key}: {value}\n" for key, value in fields.items()).encode()
    suffix = {"xz": ".xz", "gz": ".gz", "zst": ".zst", "bz2": ".bz2", "": ""}[compression]
    parts = (
        ("debian-binary", b"2.0\n"),
        ("control.tar" + suffix, pack(tar_bytes([("./control", text, 0o644), ("./postinst", script("touch /tmp/smarttar-never-run\n"), 0o755)]), "x" + suffix)),
        ("data.tar" + suffix, pack(tar_bytes([("./" + name, contents, mode) for name, contents, mode in files], [("./" + name, target) for name, target in links]), "x" + suffix)),
    )
    output = bytearray(b"!<arch>\n")
    for name, contents in parts:
        output += f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(contents):<10}`\n".encode()
        output += contents + b"\n" * (len(contents) % 2)
    path.write_bytes(output)
    return path


def make_rpm(path, files, links=(), name="weather-app", version="3.2.1", architecture="x86_64"):
    """A minimal RPM package with a gzip compressed cpio payload."""
    payload = bytearray()
    items = [(item, contents, 0o100000 | mode) for item, contents, mode in files] + [(item, target.encode(), 0o120777) for item, target in links] + [("TRAILER!!!", b"", 0)]
    for number, (item, contents, mode) in enumerate(items, 1):
        label = (item if item == "TRAILER!!!" else "./" + item).encode() + b"\0"
        payload += b"070701" + b"".join(b"%08x" % value for value in (number, mode, 0, 0, 1, 0, len(contents), 0, 0, 0, 0, len(label), 0)) + label
        payload += b"\0" * (-len(payload) % 4) + contents
        payload += b"\0" * (-len(payload) % 4)

    def header(tags):
        index, store = b"", b""
        for tag, value in tags:
            index += struct.pack(">IIII", tag, 6, len(store), 1)
            store += value.encode() + b"\0"
        return b"\x8e\xad\xe8\x01\0\0\0\0" + struct.pack(">II", len(tags), len(store)) + index + store

    lead = b"\xed\xab\xee\xdb\x03\0\0\0\0\x01" + name.encode().ljust(66, b"\0") + b"\0\x01\0\x05" + b"\0" * 16
    signature = header([(1000, "x")])
    signature += b"\0" * (-(len(lead) + len(signature)) % 8)
    main = header([(1000, name), (1001, version), (1002, "1"), (1004, "See the forecast"), (1022, architecture), (1124, "cpio"), (1125, "gzip"), (1126, "9")])
    path.write_bytes(lead + signature + main + gzip.compress(bytes(payload), mtime=0))
    return path


def make_appimage(path, compression="gzip", machine=62, extra=b""):
    """An AppImage whose disk image was made with the real mksquashfs tool."""
    image = (FIXTURES / f"sketchpad-{compression}.squashfs").read_bytes()
    start = bytearray(program(machine) + extra)
    start[8:11] = b"AI\x02"
    start += b"\0" * (-len(start) % 16)
    table = len(start)
    struct.pack_into("<Q", start, 40, table)
    struct.pack_into("<HH", start, 58, 64, 1)
    path.write_bytes(bytes(start) + b"\0" * 64 + image)
    path.chmod(0o644)
    return path
