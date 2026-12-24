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


def windows_icon(*pictures):
    """An .ico file. Each picture is a size with 32 bits per pixel, or a finished PNG picture."""
    index, store = b"", b""
    offset = 6 + 16 * len(pictures)
    for picture in pictures:
        if isinstance(picture, int):
            size = picture
            rows = b"".join(bytes((10, 20, row % 256, 255)) * size for row in range(size))
            picture = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0) + rows + bytes((size + 31) // 32 * 4 * size)
        else:
            size = 128
        index += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(picture), offset + len(store))
        store += picture
    return struct.pack("<HHH", 0, 1, len(pictures)) + index + store


def script(body="exit 0\n", interpreter="/bin/sh"):
    return f"#!{interpreter}\n{body}".encode()


def desktop(name, command, icon="", **extra):
    lines = ["[Desktop Entry]", "Type=Application", f"Name={name}", f"Exec={command}"]
    if icon:
        lines.append(f"Icon={icon}")
    lines.extend(f"{key}={value}" for key, value in extra.items())
    return ("\n".join(lines) + "\n").encode()


def tar_bytes(files, links=(), folders=()):
    """files holds (name, contents, mode) and links holds (name, target). A third value "hard" makes it a hard link."""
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
        for name, target, *kind in links:
            member = tarfile.TarInfo(name)
            member.type, member.linkname = tarfile.LNKTYPE if kind else tarfile.SYMTYPE, target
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


def rpm_header(tags):
    """The list of values in an RPM package. Numbers are (type, [values]), everything else is text."""
    index, store = b"", b""
    for tag, value in sorted(tags.items()):
        if isinstance(value, tuple):
            kind, count = value[0], len(value[1])
            store += b"\0" * (-len(store) % {3: 2, 4: 4, 5: 8}[kind])
            data = struct.pack(f">{count}{ {3: 'H', 4: 'I', 5: 'Q'}[kind]}", *value[1])
        else:
            kind, count = (8, len(value)) if isinstance(value, list) else (6, 1)
            data = b"".join(text.encode() + b"\0" for text in ([value] if kind == 6 else value))
        index += struct.pack(">IIII", tag, kind, len(store), count)
        store += data
    return b"\x8e\xad\xe8\x01\0\0\0\0" + struct.pack(">II", len(tags), len(store)) + index + store


def make_rpm(path, files, links=(), name="weather-app", version="3.2.1", architecture="x86_64"):
    """A minimal RPM package with a gzip compressed cpio payload."""
    payload = bytearray()
    items = [(item, contents, 0o100000 | mode) for item, contents, mode in files] + [(item, target.encode(), 0o120777) for item, target in links] + [("TRAILER!!!", b"", 0)]
    for number, (item, contents, mode) in enumerate(items, 1):
        label = (item if item == "TRAILER!!!" else "./" + item).encode() + b"\0"
        payload += b"070701" + b"".join(b"%08x" % value for value in (number, mode, 0, 0, 1, 0, len(contents), 0, 0, 0, 0, len(label), 0)) + label
        payload += b"\0" * (-len(payload) % 4) + contents
        payload += b"\0" * (-len(payload) % 4)
    return _write_rpm(path, name, {1001: version, 1022: architecture, 1125: "gzip"}, gzip.compress(bytes(payload), mtime=0))


def _write_rpm(path, name, tags, payload):
    lead = b"\xed\xab\xee\xdb\x03\0\0\0\0\x01" + name.encode().ljust(66, b"\0") + b"\0\x01\0\x05" + b"\0" * 16
    signature = rpm_header({1000: "x"})
    signature += b"\0" * (-(len(lead) + len(signature)) % 8)
    path.write_bytes(lead + signature + rpm_header({1000: name, 1002: "1", 1004: "See the forecast", 1124: "cpio", 1126: "9", **tags}) + payload)
    return path


def make_new_rpm(path, files, links=(), same=(), announced=(), name="weather-app", version="3.2.1", architecture="x86_64", compression="gzip", tags=None, order=None):
    """An RPM package as RPM 6 makes it. The compressed part only holds the contents of the files.

    The names in same are further names for the first file, and announced files are listed without being there.
    With tags and order, a test can replace single values in the header and the order of the contents.
    """
    items = [(item, contents, 0o100000 | mode, 1 if number == 0 and same else 0, 0) for number, (item, contents, mode) in enumerate(files)]
    items += [(item, files[0][1], items[0][2], 1, 0) for item in same]
    items += [(item, b"later", 0o100644, 0, 64) for item in announced]
    items += [(item, target.encode(), 0o120777, 0, 0) for item, target in links]
    items += [(item, b"", 0o040755, 0, 0) for item in sorted({item.rpartition("/")[0] for item, *_ in items if "/" in item})]
    folders = sorted({"/" + item.rpartition("/")[0] + "/" for item, *_ in items})
    holder = max((number for number, item in enumerate(items) if item[3]), default=-1)
    payload = bytearray()
    for number in order or [number for number, item in enumerate(items) if not item[4]]:
        _, contents, mode, shared, _ = items[number] if number < len(items) else items[0]
        payload += b"07070X%08x" % number
        payload += b"\0" * (-len(payload) % 4) + (contents if not shared or number == holder else b"")
        payload += b"\0" * (-len(payload) % 4)
    payload += b"070701" + b"0" * 32 + b"00000001" + b"0" * 48 + b"0000000b" + b"0" * 8 + b"TRAILER!!!\0"
    payload += b"\0" * (-len(payload) % 4)
    values = {
        1001: version, 1022: architecture, 1030: (3, [mode for _, _, mode, _, _ in items]), 1036: [contents.decode() if mode >> 12 == 0o12 else "" for _, contents, mode, _, _ in items],
        1037: (4, [flag for *_, flag in items]), 1095: (4, [1] * len(items)), 1096: (4, [77 if item[3] else number + 100 for number, item in enumerate(items)]),
        1116: (4, [folders.index("/" + item.rpartition("/")[0] + "/") for item, *_ in items]), 1117: [item.rpartition("/")[2] for item, *_ in items], 1118: folders,
        1125: compression, 5008: (5, [4096 if mode >> 12 == 0o04 else len(contents) for _, contents, mode, _, _ in items]), 5114: (4, [6]),
    }
    packed = pack(bytes(payload), {"gzip": ".gz", "xz": ".xz", "zstd": ".zst", "bzip2": ".bz2", "": ""}[compression])
    return _write_rpm(path, name, {tag: value for tag, value in {**values, **(tags or {})}.items() if value is not None}, packed)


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
