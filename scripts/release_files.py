"""Verify a signed-off file set again without executing anything in it."""
import hashlib
import re


def filenames(version):
    stem = f"ZhiStep-{version}-Windows-x64-"
    return [stem + "Setup.exe", stem + "Portable.zip", "SHA256SUMS.txt"]


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_files(folder, version):
    names = filenames(version)
    if sorted(item.name for item in folder.iterdir()) != sorted(names):
        raise ValueError("Unexpected or missing release files")
    records = {}
    for name in names:
        file = folder / name
        if file.is_symlink() or not file.is_file() or file.stat().st_size <= 0:
            raise ValueError("Invalid release file")
        records[name] = dict(size=file.stat().st_size, digest="sha256:" + digest(file))
    sums = (folder / names[-1]).read_bytes()
    expected = "".join(records[name]["digest"][7:] + "  " + name + "\n" for name in names[:2])
    if sums != expected.encode("ascii"):
        raise ValueError("SHA256SUMS.txt does not match the actual files")
    for name, magic in zip(names, (b"MZ", b"PK\x03\x04")):
        with (folder / name).open("rb") as stream:
            if stream.read(len(magic)) != magic:
                raise ValueError("Invalid file signature")
    return records


def parse_version(value):
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", value):
        raise ValueError("Invalid version")
    parts = tuple(map(int, value.split(".")))
    if max(parts) >= 65535:
        raise ValueError("Version cannot be represented by Windows")
    return parts
