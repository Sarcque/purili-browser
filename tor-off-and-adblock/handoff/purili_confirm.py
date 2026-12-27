"""The "Open this site without Tor?" dialog. Exit code 0 means yes.

Usage: purili_confirm.py [site]

It runs as its own process, outside the browser, so that only the person can
answer it.
"""

import sys

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

CSS = b"""
window { background: #ffffff; color: #14150f; }
.bar { background: #ff9a5c; min-height: 12px; }
.title { font-size: 22px; font-weight: bold; }
.yes { background: #ff9a5c; color: #14150f; border-radius: 22px; padding: 10px 22px; border: none; box-shadow: none; }
.yes:disabled { opacity: 0.5; }
.no { background: #e6e9e0; color: #14150f; border-radius: 22px; padding: 10px 22px; border: none; box-shadow: none; }
"""
POINTS = (
    "Opens in a separate orange window",
    "Shares no cookies, logins or history with your Tor tabs",
    "Your other tabs stay on Tor",
    "Visiting in both windows can let the site link them",
)
# The button starts disabled, so a click meant for a web page can't land on it.
ARMING_MS = 700


def label(text, *classes):
    widget = Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=52)
    for name in classes:
        widget.get_style_context().add_class(name)
    return widget


def ask(site):
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    title = "Open this site without Tor?" if site else "Open a window without Tor?"
    window = Gtk.Window(title=title, resizable=False)
    window.set_position(Gtk.WindowPosition.CENTER)
    window.set_keep_above(True)
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    bar = Gtk.Box()
    bar.get_style_context().add_class("bar")
    outer.add(bar)
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=30)
    outer.add(body)
    window.add(outer)

    body.add(label(title, "title"))
    body.add(label(f"{site or 'Sites you open there'} will see your real IP address, and "
                   f"your internet provider can see that you visit {'it' if site else 'them'}."))
    for point in POINTS:
        body.add(label("•  " + point))

    answer = []
    buttons = Gtk.Box(spacing=12, margin_top=8)
    yes = Gtk.Button(label="Open without Tor", sensitive=False)
    no = Gtk.Button(label="Keep using Tor")
    for button, name in ((yes, "yes"), (no, "no")):
        button.get_style_context().add_class(name)
        buttons.add(button)
    body.add(buttons)

    def finish(value):
        answer.append(value)
        window.destroy()

    yes.connect("clicked", lambda _: finish(True))
    no.connect("clicked", lambda _: finish(False))
    window.connect("key-press-event",
                   lambda _, event: event.keyval == Gdk.KEY_Escape and finish(False))
    window.connect("destroy", lambda _: Gtk.main_quit())
    GLib.timeout_add(ARMING_MS, lambda: yes.set_sensitive(True))
    window.show_all()
    no.grab_focus()
    window.present()
    Gtk.main()
    return answer == [True]


if __name__ == "__main__":
    sys.exit(0 if len(sys.argv) <= 2 and ask("".join(sys.argv[1:])) else 1)
