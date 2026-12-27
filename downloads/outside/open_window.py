"""The warning shown outside the network wall before a download opens.

Started by purili_downloads.py, never by the browser.
"""
import argparse
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gi  # noqa: E402
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

import file_rules  # noqa: E402
import hidden_details  # noqa: E402

# Orange means "Tor is off" in Purili, so this window doesn't use it.
CSS = b"""
window.purili { background: #26331f; color: #fff; }
.purili .title { font-size: 23px; font-weight: 700; }
.purili .file { background: #182113; border-radius: 12px; padding: 12px 16px; }
.purili .name { font-weight: 600; }
.purili .soft { color: #cdd6c0; }
.purili .card { background: #405234; border-radius: 12px; padding: 14px 16px; }
.purili button { background: #405234; color: #fff; border: none; box-shadow: none;
  text-shadow: none; border-radius: 99px; padding: 9px 20px; font-weight: 600; }
.purili button.inner { background: #26331f; }
.purili button.stay { background: #f3f2ee; color: #15150f; }
.purili button:disabled { opacity: .5; }
.purili button:focus-visible { outline: 2px solid #b9c4aa; outline-offset: 3px; }
.purili spinner { color: #fff; }
"""

KIND_WORDS = {
    "location": "the place it was made",
    "people": "names of people or companies",
    "device": "the camera or device used",
    "dates": "dates and times",
    "software": "the software used",
}
# What a person loses in the clean copy.
COSTS = {
    "application/pdf": "Pages become pictures, so text can’t be selected or searched and links stop working.",
    "image/jpeg": "The picture is saved again, with a very small loss of quality.",
    "image/webp": "The picture is saved again, with a very small loss of quality.",
}
RISKS = {
    "general": "{app} can go online without Tor. A file can make it do that, which shows your real IP address.",
    "web": "This is a web page or web drawing. {app} would open it without Tor, and anything it loads would see your real IP address.",
    "torrent": "Torrent apps connect to strangers without Tor, so they would see your real IP address.",
    "stream": "This is a link to a stream. {app} would connect to it without Tor, so the other side would see your real IP address.",
}
CLICK_GUARD_MS = 700


def and_list(words):
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def label(text, *classes):
    widget = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                       max_width_chars=52)
    for name in classes:
        widget.add_css_class(name)
    return widget


