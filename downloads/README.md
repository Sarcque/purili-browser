# Safer downloads

When someone opens a finished download, Purili shows a warning outside the network wall before another
app gets the file, and offers a copy without hidden details such as photo location.

    browser  --file name-->  purili_downloads.py  -->  open_window.py  -->  the person's app
    (inside the wall)        (outside: private copy)   (warning, cleaner)

## Parts

| File | Job |
| --- | --- |
| `browser/` | Sends "open" and "show in folder" to the helper. `look/build.py` includes it. |
| `outside/purili_downloads.py` | The helper. Checks the request and takes a private, read-only copy. |
| `outside/open_window.py` | The GTK 4 warning. It alone opens the file. |
| `outside/file_rules.py` | File types that never open, and those with a stronger warning. |
| `outside/hidden_details.py`, `clean_worker.py` | Run mat2 in a bubblewrap sandbox without network or home folder. |
| `vendor/libmat2` | mat2 0.15.0 (LGPL-3.0-or-later) with `purili.patch` applied. |

## Launcher

`updates/build/purili-build.sh` puts this folder in `programs/`, where the launcher finds it. For a trial, start
`outside/purili_downloads.py` with `--downloads-helper`. It reads `PURILI_DOWNLOADS_DIR`,
`PURILI_DOWNLOADS_SOCKET` and `PURILI_STATE_DIR`, and stops on SIGTERM. Inside the wall, the script expects
the downloads folder at `$HOME/Downloads` and the socket path in `PURILI_DOWNLOADS_SOCKET`.

One request per connection, one line of JSON:

    {"action": "open" | "show", "place": "downloads" | "temp", "path": "name or folder/name"}

The answer is `ok`, `busy` or `refused`. It never says what the person chose. `temp` means the file is in
`Downloads/.purili-opening`, and the helper deletes it from there.

## What it relies on

Debian and Ubuntu packages: `python3 python3-gi python3-gi-cairo python3-mutagen gir1.2-gtk-4.0
gir1.2-gdkpixbuf-2.0 gir1.2-rsvg-2.0 gir1.2-poppler-0.18 bubblewrap libimage-exiftool-perl ffmpeg`.
Without the cleaning packages or the sandbox, the warning still works and says that it couldn't check the file.

## Rules to keep

- The browser may be hacked. The warning must be drawn outside the wall and be about the private copy.
- Never follow links in the downloads folder. The browser can write there.
- Programs, scripts, shortcuts and packages never open.
- Never run the cleaner without its sandbox: it reads files made by strangers.
- No orange. It means that Tor is off.

## Hidden details

Can clean: JPEG, PNG, GIF, WebP, TIFF, BMP, HEIC, AVIF, JPEG XL, SVG; PDF, Word/Excel/PowerPoint (`docx`,
`xlsx`, `pptx`), OpenDocument, EPUB; MP3, FLAC, OGG, Opus, WAV, AIFF; MP4, AVI, WMV; HTML, CSS; torrent files;
ZIP and TAR when everything inside can be cleaned.

Can't clean: MOV (iPhone video), MKV, WebM, M4A, camera raw files, old Office files (`doc`, `xls`, `ppt`), RTF,
7z, RAR, and ZIP files holding any of these.

Tested with real samples: JPEG, PNG, GIF, WebP, TIFF, BMP, HEIC, AVIF, SVG, PDF, `docx`, MP3, FLAC, MP4, ZIP, TAR.GZ.
The others are mat2's own claims.

Limits: PDFs become pictures of their pages. Watermarks and camera sensor patterns stay. The result is checked
again, but no tool finds every hidden detail.

`purili.patch` fixes SVG files that lost their edge (width and height were swapped) and drops data tracks from
video, where some cameras store GPS. Send both upstream. HEIC uses mat2's lightweight mode, the only one it offers.

## Known gaps

- Opening a file straight from the file manager shows no warning.
- Private copies are erased when Purili closes. A crash leaves them until the next start.
- The window without Tor opens downloads the ordinary way.

## Tests

    /usr/bin/python3 -m unittest discover tests
    /usr/bin/python3 -I tests/try_types.py FOLDER_OF_SAMPLES
    python3 tests/try_browser.py BUILT_PURILI_FOLDER
