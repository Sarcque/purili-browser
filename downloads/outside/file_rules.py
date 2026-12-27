"""Which downloaded files may open outside the browser, and what to warn about."""
import unicodedata

import gi
from gi.repository import Gio

# Opening one of these can run code, so Purili never opens them.
PROGRAM_TYPES = {
    "application/x-desktop", "application/x-executable", "application/x-sharedlib",
    "application/x-pie-executable", "application/x-shellscript", "application/x-perl",
    "application/x-ruby", "application/x-java-archive", "application/x-java-jnlp-file",
    "application/java-archive", "application/x-ms-dos-executable",
    "application/x-msdownload", "application/x-ms-shortcut", "application/x-msi",
    "application/x-bat", "application/vnd.appimage", "application/x-iso9660-appimage",
    "application/vnd.microsoft.portable-executable", "text/x-python", "text/x-python3",
    "application/x-python-bytecode", "application/x-php", "application/x-csh",
    "application/vnd.debian.binary-package", "application/x-deb", "application/x-rpm",
    "application/vnd.flatpak", "application/vnd.flatpak.ref",
    "application/vnd.flatpak.repo", "application/vnd.snap", "application/x-mswinurl",
}
PROGRAM_ENDINGS = {
    ".desktop", ".directory", ".sh", ".bash", ".zsh", ".fish", ".csh", ".ksh", ".run",
    ".bin", ".elf", ".so", ".appimage", ".jar", ".jnlp", ".py", ".pyw", ".pyc", ".pl",
    ".rb", ".php", ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs",
    ".lnk", ".url", ".webloc", ".deb", ".rpm", ".flatpak", ".flatpakref",
    ".flatpakrepo", ".snap",
}
PROGRAM_MAGIC = (b"\x7fELF", b"MZ", b"#!", b"[Desktop Entry]")

# These go online as part of their normal job, so the warning is stronger.
WEB_ENDINGS = {".html", ".htm", ".xhtml", ".xht", ".shtml", ".mht", ".mhtml", ".svg", ".svgz"}
TORRENT_ENDINGS = {".torrent", ".magnet"}
STREAM_ENDINGS = {".m3u", ".m3u8", ".pls", ".xspf", ".asx", ".strm"}


def ending(name):
    dot = name.rfind(".")
    return name[dot:].lower().rstrip() if dot >= 0 else ""


def content_types(name, head):
    by_name, _ = Gio.content_type_guess(name, None)
    by_data, _ = Gio.content_type_guess(None, head)
    return {t for t in (by_name, by_data) if t}


def is_program(name, head):
    if ending(name) in PROGRAM_ENDINGS:
        return True
    text = head.removeprefix(b"\xef\xbb\xbf").lstrip()
    if head.startswith(PROGRAM_MAGIC) or text.startswith(PROGRAM_MAGIC):
        return True
    if b"[Desktop Entry]" in head:
        return True
    return any(Gio.content_type_is_a(found, known)
               for found in content_types(name, head) for known in PROGRAM_TYPES)


def online_risk(name):
    end = ending(name)
    if end in TORRENT_ENDINGS:
        return "torrent"
    if end in WEB_ENDINGS:
        return "web"
    if end in STREAM_ENDINGS:
        return "stream"
    return "general"


def printable(name):
    """The name without characters that could hide or reverse part of it."""
    return "".join("\ufffd" if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Zl", "Zp") else c
                   for c in name)