def save_beside(source, downloads, name):
    """Save into the downloads folder without following links or replacing a file."""
    stem, end = os.path.splitext(name)
    if stem.endswith(".tar"):
        stem, end = stem[:-4], ".tar" + end
    while len((stem + " (clean 99)" + end).encode()) > 255:
        stem = stem[:-1]
    folder = os.open(downloads, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for number in range(1, 100):
            target = f"{stem} (clean{'' if number == 1 else ' ' + str(number)}){end}"
            try:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                             dir_fd=folder)
            except FileExistsError:
                continue
            with os.fdopen(fd, "wb") as out, open(source, "rb") as data:
                shutil.copyfileobj(data, out, 1 << 20)
            return target
    finally:
        os.close(folder)
    raise OSError("too many clean copies")


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, args):
        super().__init__(application=app, title="Purili download", resizable=False,
                         default_width=520)
        self.args = args
        self.file = args.file
        self.name = os.path.basename(args.file)
        self.shown = file_rules.printable(self.name)
        self.opened = False
        self.closed = False
        self.add_css_class("purili")
        with open(self.file, "rb") as data:
            head = data.read(8192)
        self.program = file_rules.is_program(self.name, head)
        kind, _ = Gio.content_type_guess(self.name, head)
        self.handler = None if self.program else Gio.AppInfo.get_default_for_type(kind, False)

        self.page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=26,
                            margin_bottom=24, margin_start=28, margin_end=28)
        self.set_child(self.page)
        self.stay = Gtk.Button(label="Don’t open")
        self.stay.add_css_class("stay")
        self.stay.connect("clicked", lambda *_: self.close())
        self.go = None
        if self.program:
            self.refuse("Purili won’t open this file",
                        "It is a program or can start one. A program can do anything you can do on "
                        "this computer, including going online without Tor.")
        elif self.handler is None:
            self.refuse("No app can open this file",
                        "This computer has no app set up for this type of file. It is still in "
                        "your Purili downloads folder.")
        else:
            self.ask()
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.connect("close-request", self.on_close)
        self.set_default_widget(self.stay)
        self.stay.grab_focus()

    def file_row(self, detail):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("file")
        box.append(label(self.shown, "name"))
        box.append(label(detail, "soft"))
        return box

    def refuse(self, title, why):
        self.stay.set_label("Close")
        self.page.append(label(title, "title"))
        self.page.append(self.file_row("Not opened"))
        self.page.append(label(why, "soft"))
        self.page.append(self.buttons(self.stay))

    def buttons(self, *widgets):
        row = Gtk.Box(spacing=12, halign=Gtk.Align.END, margin_top=6)
        for widget in widgets:
            row.append(widget)
        return row

    def ask(self):
        app = file_rules.printable(self.handler.get_display_name() or "The other app")
        risk = file_rules.online_risk(self.name)
        self.page.append(label("Open this file outside Purili?", "title"))
        self.page.append(self.file_row(f"Opens in {app}"))
        self.page.append(label(RISKS[risk].format(app=app), "soft"))
        self.page.append(label("The safest way is to disconnect from the internet first.", "soft"))
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.card.add_css_class("card")
        self.page.append(self.card)
        self.go = Gtk.Button(label="Open anyway", sensitive=False)
        self.go.connect("clicked", self.on_open)
        self.page.append(self.buttons(self.go, self.stay))
        GLib.timeout_add(CLICK_GUARD_MS, self.allow)
        self.working("Checking for hidden details…")
        self.in_background(lambda: hidden_details.inspect(self.file), self.on_inspected)

    def allow(self):
        self.go.set_sensitive(True)
        return GLib.SOURCE_REMOVE

    # Hidden details

    def fill_card(self, *widgets):
        while child := self.card.get_first_child():
            self.card.remove(child)
        for widget in widgets:
            self.card.append(widget)

    def working(self, text):
        row = Gtk.Box(spacing=10)
        row.append(Gtk.Spinner(spinning=True))
        row.append(label(text))
        self.fill_card(row)

    def in_background(self, work, then):
        def run():
            try:
                result = work()
            except Exception as problem:
                print(repr(problem), file=sys.stderr)
                result = None
            GLib.idle_add(lambda: (None if self.closed else then(result)) and False)
        threading.Thread(target=run, daemon=True).start()

    def on_inspected(self, result):
        state = result["state"] if result else "failed"
        if state == "unsupported":
            self.fill_card(label("Purili can’t check or remove hidden details in this type of file."))
            return
        if state != "read":
            self.fill_card(label("Purili couldn’t check this file for hidden details."))
            return
        self.type = result["type"]
        found = [KIND_WORDS[k] for k in KIND_WORDS if k in result["kinds"]]
        if found:
            text = "This file has hidden details: " + and_list(found) + "."
        elif result["other"]:
            text = "This file has some hidden technical details."
        else:
            self.fill_card(label("No hidden details found. Some can still be missed."))
            return
        clean = Gtk.Button(label="Save a clean copy", halign=Gtk.Align.START)
        clean.add_css_class("inner")
        clean.connect("clicked", self.on_clean)
        widgets = [label(text), label("Remove them if you plan to share the file.", "soft")]
        if self.type in COSTS:
            widgets.append(label(COSTS[self.type], "soft"))
        self.fill_card(*widgets, clean)

    def on_clean(self, _):
        self.working("Making a clean copy…")
        self.go.set_sensitive(False)
        self.stay.grab_focus()

        def work():
            room = tempfile.mkdtemp(dir=os.path.dirname(self.args.file))
            result, made = hidden_details.clean(self.args.file, room)
            if made is None:
                return result, None, None
            saved = save_beside(made, self.args.downloads, self.name)
            final = os.path.join(room, saved)
            os.rename(made, final)
            os.chmod(final, 0o400)
            return result, final, saved
        self.in_background(work, self.on_cleaned)

    def on_cleaned(self, answer):
        self.go.set_sensitive(True)
        result, final, saved = answer or ({"state": "failed"}, None, None)
        if final is None:
            self.fill_card(label("Purili couldn’t clean this file, so no clean copy was saved."))
            return
        self.file = final
        self.go.set_label("Open clean copy")
        left = [KIND_WORDS.get(k, "details Purili couldn’t check") for k in result["left"]]
        lines = [label(f"Saved as “{file_rules.printable(saved)}” in your downloads.")]
        if left:
            lines.append(label("It still has " + and_list(left) + ".", "name"))
        else:
            lines.append(label("Only hidden details are removed. Faces, text and watermarks in the file itself stay.", "soft"))
        self.fill_card(*lines)

    # Leaving

    def on_open(self, _):
        self.go.set_sensitive(False)
        try:
            context = Gdk.Display.get_default().get_app_launch_context()
            self.handler.launch([Gio.File.new_for_path(self.file)], context)
        except GLib.Error as problem:
            print(problem.message, file=sys.stderr)
            self.fill_card(label("The app couldn’t be started."))
            return
        self.opened = True
        self.close()

    def on_key(self, _controller, key, *_):
        if key == Gdk.KEY_Escape:
            self.close()
            return True
        return False

    def on_close(self, *_):
        self.closed = True
        if not self.opened:
            shutil.rmtree(os.path.dirname(self.args.file), ignore_errors=True)
        return False


def show_folder(downloads, path):
    """Select the file in the file manager, or just open the folder."""
    target = Gio.File.new_for_path(os.path.join(downloads, path))
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            "org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
            "org.freedesktop.FileManager1", "ShowItems",
            GLib.Variant("(ass)", ([target.get_uri()], "")), None,
            Gio.DBusCallFlags.NONE, 5000, None)
    except GLib.Error:
        handler = Gio.AppInfo.get_default_for_type("inode/directory", False)
        if handler is None:
            raise SystemExit("no file manager found")
        handler.launch([target.get_parent()], None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--downloads", required=True)
    parser.add_argument("--file")
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--path")
    args = parser.parse_args()
    if args.show:
        show_folder(args.downloads, args.path)
        return
    app = Gtk.Application(application_id="li.puri.browser.downloads",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)

    def start(_):
        style = Gtk.CssProvider()
        style.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), style,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        Window(app, args).present()
    app.connect("activate", start)
    raise SystemExit(app.run([]))


if __name__ == "__main__":
    main()
